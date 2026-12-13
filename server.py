"""Single-user editor adapter. Native validation, history and playback live in SPT."""

import re
from contextlib import contextmanager, nullcontext
from functools import wraps
from pathlib import Path
from secrets import token_hex
from threading import RLock
from uuid import uuid4
from zipfile import BadZipFile

from applications.tools.errors import BadRequest, Conflict
from applications.tools.server import (
    Identity,
    LocalServer,
    Response,
    Router,
    ServerOptions,
    file_response,
)
from applications.tools.slai import find_slai_root, shared_assets_dir
from applications.tools.storage import Pref, Prefs
from src.utils.presentation_formats.spt_embeds import audio_type
from src.utils.presentation_formats.spt_effects import catalog
from src.utils.presentation_formats.spt_timeline import preview_plan
from src.utils.presentation_formats.spt_types import DEFAULT_LIMITS
from math import ceil, isfinite
from src.utils.spt import MIME_TYPE, ConflictError, SPTDocument, SPTError

from . import share, sounds
from .workspace import AutoSave, DEFAULTS
from src.utils.presentation_formats.spt_visual import LIMIT, MIMES
from .assistant import Assistant
from .review import Scope, corrections, deck_texts, slide_checks

ROOT = Path(__file__).parent
TOOLS_WEB = ROOT.parent / "tools" / "web"
# SLAI Writer's design pictures are served from Writer's own folder when it is installed, never copied here.
WRITER_ASSETS = ROOT.parent / "slai_writer" / "assets"
APPEARANCE = {
    "theme": Pref(str, allowed=("system", "light", "dark", "contrast")),
    "scale": Pref(float, low=0.85, high=1.4),
    "motion": Pref(str, allowed=("system", "reduce")),
}
UPLOAD_LIMIT = 64 * 1024 * 1024
MOTION_FRAMES = 1800  # longer previews use fewer samples per second
ROUTES = Router()


class Studio:
    def __init__(self, document, prefs=None, assistant=None, client_dir=None, data_dir=None, write_file=False):
        self.lock = RLock()
        self.client_dir = Path(client_dir) if client_dir else ROOT / "dist"
        self.assistant = assistant or Assistant()
        self.prefs = prefs
        self.appearance = prefs.snapshot() if prefs else {}
        self.clip = None  # what was copied; it outlives the deck, so slides can be carried into another one
        self.replace(document)
        self.autosave = AutoSave(self, data_dir, write_file)

    def replace(self, document):
        self.document = document
        self.generation = token_hex(12)
        self.proposals = {}
        self.show = None
        self.show_id = None
        if hasattr(self, "autosave"):
            self.autosave.reset()

    def state(self, selected=None):
        doc = self.document
        self.autosave.changed()
        self.proposals = {k: v for k, v in self.proposals.items() if v["revision"] == doc.revision}
        slides = doc.query_slides(limit=None)
        if selected not in {s["id"] for s in slides}:
            selected = slides[0]["id"]
        return {
            "generation": self.generation,
            "revision": doc.revision,
            "title": doc.title,
            "slides": slides,
            "history": doc.history_state(),
            "slide": doc.slide_details(selected),
            "scene": doc.compile_slide(selected, authored=True),
            "clipboard": self.clipboard(),
            "music": doc.music,
            "margins": doc.margins,
            "sounds": doc.sounds(),
        }

    def clipboard(self):
        if not self.clip:
            return None
        count = sum(e["kind"] != "group" for e in self.clip["elements"])
        label = (
            self.clip["slide"]["title"]
            if self.clip["kind"] == "slide"
            else f"{count} object{'' if count == 1 else 's'}"
        )
        return {"kind": self.clip["kind"], "label": label}

    def remember(self, version, kind, value):
        """Publish only against the exact deck snapshot used by an agent. Called under the studio lock."""
        self.check(version)
        self.proposals[kind, value["id"]] = {**value, "revision": self.document.revision}
        while len(self.proposals) > 4:
            del self.proposals[next(iter(self.proposals))]

    def proposal(self, data, kind, key):
        self.check(data)
        value = self.proposals.get((kind, data.get(key)))
        if not value or value["revision"] != self.document.revision:
            raise Conflict("This proposal is no longer current. Run the check or read the document again.")
        return value

    def check(self, data):
        if data.get("generation") != self.generation or str(data.get("revision")) != str(
            self.document.revision
        ):
            raise Conflict("The deck changed in another window. Refresh before editing.")


@contextmanager
def _refusals():
    """What the format refuses is the request's fault, not the server's."""
    try:
        yield
    except ConflictError as exc:
        raise Conflict(str(exc)) from exc
    except (
        SPTError,
        ValueError,
        TypeError,
        KeyError,
        AttributeError,
        IndexError,
        BadZipFile,
    ) as exc:
        raise BadRequest(str(exc)) from exc


def route(method, path, *, locked=True):
    """``locked=False`` is for agent work, which takes the editor's lock only while it reads or changes the deck."""

    def decorate(fn):
        @wraps(fn)
        def guarded(app, req):
            with app.lock if locked else nullcontext(), _refusals():
                return fn(app, req)

        return ROUTES.route(method, "/api/" + path)(guarded)

    return decorate


@route("GET", "config")
def config(app, req):
    return {
        "appearance": app.appearance,
        "pictures": (WRITER_ASSETS / "ico-save.png").is_file(),
        "effects": catalog(),
        "sounds": sounds.catalog(),
        "formats": share.formats(),
        "save": app.autosave.status(),
    }


@route("POST", "appearance")
def set_appearance(app, req):
    changes = req.json()
    if app.prefs:
        app.appearance = app.prefs.update(changes)
    else:
        unknown = set(changes) - set(APPEARANCE)
        if unknown:
            raise BadRequest(f"Unknown preference '{sorted(unknown)[0]}'")
        app.appearance.update({key: APPEARANCE[key].check(value) for key, value in changes.items()})
    return app.appearance


@route("GET", "document")
def state(app, req):
    return app.state(req.query.get("slide"))


@route("GET", "previews/{slide_id}")
def preview(app, req):
    app.check(req.query)
    return app.document.compile_slide(req.params["slide_id"], authored=True)


@route("GET", "previews/{slide_id}/motion")
def motion(app, req):
    """The slide's animation sampled over time, clicking by itself whenever it would otherwise wait."""
    app.check(req.query)
    slide_id = req.params["slide_id"]
    timeline = app.document.slide_details(slide_id, include_elements=False)["timeline"]
    only = req.query.get("track")
    reduced = req.query.get("reduce")=="true"
    if only:
        tracks = [t for t in timeline["tracks"] if t["id"]==only]
        if not tracks: raise BadRequest("Select an existing animation track.")
        timeline = {"tracks":[{**tracks[0],"trigger":"absolute","delay":0}],"events":[]}
    starts, clicks, length = preview_plan(timeline,reduced)
    def frame(t):
        scene = app.document.compile_slide(slide_id, time_seconds=t, event_history=clicks,
                                           reduced_motion=reduced, only_track=only)
        return share.frame_parts(scene)
    if "at" in req.query:
        at = float(req.query["at"])
        if not isfinite(at) or not 0 <= at <= 1e9: raise BadRequest("Invalid playhead.")
        return {"starts": starts, "duration": length, "frame":frame(at)}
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


@route("POST", "open")
def open_file(app, req):
    app.check(req.query)
    document = SPTDocument.from_bytes(req.bytes(DEFAULT_LIMITS.max_archive_bytes))
    # Compile before replacing the current deck so a failed preview preserves work.
    document.compile_slide(document.query_slides(limit=1)[0]["id"], authored=True)
    app.replace(document)
    return app.state()


@route("POST", "new")
def new_file(app, req):
    data = req.json()
    app.check(data)
    app.replace(SPTDocument.new(data.get("title", "Untitled")))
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
    ids = store.insert(app.document, slide, [key], alt=alt)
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
    ids = app.autosave.store.insert(app.document, data["slide"], data["ids"], data.get("x"), data.get("y"), alt)
    app.show = None
    return {**app.state(data["slide"]), "selected_objects": ids}


@route("GET", "save")
def save_status(app, req):
    return app.autosave.status()


@route("POST", "save", locked=False)
def checkpoint(app, req):
    data = req.json()
    with app.lock:
        app.check(data)
        name = app.document.title[:96] + ".spt"
    raw = app.autosave.flush(data["generation"], True, data["revision"])
    if not raw:
        raise Conflict("The deck changed during saving.")
    return file_response(raw, name, MIME_TYPE)


@route("POST", "autosave")
def preferences(app, req):
    saver = app.autosave
    saver.settings = {**DEFAULTS, **saver.store.prefs.update(req.json())}
    saver.changed(True)
    return saver.status()


@route("GET", "recovery")
def recovery_list(app, req):
    return app.autosave.store.history(app.generation)


@route("POST", "recovery")
def recovery(app, req):
    data = req.json()
    app.check(data)
    session = data["session"]
    if session == app.generation:
        raise BadRequest("The current session is still active.")
    if data["action"] == "discard":
        app.autosave.store.discard(session)
        return {"ok": True}
    if data["action"] not in {"manual", "recover"}:
        raise BadRequest("Unknown recovery command.")
    doc = app.autosave.store.recover(session, data["action"] == "manual", data.get("snapshot"))
    doc.compile_slide(doc.query_slides(limit=1)[0]["id"], authored=True)
    app.replace(doc)
    return app.state()


@route("GET", "sounds/{name}")
def builtin_sound(app, req):
    try:
        _, raw = sounds.builtin(req.params["name"])
    except KeyError as exc:
        raise BadRequest("SPT has no sound of that name.") from exc
    return Response(200, raw, "audio/wav", {"Cache-Control": "private, max-age=3600"})


@route("GET", "media/{asset_id}")
def media(app, req):
    """A sound in the deck. Media elements ask for byte ranges, so single ranges are answered."""
    mime, raw = app.document.audio_asset(req.params["asset_id"])
    headers = {"Cache-Control": "private, max-age=31536000, immutable", "Accept-Ranges": "bytes"}
    wanted = re.fullmatch(r"bytes=(\d*)-(\d*)", req.headers.get("range", ""))
    if not wanted or wanted.groups() == ("", ""):
        return Response(200, raw, mime, headers)
    first, last = wanted.groups()
    start = int(first) if first else max(0, len(raw) - int(last))
    end = min(int(last), len(raw) - 1) if first and last else len(raw) - 1
    if start > end:
        return Response(416, b"", "text/plain", {**headers, "Content-Range": f"bytes */{len(raw)}"})
    headers["Content-Range"] = f"bytes {start}-{end}/{len(raw)}"
    return Response(206, raw[start : end + 1], mime, headers)


@route("POST", "sound")
def add_sound(app, req):
    """A built-in or uploaded sound for the deck's music, a slide's arrival or one effect, as one undo step."""
    app.check(req.query)
    doc, slide, target = app.document, req.query.get("slide"), req.query.get("target")
    if name := req.query.get("builtin"):
        try:
            filename, raw = sounds.builtin(name)
        except KeyError as exc:
            raise BadRequest("SPT has no sound of that name.") from exc
        media_type = "audio/wav"
    else:
        filename = req.str_query("name", max_len=260)
        raw = req.bytes(UPLOAD_LIMIT)
        media_type = audio_type(raw, filename)
        if not media_type:
            raise BadRequest("Choose an MP3, WAV, OGG or M4A sound file.")
    if target == "music":
        volume = (doc.music or {}).get("volume", 0.6)
        loop = (doc.music or {}).get("loop", True)

        def operations(asset):
            return [{"op": "set_music", "music": {"asset_id": asset, "volume": volume, "loop": loop}}]

    elif target == "transition":
        transition = doc.slide_details(slide, include_elements=False)["transition"]

        def operations(asset):
            spec = {**transition, "sound": {"asset_id": asset, "volume": 1.0}}
            return [{"op": "set_transition", "slide_id": slide, "transition": spec}]

    elif target == "effect":

        def operations(asset):
            sound = {"asset_id": asset, "volume": 1.0}
            return [{"op": "set_effect_sound", "slide_id": slide, "track_id": req.query.get("track"), "sound": sound}]

    else:
        raise BadRequest("Say what the sound is for.")
    doc.apply_with_asset(raw, operations, media_type=media_type, filename=filename)
    app.show = None
    return app.state(slide)


@route("POST", "share")
def make_copy(app, req):
    """The body is a line of options followed by the slide pictures the editor drew, when the format needs them."""
    app.check(req.query)
    options, pictures = share.split_pictures(req.bytes(share.PICTURE_LIMIT))
    raw, mime, name = share.build(
        app.document, req.query.get("format"), options=options, pictures=pictures, client_dir=app.client_dir
    )
    return file_response(raw, name, mime)


@route("POST", "edit")
def edit(app, req):
    data = req.json()
    app.check(data)
    doc = app.document
    slide = data.get("slide")
    action = data.get("action", "apply")
    if action == "undo":
        doc.undo()
    elif action == "redo":
        doc.redo()
    elif action == "apply":
        order = [s["id"] for s in doc.query_slides(limit=None)]
        result = doc.apply(data["operations"], expected_revision=doc.revision, amend=data.get("amend") is True)
        if data.get("select_added_slide"):
            added = set(result.changed_ids)
            slide = next((s["id"] for s in doc.query_slides(limit=None) if s["id"] in added), slide)
        slide = _nearest(doc, order, slide)
    else:
        raise BadRequest("Unknown edit command.")
    app.show = None
    return app.state(slide)


def _nearest(doc, order, slide):
    """`slide`, or if it has just been removed, the one now in its place."""
    now = [s["id"] for s in doc.query_slides(limit=None)]
    if slide in now or slide not in order:
        return slide
    return now[min(order.index(slide), len(now) - 1)]


@route("POST", "copy")
def copy(app, req):
    """Copy a slide, or some of its objects; with `cut`, remove them in the same step."""
    data = req.json()
    app.check(data)
    doc, slide, ids = app.document, data.get("slide"), data.get("element_ids")
    view = data.get("view", slide)  # the slide on screen, which a menu on another thumbnail leaves alone
    if ids == "all":
        ids = doc.slide_details(slide, include_elements=False)["object_ids"]
        if not ids:
            raise BadRequest("That slide has nothing on it to copy.")
    clip = doc.copy(slide, ids)
    if data.get("cut"):
        if ids is None:
            operations = [{"op": "remove_slide", "slide_id": slide, "unlink": True}]
        else:
            chosen = {e["id"] for e in clip["elements"]}
            operations = [
                {"op": "remove_element", "element_id": e["id"], "cascade": True}
                for e in clip["elements"]
                if e["parent_id"] not in chosen
            ]
        order = [s["id"] for s in doc.query_slides(limit=None)]
        doc.apply(operations, expected_revision=doc.revision)
        view = _nearest(doc, order, view)
        app.show = None
    app.clip = clip
    return app.state(view)


@route("POST", "paste")
def paste(app, req):
    """A copied slide goes after `slide`; copied objects go onto it."""
    data = req.json()
    app.check(data)
    doc, slide = app.document, data.get("slide")
    # Duplicating is a copy and paste that leaves what is on the clipboard alone.
    clip = doc.copy(slide, data["duplicate"]) if data.get("duplicate") else app.clip
    if not clip:
        raise BadRequest("Copy a slide or an object first.")
    order = [s["id"] for s in doc.query_slides(limit=None)]
    if slide not in order:
        raise BadRequest("That slide no longer exists.")
    result = doc.paste(clip, slide_id=slide, index=order.index(slide) + 1, expected_revision=doc.revision)
    app.show = None
    if clip["kind"] == "slide":
        added = set(result.changed_ids)
        return app.state(next(s["id"] for s in doc.query_slides(limit=None) if s["id"] in added))
    state = app.state(slide)
    state["selected_objects"] = [i for i in state["slide"]["object_ids"] if i in set(result.changed_ids)]
    return state


# ------------------------------------------------------------------------------------------------------------- agents
@route("GET", "assistant", locked=False)
def assistant_status(app, req):
    return app.assistant.status()


@route("POST", "assistant/outline", locked=False)
def read_document(app, req):
    with app.lock:
        if "generation" in req.query or "revision" in req.query:
            app.check(req.query)
        version = {"generation": app.generation, "revision": app.document.revision}
    outline = app.assistant.read_document(req.str_query("name", max_len=260), req.bytes(UPLOAD_LIMIT))
    with app.lock:
        app.remember(version, "reader", outline)
    return outline


@route("POST", "assistant/outline/apply", locked=False)
def add_outline(app, req):
    """The chosen slides of the document just read go after the current slide, as one undoable step."""
    data = req.json()
    with app.lock:
        outline = app.proposal(data, "reader", "outline_id")
        picks = data.get("picks")
        if (not isinstance(picks, list) or not picks or len(picks) > len(outline["slides"])
                or any(type(i) is not int or not 0 <= i < len(outline["slides"]) for i in picks)
                or len(set(picks)) != len(picks)):
            raise BadRequest("Choose at least one slide and select each slide once.")
        doc = app.document
        before = doc.revision
        operations, added = _outline_operations(doc, outline, picks, data.get("slide"))
        doc.apply(operations, expected_revision=before)
        app.show = None
        state, deck, after = app.state(added[0]), doc.document_id, doc.revision
    state["audit"] = app.assistant.record(
        "slides.imported",
        "slai.reader_agent",
        deck,
        before,
        after,
        {"source": outline["name"], "sha256": outline["sha256"], "slides": len(added),
         "pages": [i + 1 for i in picks], "partial": bool(outline.get("partial") or outline.get("truncated"))},
    )
    return state


def _outline_operations(doc, outline, picks, current):
    slides = doc.query_slides(limit=None)
    order = [s["id"] for s in slides]
    if current not in order:
        raise BadRequest("That slide no longer exists.")
    index = order.index(current) + 1
    canvas = doc.compile_slide(current, authored=True)["canvas"]
    width, height = canvas["width"], canvas["height"]
    scale = height / 540
    source = {"kind": "document", "name": outline["name"], "sha256": outline["sha256"]}
    operations, added = [], []

    def text(slide_id, name, value, top, tall, size):
        element = str(uuid4())
        bounds = {
            "x": round(width * 0.06, 3),
            "y": round(height * top, 3),
            "width": round(width * 0.88, 3),
            "height": round(height * tall, 3),
        }
        operations.append(
            {
                "op": "insert_object",
                "slide_id": slide_id,
                "element_id": element,
                "kind": "text",
                "name": name,
                "bounds": bounds,
                "text": value.split("\n")[0],
                "style": {"font_size": round(size * scale, 2), "text_fit": "auto"},
            }
        )
        if "\n" in value:  # one paragraph per line, as when it is typed
            operations.append({"op": "set_text", "element_id": element, "text": value})

    for offset, pick in enumerate(picks):
        planned, slide_id = outline["slides"][pick], str(uuid4())
        added.append(slide_id)
        operations.append(
            {"op": "add_slide", "slide_id": slide_id, "title": planned["title"], "index": index + offset}
        )
        text(slide_id, "Heading", planned["title"], 0.07, 0.17, 36)
        if planned["lines"]:
            text(slide_id, "Body", "\n".join(planned["lines"]), 0.28, 0.66, 22)
        operations.append(
            {
                "op": "update_slide",
                "slide_id": slide_id,
                "updates": {"notes": planned["notes"], "source_refs": [source]},
            }
        )
    # Only replace the pristine placeholder. An empty slide may still contain private notes or comments.
    original = doc.slide_details(current, include_elements=False)
    if (len(order) == 1 and doc.revision == 1 and original["title"] == "Title slide"
            and not any(original[k] for k in ("object_ids", "notes", "comments", "source_refs", "background", "hidden"))
            and original["transition"] == {"kind": "cut", "duration": 0.0}
            and not any(original["timeline"].values())):
        operations.append({"op": "remove_slide", "slide_id": current, "unlink": True})
    return operations, added


@route("POST", "assistant/slides")
def review_slides(app, req):
    data = req.json()
    app.check(data)
    return slide_checks(app.document, Scope.parse(data))


@route("POST", "assistant/proofread", locked=False)
def proofread(app, req):
    data = req.json()
    ignore = data.get("ignore", [])
    if not isinstance(ignore, list):
        raise BadRequest("Expected a list of words to ignore.")
    ignore = [w for w in ignore if isinstance(w, str)][:2000]
    scope = Scope.parse(data)
    with app.lock:
        app.check(data)
        texts = deck_texts(app.document, alt_text=True, scope=scope)
        revision = app.document.revision
    proposal = {"scope": scope.kind}
    result = app.assistant.proofread(
        texts, revision, root=find_slai_root(), language=data.get("language", "en"), ignore=ignore, proposal=proposal
    )
    with app.lock:
        app.remember(data, "language", proposal)
    return result


@route("POST", "assistant/proofread/apply", locked=False)
def correct(app, req):
    data = req.json()
    with app.lock:
        report = app.proposal(data, "language", "report_id")
        doc = app.document
        before = doc.revision
        operations, count = corrections(doc, report, data.get("fixes"))
        doc.apply(operations, expected_revision=before)
        app.show = None
        state, deck, after = app.state(data.get("slide")), doc.document_id, doc.revision
    state["corrected"] = count
    actor = "slai.language_agent" if any(p.startswith("SLAI ") for p in report["providers"]) else "slai.writer"
    state["audit"] = app.assistant.record(
        "text.corrected", actor, deck, before, after,
        {"corrections": count, "scope": report["scope"], "language": report["language"], "providers": report["providers"]},
    )
    return state


@route("POST", "assistant/privacy", locked=False)
def privacy(app, req):
    data = req.json()
    with app.lock:
        app.check(data)
        texts = deck_texts(app.document, privacy=True, scope=Scope.parse(data))
    result = app.assistant.privacy(texts)
    with app.lock:
        app.check(data)
    return result


@route("GET", "assistant/history", locked=False)
def history(app, req):
    with app.lock:
        deck = app.document.document_id
    return app.assistant.history(deck)


@route("POST", "show/start")
def start_show(app, req):
    data = req.json()
    app.check(data)
    app.show = app.document.start_show(
        slide_id=data.get("slide"), reduced_motion=data.get("reduced_motion")
    )
    app.show_id = token_hex(12)
    return {**app.show.frame(presenter=True), "show_id": app.show_id}


@route("GET", "show/frame")
def frame(app, req):
    if app.show is None:
        return {"idle": True}
    since = (
        int(req.query["since"])
        if req.query.get("show_id") == app.show_id and "since" in req.query
        else None
    )
    presenter = req.query.get("view") == "presenter"
    result = app.show.frame(presenter=presenter, since=since)
    if presenter and req.query.get("show_id") != app.show_id:
        result["slides"] = app.document.query_slides(limit=None)
    return {**result, "show_id": app.show_id}


@route("POST", "show/control")
def control(app, req):
    data = req.json()
    if app.show is None or app.show_id != data.get("show_id"):
        raise Conflict("The show has changed.")
    if type(data.get("sequence")) is not int:
        raise BadRequest("Show position is required.")
    if data["action"] == "stop":
        if data["sequence"] != app.show.sequence:
            raise Conflict("Show position changed.")
        app.show = None
        return {"idle": True}
    app.show.control(data["action"], target=data.get("target"), expected_sequence=data["sequence"])
    return {**app.show.frame(presenter=data.get("view") == "presenter"), "show_id": app.show_id}


class StudioServer(LocalServer):
    def server_close(self):
        super().server_close()
        saver = self.app.autosave
        if saver.timer:
            saver.timer.cancel()
        saver.flush(self.app.generation)


def make_server(document, *, token, port=0, data_dir=None, client_dir=None, assistant=None, write_file=False):
    """``data_dir`` keeps the appearance settings between runs; without it they last as long as the process."""
    options = ServerOptions(
        token=token,
        client_dir=Path(client_dir) if client_dir else ROOT / "dist",
        port=port,
        tools_web_dir=TOOLS_WEB,
        asset_dirs=(shared_assets_dir(), WRITER_ASSETS),
        max_body_bytes=8 * 1024 * 1024,
    )
    prefs = Prefs(Path(data_dir) / "preferences.json", APPEARANCE) if data_dir else None
    studio = Studio(document, prefs, assistant or Assistant(data_dir), options.client_dir, data_dir, write_file)
    return StudioServer(studio, Identity("spt", "SLAI Presentation"), ROUTES, options)
