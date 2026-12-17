"""Smart authoring endpoints: run a tool as a cancellable task, preview a selection, apply an approved selection."""

import json

from applications.tools.errors import BadRequest
from applications.tools.slai import find_slai_root

from ..app.settings import UPLOAD_LIMIT
from ..intelligence import capabilities, context, proposals, workflow
from .routing import check_session, route


def _version(app):
    return {"generation": app.generation, "revision": app.document.revision}


@route("GET", "smart", locked=False)
def smart_inventory(app, req):
    return app.desk.inventory.inventory()


@route("POST", "smart/probe", locked=False)
def smart_probe(app, req):
    return app.desk.inventory.probe(req.json().get("capability"))


@route("POST", "smart/run")
def smart_run(app, req):
    data = req.json()
    app.check(data)
    scope = context.Scope.parse(data.get("scope"))
    capability = capabilities.get(data.get("capability"), scope)
    params = data.get("params") or {}
    if not isinstance(params, dict) or len(json.dumps(params)) > 64_000:
        raise BadRequest("The options for that tool are not valid.")
    version = _version(app)
    snapshot = app.document.snapshot()
    try:
        ctx = context.project(snapshot, scope, notes=True)
    except Exception:
        snapshot.close()
        raise
    policy = app.desk.policy

    def work(task):
        with snapshot:
            task.checkpoint(0, 1, capability.title)
            draft = capability.analyze(snapshot, ctx, params)
            task.checkpoint(1, 1, "Ready for review")
        with app.lock:
            app.check_session(version["generation"])
            return proposals.publish(app, version, capability, scope, draft, policy=policy, task_id=task.id)

    return app.desk.tasks.submit(capability.id, app.generation, work, deadline=30).describe()


@route("POST", "smart/document", locked=False)
def smart_document(app, req):
    """Read a file with the Reader Agent and propose slides from it. The body is the file; the brief is in the query."""
    name = req.str_query("name", max_len=260)
    try:
        brief = json.loads(req.query.get("brief") or "{}")
    except (TypeError, ValueError):
        raise BadRequest("The brief is not valid.") from None
    raw = req.bytes(UPLOAD_LIMIT)
    policy = app.desk.policy
    policy.require_agents()
    with app.lock:
        check_session(app, req)
        app.check(req.query)
        version = _version(app)
        doc = app.document
        first = doc.query_slides(limit=1)[0]["id"]
        canvas = doc.compile_slide(first, authored=True)["canvas"]

    def revalidate():
        with app.lock:
            app.check_session(version["generation"])
            app.check(version)

    def work(task):
        draft, provider = workflow.run(task, app.assistant, policy, name=name, raw=raw, brief=brief,
                                       canvas=canvas, revalidate=revalidate, root=find_slai_root())
        with app.lock:
            app.check_session(version["generation"])
            return proposals.publish(app, version, workflow.CAPABILITY, context.Scope.parse({"kind": "deck"}), draft,
                                     policy=policy, provider=provider, task_id=task.id)

    return app.desk.tasks.submit("workflow.document", version["generation"], work, authorize=policy.require_agents).describe()


@route("POST", "smart/task")
def smart_task(app, req):
    data = req.json()
    return app.desk.tasks.get(data.get("task_id"), app.generation).describe()


@route("POST", "smart/cancel")
def smart_cancel(app, req):
    data = req.json()
    return app.desk.tasks.cancel(data.get("task_id"), app.generation).describe()


@route("POST", "smart/preview")
def smart_preview(app, req):
    return proposals.preview(app, req.json(), app.desk.policy)


@route("POST", "smart/apply", locked=False)
def smart_apply(app, req):
    data = req.json()
    with app.lock:
        check_session(app, req)
        outcome = proposals.apply(app, data, app.desk.policy)
        app.show = None
        state = app.state(data.get("slide"))
    state["smart"] = {"changes": len(outcome["changes"]), "event_id": outcome["event_id"], "local": outcome["local"]}
    if outcome["agent"]:
        state["audit"] = {**app.desk.deliver_provenance(outcome["event_id"]), "local": outcome["local"], "event_id": outcome["event_id"]}
    return state


@route("GET", "smart/datasets")
def smart_datasets(app, req):
    return {"datasets": app.document.datasets, "revision": app.document.revision}


@route("POST", "smart/dataset")
def smart_dataset(app, req):
    data = req.json()
    app.check(data)
    return {"dataset": app.document.dataset(data.get("dataset_id"))}
