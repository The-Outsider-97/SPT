"""Document lifecycle, preview, image and upload HTTP endpoints."""

import os
import json
from pathlib import PurePath
from math import ceil, isfinite

from applications.tools.errors import BadRequest, Conflict
from applications.tools.server import Response, file_response
from src.utils.presentation_formats.spt_effects import catalog
from src.utils.presentation_formats.spt_paths import path_status
from src.utils.presentation_formats.spt_timeline import preview_plan
from src.utils.presentation_formats.spt_types import DEFAULT_LIMITS
from src.utils.presentation_formats.spt_visual import LIMIT, MIMES
from src.utils.spt import MIME_TYPE, SPTDocument

from .. import share, sounds
from ..app.settings import APPEARANCE, MOTION_FRAMES, MOTION_LAYER, WRITER_ASSETS
from ..workspace import label
from .routing import check_session, route


@route("GET", "config")
def config(app, req):
    from src.utils.presentation_formats.spt_container import FEATURES
    return {
        "dynamic_models": "dynamic-model-view-v1" in FEATURES,
        "history_return": "history-return-v1" in FEATURES,
        "declarative_interactions": "declarative-interactions-v1" in FEATURES,
        "appearance": app.desk.appearance,
        "pictures": (WRITER_ASSETS / "ico-save.png").is_file(),
        "effects": catalog(),
        "sounds": sounds.catalog(),
        "formats": share.formats(),
        "save": app.autosave.status(),
    }


@route("POST", "appearance")
def set_appearance(app, req):
    changes = req.json()
    if app.desk.prefs:
        app.desk.appearance = app.desk.prefs.update(changes)
    else:
        unknown = set(changes) - set(APPEARANCE)
        if unknown:
            raise BadRequest(f"Unknown preference '{sorted(unknown)[0]}'")
        app.desk.appearance.update({key: APPEARANCE[key].check(value) for key, value in changes.items()})
    return app.desk.appearance


@route("GET", "document")
def state(app, req):
    return app.state(req.query.get("slide"))


@route("GET", "previews/{slide_id}")
def preview(app, req):
    app.check(req.query)
    # Pictures, PDF copies and thumbnails come from here: an unfilled placeholder is left out, as in a show.
    return app.document.compile_slide(req.params["slide_id"], authored=True, prompts=req.query.get("prompts") == "1")


@route("GET", "previews/{slide_id}/motion")
def motion(app, req):
    """The slide's animation sampled over time, clicking by itself whenever it would otherwise wait."""
    app.check(req.query)
    slide_id = req.params["slide_id"]
    timeline = app.document.slide_details(slide_id, include_elements=False)["timeline"]
    only = req.query.get("track")
    reduced = req.query.get("reduce")=="true"
    if only:
        # One track, or the comma-separated tracks of one motion path: they are previewed together, each from time zero.
        wanted = only.split(",")
        tracks = [t for t in timeline["tracks"] if t["id"] in wanted]
        if not tracks or len(tracks) != len(set(wanted)): raise BadRequest("Select an existing animation track.")
        timeline = {"tracks":[{**t,"trigger":"absolute","delay":0} for t in tracks],"events":[]}
    starts, clicks, length = preview_plan(timeline,reduced)
    def frame(t):
        scene = app.document.compile_slide(slide_id, time_seconds=t, event_history=clicks,
                                           reduced_motion=reduced, only_track=only)
        return share.frame_parts(scene)
    if "at" in req.query:
        at = float(req.query["at"])
        if not isfinite(at) or not 0 <= at <= 1e9: raise BadRequest("Invalid playhead.")
        real = app.document.slide_details(slide_id, include_elements=False)["timeline"]["tracks"]
        canvas = app.document.compile_slide(slide_id, authored=True)["canvas"]
        result = {"starts": starts, "duration": length, "frame": frame(at),
                  "paths": {t["target_id"]: path_status(real, t["target_id"], canvas) for t in real if t.get("effect") == "path"}}
        if any(t.get("property") in MOTION_LAYER for t in timeline["tracks"]):
            # What the property keys alone give: a key is recorded in this space, so a path or effect is never counted twice.
            result["core"] = share.frame_parts(app.document.compile_slide(slide_id, time_seconds=at, event_history=clicks,
                                                                          reduced_motion=reduced, only_track=only, motion=False))
        return result
    # Cap both command count and sample count. Long effects retain their full duration.
    objects = len(app.document.slide_details(slide_id, include_elements=False)["object_ids"])
    count = max(1,min(ceil(length*60),MOTION_FRAMES-1,60000//max(objects,1)))
    step = length/count if length else 1/60
    frames, budget = [], [120000, 32 << 20]
    for i in range(count+1):
        part = frame(i*step if i<count else length)
        share._charge(budget, part)
        frames.append(part)
    return {"step":step,"duration":length,"starts":starts,"frames":frames}


@route("POST", "previews/morph")
def preview_morph(app, req):
    """Version-bound trial. No temporary edit or undo entry is made in the open document."""
    from src.utils.presentation_formats.spt_morph import evaluate_pair, handles, signature
    from src.utils.presentation_formats.spt_morph_spec import validate_options
    from src.utils.presentation_formats.spt_animations import _ease
    from src.utils.presentation_formats.utils.spt_helpers import finite
    data = req.json()
    app.check(data)
    doc = app.document
    source, dest = data["source"], data["destination"]
    options = data.get("options", {})
    duration = finite(data.get("duration", 1), minimum=.01, maximum=600)
    if data.get("route"):
        validate_options(options, route=True)
        return share.route_samples(doc, source, dest, options, duration)
    validate_options(options, pair=True)
    a, b = [next((c for c in doc.compile_slide(sid, authored=True)["commands"] if c["id"] == eid), None)
            for sid, eid in ((source, data["from"]), (dest, data["to"]))]
    if not a or not b or a["id"] == b["id"]:
        raise BadRequest("Choose two different visible objects.")
    n = options.get("fidelity", 48)
    result = {"handles": [handles(a, n), handles(b, n)], "signature": [signature(a), signature(b)]}
    if data.get("handlesOnly"):
        return result
    ease = data.get("easing", "linear")
    if ease not in ("linear", "ease-in-out", "ease-in", "ease-out", "ease"):
        raise BadRequest("Select a supported preview easing.")
    count = min(180, max(12, round(duration*60)))
    frames, budget, messages = [], [20000, 16 << 20], set()
    for i in range(count+1):
        commands = evaluate_pair(a, b, _ease(i/count, ease), options)
        parts = share.frame_parts({"commands": commands})
        share._charge(budget, parts)
        messages.update(c["morph"]["reason"] for c in commands if c.get("morph", {}).get("reason"))
        frames.append({"commands": parts})
    return {**result, "frames": frames, "messages": sorted(messages)}


@route("POST", "open", locked=False)
def open_file(app, req):
    with app.lock:
        check_session(app, req)
        app.check(req.query)
    document = SPTDocument.from_bytes(req.bytes(DEFAULT_LIMITS.max_archive_bytes))
    document.compile_slide(document.query_slides(limit=1)[0]["id"], authored=True)
    with app.lock:
        check_session(app, req)
        app.check(req.query)
        if "sid" not in req.params:
            app.replace(document)
            return app.state()
        desk, name = app.desk, req.query.get("name")
        with desk.guard:
            # Matching a filename alone would hijack equal names from different folders.
            target = next((d for d in desk.sessions.values() if name == d.filename
                           and document.source_digest == d.autosave.expected), None)
            if target is None:
                target = desk.create(document, name=name)
            else:
                desk.active = target.generation
                desk.persist()
    with target.lock:
        if target.closed:
            raise Conflict("The selected presentation was closed.")
        return target.state(target.view.get("slide"))


@route("POST", "reveal")
def reveal(app, req):
    app.check(req.json())
    # Only open a directory derived from the native launch argument. No request path is accepted.
    path = app.location
    if not hasattr(os, "startfile") or not path or path.is_symlink() or not path.is_file():
        raise BadRequest("This presentation has no available file location.")
    try:
        os.startfile(str(path.parent))
    except OSError as exc:
        raise BadRequest("Could not open the presentation folder.") from exc
    return {"ok": True}


@route("POST", "new")
def new_file(app, req):
    data = req.json()
    app.check(data)
    doc = app.document.duplicate() if data.get("duplicate") else SPTDocument.new(label(data.get("title", "Untitled")))
    if "sid" in req.params:
        return app.desk.create(doc, recovered=bool(data.get("duplicate"))).state()
    app.replace(doc)
    return app.state()


@route("GET", "download")
def download(app, req):
    app.check(req.query)
    return file_response(app.document.dumps(), app.document.title[:96] + ".spt", MIME_TYPE)


@route("GET", "images/{asset_id}")
def image(app, req):
    mime, raw = app.document.visual_asset(req.params["asset_id"])
    # The address is the hash of the bytes, so the browser may keep it: a playing slide does not fetch it again.
    return Response(200, raw, mime, {"Cache-Control": "private, max-age=31536000, immutable", "Content-Security-Policy": "default-src 'none'; sandbox"})


@route("POST", "image")
def add_image(app, req):
    app.check(req.query)
    slide = req.query["slide"]
    alt = req.str_query("alt", max_len=2000).strip()
    if not alt:
        raise BadRequest("Describe the image before inserting it.")
    mime = req.headers.get("content-type", "").split(";")[0]
    suffix = next((ext for ext, value in MIMES.items() if value == mime), None)
    if not suffix:
        raise BadRequest("Unsupported image format.")
    store = app.autosave.store
    key = store.register(req.str_query("name", max_len=255) or "Image"+suffix, req.bytes(LIMIT), alt)
    ids = store.insert(app.document, slide, [key], alt=alt, into=req.query.get("placeholder") or None)
    app.show = None
    return {**app.state(slide), "selected_object": ids[0]}


@route("GET", "uploads", locked=False)
def uploads(app, req):
    return app.autosave.store.entries()


@route("POST", "uploads", locked=False)
def upload(app, req):
    key = app.autosave.store.register(req.str_query("name", max_len=255), req.bytes(LIMIT),
                                      req.str_query("alt", max_len=2000))
    return {"id": key}


@route("GET", "uploads/{asset_id}", locked=False)
def thumbnail(app, req):
    mime, raw = app.autosave.store.thumbnail(req.params["asset_id"])
    return Response(200, raw, mime, {"Cache-Control": "private, max-age=1800",
                                    "Content-Security-Policy": "default-src 'none'; sandbox"})


@route("POST", "uploads/manage", locked=False)
def manage_upload(app, req):
    app.autosave.store.manage(req.json())
    return {"ok": True}


@route("POST", "uploads/insert")
def insert_uploads(app, req):
    data = req.json()
    app.check(data)
    alt = data.get("alt")
    if alt is not None and (not isinstance(alt, str) or not alt.strip() or len(alt) > 2000):
        raise BadRequest("Describe the selected picture in at most 2,000 characters.")
    ids = app.autosave.store.insert(app.document, data["slide"], data["ids"], data.get("x"), data.get("y"), alt, data.get("placeholder"))
    app.show = None
    return {**app.state(data["slide"]), "selected_objects": ids}


@route("GET", "models/{asset_id}")
def model_asset(app, req):
    if not hasattr(app.document, "model_render_data"):
        raise BadRequest("This SPT installation needs the dynamic model native feature.")
    data = app.document.model_render_data(req.params["asset_id"])
    raw = json.dumps(data, ensure_ascii=True, separators=(",", ":"), allow_nan=False).encode("utf-8")
    return Response(200, raw, "application/json", {"Cache-Control": "private, max-age=31536000, immutable"})


@route("POST", "model")
def add_model(app, req):
    from src.utils.presentation_formats.spt_container import FEATURES
    if "dynamic-model-view-v1" not in FEATURES:
        raise BadRequest("This SPT installation needs the dynamic model native feature.")
    from src.utils.presentation_formats.spt_models import DEFAULT_VIEW, MODEL_BYTES, render_data
    from src.utils.sgeo import SGEODocument, SpatialFormatError
    app.check(req.query)
    slide = req.query["slide"]
    alt = req.str_query("alt", max_len=2000).strip()
    if not alt:
        raise BadRequest("Describe the 3D model before inserting it.")
    name = PurePath(req.str_query("name", max_len=255).replace("\\", "/")).name
    suffix = PurePath(name).suffix.lower()
    raw = req.bytes(MODEL_BYTES)
    if suffix == ".glb":
        try:
            native, _ = SGEODocument.from_glb(raw, name=PurePath(name).stem, policy="strict")
            with native:
                raw = native.dumps()
        except SpatialFormatError as exc:
            raise BadRequest("GLB cannot be converted without loss: " + str(exc)) from exc
        name = PurePath(name).stem + ".sgeo"
    elif suffix != ".sgeo":
        raise BadRequest("Choose a native SGEO or losslessly convertible GLB file.")
    mesh = render_data(raw)
    canvas = app.document.compile_slide(slide, authored=True)["canvas"]
    w, h = canvas["width"], canvas["height"]
    eid = app.document.add_native_embed(slide, "sgeo", raw,
        {"x": w*.275, "y": h*.225, "width": w*.45, "height": h*.55},
        alt_text=alt, view={"dynamic3d": DEFAULT_VIEW}, filename=name)
    app.show = None
    return {**app.state(slide), "selected_object": eid, "warnings": mesh["warnings"]}
