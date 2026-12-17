"""Assistant review, import, approval, privacy and provenance HTTP endpoints."""

from uuid import uuid4

from applications.tools.errors import BadRequest
from applications.tools.slai import find_slai_root

from ..app.settings import UPLOAD_LIMIT
from ..review import Scope, corrections, deck_texts, slide_checks
from .routing import check_session, route


def _revalidate(app, req, version):
    """Capture a request's deck version; do not retain its mutable body."""
    def check():
        with app.lock:
            check_session(app, req)
            app.check(version)
    return check


@route("GET", "assistant", locked=False)
def assistant_status(app, req):
    return app.assistant.status()


@route("POST", "assistant/outline", locked=False)
def read_document(app, req):
    with app.lock:
        check_session(app, req)
        if "generation" in req.query or "revision" in req.query:
            app.check(req.query)
        version = {"generation": app.generation, "revision": app.document.revision}
    outline = app.assistant.read_document(req.str_query("name", max_len=260), req.bytes(UPLOAD_LIMIT),
                                          revalidate=_revalidate(app, req, version))
    with app.lock:
        check_session(app, req)
        app.remember(version, "reader", outline)
    return outline


@route("POST", "assistant/outline/apply", locked=False)
def add_outline(app, req):
    """The chosen slides of the document just read go after the current slide, as one undoable step."""
    data = req.json()
    with app.lock:
        check_session(app, req)
        outline = app.proposal(data, "reader", "outline_id")
        picks = data.get("picks")
        if (not isinstance(picks, list) or not picks or len(picks) > len(outline["slides"])
                or any(type(i) is not int or not 0 <= i < len(outline["slides"]) for i in picks)
                or len(set(picks)) != len(picks)):
            raise BadRequest("Choose at least one slide and select each slide once.")
        doc = app.document
        before = doc.revision
        operations, added = _outline_operations(doc, outline, picks, data.get("slide"))
        event, local = app.apply_assistant(outline, operations, "slides.imported", "slai.reader_agent")
        app.show = None
        state, deck, after = app.state(added[0]), doc.document_id, doc.revision
    state["audit"] = app.assistant.record(
        "slides.imported",
        "slai.reader_agent",
        deck,
        before,
        after,
        {"source": outline["name"], "sha256": outline["sha256"], "slides": len(added),
         "pages": [i + 1 for i in picks], "partial": bool(outline.get("partial") or outline.get("truncated")),
         "proposal_digest": outline["digest"]},
        event_id=event,
    )
    state["audit"].update(local=local, event_id=event)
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

    # In a template deck the new slides use its "Title and content" layout and fill its placeholders, so they look like the rest.
    now = next((l for l in doc.layouts if l["id"] == doc.slide_details(current, include_elements=False)["layout_id"]), None)
    content = now and now.get("template") and next(
        (l for l in doc.layouts if l["template"] == now["template"] and l["role"] == "content"), None)
    for offset, pick in enumerate(picks):
        planned, slide_id = outline["slides"][pick], str(uuid4())
        added.append(slide_id)
        operations.append(
            {"op": "add_slide", "slide_id": slide_id, "title": planned["title"], "index": index + offset,
             **({"layout_id": content["id"]} if content else {})}
        )
        if content:
            fills = {"title": planned["title"], **({"body": "\n".join(planned["lines"])} if planned["lines"] else {})}
            operations.append({"op": "fill_placeholders", "slide_id": slide_id, "fills": fills})
        else:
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
        check_session(app, req)
        app.check(data)
        texts = deck_texts(app.document, alt_text=True, scope=scope)
        revision = app.document.revision
        version = {"generation": app.generation, "revision": revision}
    proposal = {"scope": scope.kind, "selection": {"slide": scope.slide, "element_ids": sorted(scope.ids)}}
    result = app.assistant.proofread(
        texts, revision, root=find_slai_root(), language=data.get("language", "en"), ignore=ignore, proposal=proposal,
        revalidate=_revalidate(app, req, version)
    )
    with app.lock:
        check_session(app, req)
        app.remember(version, "language", proposal)
    return result


@route("POST", "assistant/proofread/apply", locked=False)
def correct(app, req):
    data = req.json()
    with app.lock:
        check_session(app, req)
        report = app.proposal(data, "language", "report_id")
        doc = app.document
        before = doc.revision
        operations, count = corrections(doc, report, data.get("fixes"))
        actor = "slai.language_agent" if any(p.startswith("SLAI ") for p in report["providers"]) else "slai.writer"
        event, local = app.apply_assistant(report, operations, "text.corrected", actor)
        app.show = None
        state, deck, after = app.state(data.get("slide")), doc.document_id, doc.revision
    state["corrected"] = count
    state["audit"] = app.assistant.record(
        "text.corrected", actor, deck, before, after,
        {"corrections": count, "scope": report["scope"], "language": report["language"], "providers": report["providers"],
         "proposal_digest": report["digest"]},
        event_id=event,
    )
    state["audit"].update(local=local, event_id=event)
    return state


@route("POST", "assistant/privacy", locked=False)
def privacy(app, req):
    data = req.json()
    with app.lock:
        check_session(app, req)
        app.check(data)
        scope = Scope.parse(data)
        texts = deck_texts(app.document, privacy=True, scope=scope)
        version = {"generation": app.generation, "revision": app.document.revision}
    result = app.assistant.privacy(texts, revalidate=_revalidate(app, req, version))
    with app.lock:
        check_session(app, req)
        app.check(version)
    categories = {}
    for item in texts:
        field = item["where"]
        categories[field] = categories.get(field, 0) + 1
    result["coverage"] = {
        "scope": scope.kind, "submitted_blocks": categories,
        "uninspected": ["image pixels and OCR", "image and embedded-file metadata", "embedded file contents",
                        "link destinations", "other chart metadata", "package and export metadata"],
        "complete": False,  # text entity detection never certifies a portable export
    }
    return result


@route("GET", "assistant/history", locked=False)
def history(app, req):
    with app.lock:
        check_session(app, req)
        deck = app.document.document_id
    result = app.assistant.history(deck)
    with app.lock:
        check_session(app, req)
    return result


@route("GET", "assistant/local-history")
def assistant_local_history(app, req):
    return {"records": app.desk.store.assistant_history(app.document.document_id),
            "durable": app.desk.store.temp is None}
