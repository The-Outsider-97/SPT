"""Save, workspace, draft, recovery, Home and search HTTP endpoints."""

import json
from hashlib import sha256

from applications.tools.errors import BadRequest, Conflict, NotFound
from applications.tools.server import file_response
from src.utils.spt import MIME_TYPE

from ..workspace import DEFAULTS, label
from .routing import ROUTES, _refusals, check_session, route


@route("GET", "save")
def save_status(app, req):
    return app.autosave.status()


@route("POST", "save", locked=False)
def checkpoint(app, req):
    data = req.json()
    with app.lock:
        check_session(app, req)
        app.check(data)
        name = app.document.title[:96] + ".spt"
    raw = app.autosave.flush(data["generation"], True, data["revision"], detached=data.get("detached") is True)
    if not raw:
        raise Conflict("The deck changed during saving.")
    with app.lock:
        check_session(app, req)
        app.check(data)
        app.pending_save = (app.document.revision, sha256(raw).hexdigest(), data.get("detached") is True)
    return file_response(raw, name, MIME_TYPE)


@route("POST", "saved")
def saved(app, req):
    """The client acknowledges a successful write, or the start of a browser download."""
    data = req.json()
    app.check(data)
    pending = app.pending_save
    if not pending or pending[0] != app.document.revision or pending[2] != (data.get("detached") is True):
        raise Conflict("Save the current version first.")
    if data.get("name"):
        app.filename = label(data["name"])
    if data.get("detached") is True:
        app.location = app.autosave.path = None
    app.autosave.expected = pending[1]
    app.autosave.portable = app.document.revision
    app.pending_save = None
    with app.desk.guard:
        app.desk.persist()
    return app.summary()


@ROUTES.route("GET", "/api/workspace")
def workspace(app, req):
    with app.guard:
        if app.closing:
            raise Conflict("The application is closing.")
        return app.listing()


@ROUTES.route("POST", "/api/workspace")
def layout(app, req):
    with _refusals():
        data = req.json()
        action = data.get("action", "view")
        with app.guard:
            if app.closing:
                raise Conflict("The application is closing.")
        if action == "close":
            return app.close_tabs(data["tabs"], data.get("discard") is True)
        if action == "reopen":
            with app.guard:
                if not app.recent:
                    raise BadRequest("No recently closed presentation.")
                sid, title = app.recent[0]
                doc = app.store.recover(sid, True)
                deck = app.create(doc, name=title)
                app.recent.pop(0)
            return deck.state()
        if action == "view":
            return app.update_layout(data)
        raise BadRequest("Unknown workspace command.")


@route("POST", "autosave")
def preferences(app, req):
    saver = app.autosave
    desk = app.desk
    with desk.guard:
        enable = not desk.settings["restore"]
        desk.settings.update({**DEFAULTS, **saver.store.prefs.update(req.json())})
        for deck in desk.sessions.values():
            if enable and desk.settings["restore"]:
                desk.pin(deck)
            deck.autosave.changed(True)
        if desk.settings["restore"]:
            desk.persist()
        else:
            desk.store.layout({})
    return saver.status()


@route("GET", "recovery")
def recovery_list(app, req):
    return [row for row in app.autosave.store.history() if row["session"] not in app.desk.sessions]


@route("POST", "recovery")
def recovery(app, req):
    data = req.json()
    app.check(data)
    session = data["session"]
    if session in app.desk.sessions:
        raise BadRequest("The current session is still active.")
    if data["action"] == "discard":
        app.autosave.store.discard(session)
        return {"ok": True}
    if data["action"] not in {"manual", "recover"}:
        raise BadRequest("Unknown recovery command.")
    doc = app.autosave.store.recover(session, data["action"] == "manual", data.get("snapshot"))
    doc.compile_slide(doc.query_slides(limit=1)[0]["id"], authored=True)
    if "sid" in req.params:
        deck = app.desk.create(doc, recovered=True)
        app.autosave.store.draft_transfer(session, deck.generation)
        return deck.state()
    app.replace(doc)
    return app.state()


def _draft_body(data):
    """What the editor may keep as a draft: the operations that would finish the work, what the document held when it began,
    and words for the person. Operations are checked again, like any other edit, when a draft is restored."""
    body = data.get("body")
    if not isinstance(body, dict) or set(body) - {"slide", "ops", "expect", "summary", "preview", "targets"}:
        raise BadRequest("Invalid draft.")
    if not isinstance(body.get("slide"), str) or not isinstance(body.get("ops"), list) or len(body["ops"]) > 200 \
            or not all(isinstance(op, dict) for op in body["ops"]):
        raise BadRequest("Invalid draft.")
    if not isinstance(body.get("summary", ""), str) or len(body.get("summary", "")) > 400:
        raise BadRequest("Invalid draft.")
    return body


@route("POST", "drafts")
def draft_put(app, req):
    """Keep the work in progress. The answer is sent after the write is on disk, so the editor knows what is safe."""
    data = req.json()
    if not app.autosave.settings["enabled"]:
        return {"accepted": False, "reason": "disabled"}
    base = data.get("base")
    return app.autosave.store.draft_put(app.generation, app.document.document_id, base, data.get("kind"), data.get("key"),
                                        data.get("seq"), _draft_body(data))


@route("POST", "drafts/close")
def draft_close(app, req):
    data = req.json()
    app.autosave.store.draft_close(app.generation, data.get("key"), data.get("state"), data.get("seq"))
    return {"ok": True}


@route("POST", "drafts/discard")
def draft_discard(app, req):
    data = req.json()
    session = data.get("session") or app.generation
    if not isinstance(session, str): raise BadRequest("Choose a draft.")
    app.autosave.store.draft_discard(session, data.get("key"))
    return {"ok": True}


def _draft_row(app, row):
    deck = app.desk.sessions.get(row["session"])
    item = {k: row[k] for k in ("session", "key", "seq", "document", "base", "kind", "state", "saved")}
    if row.get("damaged"):
        return {**item, "damaged": True}
    body = row["body"]
    item.update(summary=body.get("summary", ""), preview=body.get("preview"), slide=body["slide"], expect=body.get("expect"), ops=len(body["ops"]))
    if deck:
        item.update(open=True, title=deck.document.title, current=deck.document.revision, changed=row["base"] < deck.document.revision)
    else:
        item.update(open=False)
    return item


@route("GET", "drafts")
def drafts_list(app, req):
    """Unfinished edits of this presentation, as the editor offers them when it opens."""
    return [_draft_row(app, r) for r in app.autosave.store.drafts(app.generation)]


@route("POST", "drafts/restore")
def draft_restore(app, req):
    """Finish a draft: its operations are applied as one edit, so one Undo takes it back. Safe to repeat: a draft that is already
    closed does nothing. The editor decides about conflicts before it calls this (see drafts.ts)."""
    data = req.json()
    app.check(data)
    rows = [r for r in app.autosave.store.drafts(app.generation) if r["key"] == data.get("key")]
    if not rows:
        return {"applied": False, "reason": "closed"}
    row = rows[0]
    if row.get("damaged"):
        raise BadRequest("This draft was damaged and cannot be restored.")
    body = row["body"]
    if row["base"] != app.document.revision and data.get("force") is not True:
        # The presentation is not the one this edit began on. Never apply it over newer work without being told to.
        raise Conflict("The presentation changed after this edit began. Review it before restoring.")
    app.document.apply(body["ops"], expected_revision=app.document.revision)
    app.autosave.store.draft_close(app.generation, row["key"], "committed")
    return {"applied": True, "state": app.state(body["slide"])}


@route("GET", "home")
def home(app, req):
    """Everything Home lists: unfinished work, latest and favourite presentations, with what can be done with each."""
    desk, store = app.desk, app.autosave.store
    open_by_document = {}
    for sid, deck in desk.sessions.items():
        open_by_document.setdefault(deck.document.document_id, sid)
    groups = {}
    for row in store.history():
        if row["session"] not in desk.sessions:
            groups.setdefault(row["session"], []).append(row)
    recovered = []
    for session, rows in groups.items():
        latest = next((r for r in rows if not r["manual"]), None)
        manual = next((r for r in rows if r["manual"]), None)
        if latest and (not manual or manual["revision"] < latest["revision"]):
            recovered.append({"kind": "snapshot", "session": session, "title": latest["title"], "saved": latest["saved"],
                              "revision": latest["revision"], "size": latest["size"], "document": latest["document"],
                              "manual": bool(manual)})
    for row in store.drafts():
        if row["session"] in desk.sessions and row["session"] == app.generation and req.query.get("live") == "1":
            continue
        item = _draft_row(app, row)
        item["kind_of"] = row["kind"]
        item["kind"] = "draft"
        item["title"] = item.get("title") or next((r["title"] for r in groups.get(row["session"], [])), "Unsaved presentation")
        recovered.append(item)

    def availability(document):
        if document in open_by_document:
            return {"availability": "open", "session": open_by_document[document]}
        found = store.snapshot_for(document)
        if found:
            return {"availability": "recovery", "session": found[0], "revision": found[1]}
        return {"availability": "missing"}

    latest = [{**r, **availability(r["document"])} for r in store.recents()]
    favorites = [{**r, **availability(r["document"])} for r in store.favorites(req.query.get("sort", "manual"))]
    pinned = {f["document"] for f in favorites}
    for item in latest:
        item["favorite"] = item["document"] in pinned
    return {"recovered": recovered, "latest": latest, "favorites": favorites, "open": list(desk.sessions),
            "settings": {"home": desk.settings["home"], "enabled": desk.settings["enabled"], "restore": desk.settings["restore"]}}


@route("POST", "home/favorite")
def home_favorite(app, req):
    data = req.json()
    desk, store = app.desk, app.autosave.store
    document = data.get("document")
    deck = next((d for d in desk.sessions.values() if d.document.document_id == document), None)
    entry = next((r for r in store.recents() if r["document"] == document), None)
    if deck:
        title, name = deck.document.title, deck.filename
    elif entry:
        title, name = entry["title"], entry["name"]
    elif data.get("pin") is False:
        title = name = ""
    else:
        raise BadRequest("Open this presentation before pinning it.")
    store.favorite(document, title, name, data.get("pin") is True, data.get("position"))
    return {"ok": True}


@route("POST", "home/clear")
def home_clear(app, req):
    app.autosave.store.clear_recents()
    return {"ok": True}


@route("POST", "home/open")
def home_open(app, req):
    """Open a Latest or Favourite entry again: its tab if it is open, else its newest recovery copy."""
    data = req.json()
    desk, store = app.desk, app.autosave.store
    document = data.get("document")
    for sid, deck in desk.sessions.items():
        if deck.document.document_id == document:
            return {"select": sid}
    found = store.snapshot_for(document)
    if not found:
        raise NotFound("No copy of this presentation is kept here any more. Open its file again.")
    session, revision, manual = found
    doc = store.recover(session, manual, revision)
    entry = next((r for r in store.recents() if r["document"] == document), None)
    deck = desk.create(doc, name=entry["name"] if entry else None, recovered=not manual)
    return {"state": deck.state()}


@route("GET", "find")
def find_text(app, req):
    """Preview for Find and Replace: every place the words occur, in this slide or the whole deck. Nothing is changed."""
    q = req.query
    return app.document.find_text(req.str_query("find", max_len=500), scope=q.get("scope", "slide"), slide_id=q.get("slide"),
                                  case_sensitive=q.get("case") == "1", whole_word=q.get("whole") == "1")


@route("GET", "recovery/preview")
def recovery_preview(app, req):
    """The first slide of a recovery copy, drawn without opening it."""
    store = app.autosave.store
    doc = store.recover(req.str_query("session", max_len=100), req.query.get("manual") == "1",
                        int(req.query["revision"]) if req.query.get("revision") else None)
    first = doc.query_slides(limit=1)[0]["id"]
    svg, _ = doc.to_svg(first)
    return {"title": doc.title, "slides": len(doc.query_slides(limit=None)), "revision": doc.revision, "svg": svg.decode("utf-8")}


def _digests(doc):
    out = {}
    for slide in doc.query_slides(limit=None):
        out[slide["id"]] = (slide["title"], sha256(json.dumps(doc.slide_details(slide["id"]), sort_keys=True, default=str).encode()).hexdigest())
    return out


@route("GET", "recovery/compare")
def recovery_compare(app, req):
    """A recovery copy against the same presentation as it is open now, or against its last manual save."""
    desk, store = app.desk, app.autosave.store
    session = req.str_query("session", max_len=100)
    revision = int(req.query["revision"]) if req.query.get("revision") else None
    copy = store.recover(session, False, revision)
    other, against = None, None
    for deck in desk.sessions.values():
        if deck.document.document_id == copy.document_id:
            other, against = deck.document, "the open presentation"
            break
    if other is None:
        try:
            other, against = store.recover(session, True), "the last file save"
        except BadRequest:
            pass
    result = {"title": copy.title, "revision": copy.revision, "slides": len(copy.query_slides(limit=None)), "against": against}
    if other is None:
        return {**result, "changes": None}
    a, b = _digests(copy), _digests(other)
    result.update(other_slides=len(b), changes={
        "added": [a[k][0] for k in a if k not in b], "removed": [b[k][0] for k in b if k not in a],
        "changed": [a[k][0] for k in a if k in b and a[k][1] != b[k][1]]})
    return result
