"""Native editing, clipboard, data, templates, sound and export HTTP endpoints."""

import re
from uuid import uuid4

from applications.tools.errors import BadRequest, Conflict
from applications.tools.server import Response, file_response
from src.utils.presentation_formats import spt_shapes as shapes
from src.utils.presentation_formats import spt_charts, spt_diagrams, spt_draw, spt_import, spt_tables
from src.utils.presentation_formats.spt_embeds import audio_type
from src.utils.presentation_formats.spt_types import DEFAULT_LIMITS
from src.utils.presentation_formats.utils.spt_errors import ValidationError as DataError
from src.utils.spt import MIME_TYPE, SPTDocument

from .. import share, sounds
from ..app.settings import UPLOAD_LIMIT
from ..templates import CATEGORIES, card, identity
from ..workspace import label
from .routing import check_session, route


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


@route("POST", "data/import", locked=False)
def data_import(app, req):
    """Read a CSV, TSV, JSON, YAML or spreadsheet file the person chose into a grid. Nothing is stored: the editor sends the grid back with
    the edit. When `slide` and `element` name a chart, what a refresh would change is counted so the person can confirm it."""
    name = req.str_query("name", max_len=255) or "data"
    try:
        element, slide = req.query.get("element"), req.query.get("slide")
        with app.lock:
            check_session(app, req)
            revision = app.document.revision
            item = next((e for e in app.document.slide_details(slide)["elements"] if e["id"] == element), None) if element and slide else None
        out = spt_import.read(name, req.bytes(8 * 1024 * 1024))
        if item is not None and item["kind"] == "chart":
            out["compare"] = spt_import.compare(spt_import.chart_to_grid(item["payload"]), out["rows"])
            out["same"] = (item["payload"].get("data_source") or {}).get("digest") == out["source"]["digest"]
        with app.lock:
            check_session(app, req)
            if element and slide and revision != app.document.revision:
                raise Conflict("The presentation changed during data import. Refresh the chart and try again.")
    except DataError as exc:
        raise BadRequest(str(exc)) from exc
    return out


@route("POST", "data/preview", locked=False)
def data_preview(app, req):
    """The drawing a chart or diagram would have, for the live preview in its dialog. The same layout the slide, a show and the exports use."""
    body = req.json()
    width, height = float(body.get("width") or 480), float(body.get("height") or 300)
    kind, payload = body.get("kind"), body.get("payload")
    with app.lock:
        check_session(app, req)
        theme = app.document.theme
    try:
        with spt_draw.using(theme):           # the deck's own series colours, as on the slide
            if kind == "chart":
                if body.get("grid") is not None:
                    payload = {**payload, **spt_import.grid_to_chart(body["grid"], payload.get("chart_type", "column"))}
                preview = spt_charts.layout(payload, width, height)
            elif kind == "diagram":
                nodes, edges = spt_diagrams.from_outline(body.get("outline", ""), body.get("links", ""), payload.get("layout", "hierarchy"), payload)
                preview = spt_diagrams.layout({**payload, "nodes": nodes, "edges": edges}, width, height)
            else:
                raise BadRequest("Preview a chart or a diagram.")
    except DataError as exc:
        raise BadRequest(str(exc)) from exc
    with app.lock:
        check_session(app, req)
    return preview


@route("GET", "data/tables", locked=False)
def data_describe(app, req):
    """What the Data tab offers: chart families, table styles, diagram arrangements and connector routes, so the screen never hard-codes them."""
    from src.utils.presentation_formats import spt_connectors
    return {"charts": list(spt_charts.TYPES), "table_styles": list(spt_tables.STYLES), "diagrams": list(spt_diagrams.LAYOUTS),
            "routes": list(spt_connectors.ROUTES), "anchors": list(spt_connectors.ANCHORS)}


@route("GET", "shapes", locked=False)
def shape_gallery(app, req):
    """The gallery: built-in presets with their parameters and a thumbnail outline, then the person's own saved shapes."""
    return {**shapes.listing(), "mine": app.desk.store.shapes()}


@route("POST", "shapes/save")
def shape_keep(app, req):
    """Keep one shape's outline (not its text) to insert again in any presentation."""
    body = req.json()
    item = next((e for e in app.document.slide_details(body.get("slide"))["elements"] if e["id"] == body.get("element_id")), None) \
        if body.get("slide") else None
    if item is None or item["kind"] != "shape" or "geometry" not in item["payload"]:
        raise BadRequest("Choose one shape that has an outline.")
    name = str(body.get("name") or item["name"]).strip()[:60] or "My shape"
    b = item["bounds"]
    keep = {"id": str(uuid4()), "name": name, "aspect": round(b["width"] / b["height"], 4) if b["height"] else 1,
            "geometry": item["payload"]["geometry"], "contours": item["payload"].get("contours", []),
            "style": {k: v for k, v in item["style"].items() if k in {"fill", "stroke", "stroke_width"}}}
    app.desk.store.keep_shape(keep)
    return {**shapes.listing(), "mine": app.desk.store.shapes(), "saved": keep["id"]}


@route("POST", "shapes/delete", locked=False)
def shape_drop(app, req):
    app.desk.store.drop_shape(str(req.json().get("id", "")))
    return {**shapes.listing(), "mine": app.desk.store.shapes()}


# ---------------------------------------------------------------- templates

@route("GET", "templates", locked=False)
def template_list(app, req):
    lib = app.desk.library
    limit, offset = req.query.get("limit"), req.query.get("offset", "0")
    if (limit and not str(limit).isdigit()) or not str(offset).isdigit():
        raise BadRequest("limit and offset are whole numbers.")
    return {"templates": lib.cards(req.query.get("q", ""), req.query.get("category", ""), int(limit) if limit else None, int(offset)),
            "categories": list(CATEGORIES)}


@route("GET", "templates/{template_id}/layouts/{layout}", locked=False)
def template_scene(app, req):
    return app.desk.library.scene(req.params["template_id"], req.params["layout"])


@route("GET", "templates/{template_id}/export", locked=False)
def template_export(app, req):
    template = app.desk.library.get(req.params["template_id"])
    return file_response(SPTDocument.template_deck(template).dumps(), label(template["name"])[:96] + " template.spt", MIME_TYPE)


@route("POST", "templates/import", locked=False)
def template_import(app, req):
    return card(app.desk.library.imported(req.bytes(DEFAULT_LIMITS.max_archive_bytes)))


@route("POST", "templates/manage", locked=False)
def template_manage(app, req):
    result = app.desk.library.manage(req.json())
    return card(result) if "layouts" in result else result


@route("POST", "templates/new")
def template_new(app, req):
    data = req.json()
    app.check(data)
    doc = SPTDocument.from_template(app.desk.library.get(data["template"]), label(data.get("title", "Untitled")))
    return app.desk.create(doc).state()


@route("POST", "templates/edit")
def template_open(app, req):
    data = req.json()
    app.check(data)
    template = app.desk.library.get(data["template"])
    return app.desk.create(SPTDocument.template_deck(template)).state()


@route("POST", "templates/save")
def template_save(app, req):
    """Keep this presentation as a template: the one being edited, or a new one made from its master and chosen slides."""
    data = req.json()
    app.check(data)
    doc, lib = app.document, app.desk.library
    name = str(data.get("name", "")).strip()[:120]
    if doc.template_edit:
        template, warnings = doc.to_template(name=name or None, description=data.get("description"), category=data.get("category"))
        # The version this deck was opened from is what the save must still find; another window's save or delete is a conflict.
        opened = (doc.template_edit or {}).get("version")
        saved = lib.save(template, as_new=data.get("as_new") is True, name=name or None,
                         expected_version=opened if isinstance(opened, int) else None)
        # Saving a new version replaces the layouts the deck shows, so it keeps editing the saved one.
        doc.set_template_identity(saved)
    else:
        if not name:
            raise BadRequest("Give the template a name.")
        template = doc.extract_template(template_id=lib._fresh_id(name), name=name, description=str(data.get("description", ""))[:600],
                                        category=data.get("category") if data.get("category") in CATEGORIES else "Custom",
                                        slide_ids=data.get("slide_ids"))
        saved, warnings = lib.save(template, as_new=True), []
    return {"template": card(saved), "warnings": warnings, "tab": app.summary()}


@route("POST", "templates/apply")
def template_apply(app, req):
    data = req.json()
    app.check(data)
    doc, lib = app.document, app.desk.library
    template = lib.get(data["template"])
    scope = data.get("scope", "all")
    slide = data.get("slide")
    kwargs = {"scope": scope, "slide_ids": data.get("slide_ids") or None, "layout": data.get("layout") or None}
    if data.get("preview"):
        trial = doc.snapshot()
        result = trial.apply_template(template, **kwargs)
        changed = [s for s in trial.query_slides(limit=None) if s["id"] in set(result.changed_ids)]
        before = {s["id"]: s for s in doc.query_slides(limit=None)}
        shown = [s["id"] for s in changed if s["id"] in before][:6]
        if slide in before and slide not in shown:
            shown = [slide] + shown[:5]
        return {"template": identity(template), "revision": doc.revision,
                "warnings": list(result.warnings), "slides": len(changed),
                "scenes": [{"id": i, "scene": trial.compile_slide(i, authored=True)} for i in shown],
                "kept": sum(1 for w in result.warnings if "kept" in w)}
    # A preview was made from one version of the template; apply only what was shown.
    seen = data.get("template_digest")
    if seen is not None and seen != identity(template)["digest"]:
        raise Conflict("The template changed after the preview. Look at the preview again before applying.",
                       details={"template": identity(template)})
    order = [s["id"] for s in doc.query_slides(limit=None)]
    result = doc.apply_template(template, expected_revision=doc.revision, **kwargs)
    app.show = None
    out = app.state(_nearest(doc, order, slide))
    out["warnings"] = list(result.warnings)
    return out


@route("POST", "edit")
def edit(app, req):
    data = req.json()
    app.check(data)
    doc = app.document
    slide = data.get("slide")
    action = data.get("action", "apply")
    warnings = ()
    prior_title = doc.title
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
        warnings = result.warnings
    else:
        raise BadRequest("Unknown edit command.")
    if doc.title != prior_title and not app.autosave.path:
        app.filename = doc.title[:196] + ".spt"
    app.show = None
    out = app.state(slide)
    if warnings:
        out["warnings"] = list(warnings)
    return out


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
    if "slides" in data and (ids is not None or data.get("cut") or not isinstance(data["slides"], list)):
        raise BadRequest("Choose slides to copy together.")
    clip = doc.copy(data.get("slides", slide), ids)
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
    app.desk.clip = clip
    return app.state(view)


@route("POST", "paste")
def paste(app, req):
    """A copied slide goes after `slide`; copied objects go onto it."""
    data = req.json()
    app.check(data)
    doc, slide = app.document, data.get("slide")
    # Duplicating is a copy and paste that leaves what is on the clipboard alone.
    clip = doc.copy(slide, data["duplicate"]) if data.get("duplicate") else app.desk.clip
    if not clip:
        raise BadRequest("Copy a slide or an object first.")
    order = [s["id"] for s in doc.query_slides(limit=None)]
    if slide not in order:
        raise BadRequest("That slide no longer exists.")
    result = doc.paste(clip, slide_id=slide, index=order.index(slide) + 1, expected_revision=doc.revision)
    app.show = None
    if clip["kind"] in ("slide", "slides"):
        added = set(result.changed_ids)
        return app.state(next(s["id"] for s in doc.query_slides(limit=None) if s["id"] in added))
    state = app.state(slide)
    state["selected_objects"] = [i for i in state["slide"]["object_ids"] if i in set(result.changed_ids)]
    return state
