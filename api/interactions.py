"""Revision-bound interaction authoring, graph inspection and deterministic rehearsal."""
from applications.tools.errors import BadRequest
from src.utils.presentation_formats.spt_container import FEATURES
from src.utils.spt import SPTDocument

from .routing import route


def _check(app, data):
    if "declarative-interactions-v1" not in FEATURES:
        raise BadRequest("Install the paired native declarative interaction format.")
    app.check(data)


@route("GET", "interaction/graph")
def interaction_graph(app, req):
    _check(app, req.query)
    return app.document.interaction_summary()


@route("POST", "interaction/validate")
def interaction_validate(app, req):
    data = req.json()
    _check(app, data)
    ops = data.get("operations")
    if (not isinstance(ops, list) or not 1 <= len(ops) <= 64
            or any(not isinstance(op, dict) or op.get("op") not in
                   ("set_session_variables", "set_object_action", "set_session_binding", "set_slide_link")
                   for op in ops)):
        raise BadRequest("Validate a bounded batch of interaction edits.")
    # Dry run through the authoritative native transaction, not a second validator.
    copy = SPTDocument.from_bytes(app.document.dumps())
    copy.apply(ops, expected_revision=app.document.revision)
    return {"valid": True}


@route("POST", "interaction/simulate")
def interaction_simulate(app, req):
    data = req.json()
    _check(app, data)
    events = data.get("events", [])
    if not isinstance(events, list) or len(events) > 64:
        raise BadRequest("Rehearse at most 64 events before resetting.")
    clock = [0.0]
    show = app.document.start_show(slide_id=data.get("slide"), reduced_motion=True, clock=lambda: clock[0])
    trace = []
    show.frame(presenter=True)
    for event in events:
        if (not isinstance(event, dict) or set(event) - {"action", "target", "seconds"}
                or event.get("action") not in ("next", "back", "activate", "jump", "wait")):
            raise BadRequest("Unknown rehearsal event.")
        if event["action"] == "wait":
            seconds = event.get("seconds", 1.0)
            if type(seconds) not in (int, float) or not 0 <= seconds <= 60:
                raise BadRequest("Rehearsal wait must be between zero and sixty seconds.")
            clock[0] += seconds
            show.frame(presenter=True)
        else:
            if "seconds" in event:
                raise BadRequest("Only wait events have a duration.")
            clock[0] += 1.0
            show.frame(presenter=True)
            show.control(event["action"], target=event.get("target"), expected_sequence=show.sequence)
        trace.append({"event": event["action"], "slide": show.slide_id, "sequence": show.sequence})
    frame = show.frame(presenter=True)
    # No notes, assets, agent work, live show mutations or authored changes.
    return {k: frame[k] for k in ("scene", "slide_id", "cue", "cue_count", "ended", "feedback",
                                   "session_values", "session_names", "interaction_error", "automatic_trace", "sequence") if k in frame} | {"trace": trace}
