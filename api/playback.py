"""Presenter and audience show control HTTP endpoints."""

from secrets import token_hex

from applications.tools.errors import BadRequest, Conflict

from .routing import route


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
