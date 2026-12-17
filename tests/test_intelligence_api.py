"""SPT 01/02 over the real local server, with stand-in agents. Live agents are checked separately (docs/VERIFICATION.md)."""
import threading
import time
from contextlib import contextmanager
from types import SimpleNamespace
from uuid import uuid4

import pytest
import requests

from applications.spt.assistant import Assistant, make_hub
from applications.spt.server import make_server
from src.utils.spt import SPTDocument


class Ledger:
    def __init__(self):
        self.rows = []

    def records(self):
        return list(self.rows)


class Provenance:
    fail = 0

    def __init__(self, *_):
        self.ledger = Ledger()

    def audit_ledger(self, path):
        return self.ledger

    def record_audit_event(self, ledger, *, event_id, kind, actor, subject, revision, payload):
        if Provenance.fail:
            Provenance.fail -= 1
            raise OSError("disk unavailable")
        found = next((r for r in ledger.rows if r["event_id"] == event_id), None)
        record = found or {"ts": 1.0, "event_id": event_id, "kind": kind, "actor": actor, "subject": subject, "revision": revision, "payload": payload}
        if found is None:
            ledger.rows.append(record)
        return {"record": record, "mirrored": True}

    def verify_audit(self, ledger):
        return {"ok": True}


class Reader:
    def __init__(self, *_):
        pass

    def perform_task(self, task):
        with open(task["files"][0], "rb") as handle:
            return {"status": "ok", "payload": {"documents": [{"content": handle.read().decode()}]}}


class Privacy:
    seen = []

    def __init__(self, *_):
        self.data_id = self

    def identify_entities(self, payload):
        Privacy.seen += list(payload.values())
        found = [{"path": f"root.{k}", "entity_type": "email", "severity": "high"} for k, v in payload.items() if "@" in v]
        return {"detected_entities": found, "sensitive_attributes": [], "scanned_nodes": len(payload)}


def assistant(tmp_path):
    classes = {"ReaderAgent": Reader, "PrivacyAgent": Privacy, "ProvenanceAgent": Provenance}

    def importer(name):
        if name.endswith("shared_memory"):
            return SimpleNamespace(SharedMemory=object)
        if name.endswith(("spell_checker", "nlp_engine", "grammar_processor")):
            raise ImportError("not in this test")
        return SimpleNamespace(**classes)

    return Assistant(tmp_path, make_hub(importer=importer), proofreader_module="applications.slai_writer.proofing")


class Client:
    def __init__(self, http, server):
        self.http, self.server, self.api = http, server, server.base_url + "/api/"
        self.state = self.get("document")

    @property
    def guard(self):
        return {k: self.state[k] for k in ("generation", "revision")}

    @property
    def doc(self):
        return self.server.app.document

    def get(self, path):
        answer = self.http.get(self.api + path)
        answer.raise_for_status()
        return answer.json()["data"]

    def raw(self, path, body):
        return self.http.post(self.api + path, json=body)

    def post(self, path, body):
        answer = self.raw(path, body)
        assert answer.status_code == 200, answer.text
        return answer.json()["data"]

    def finish(self, task):
        for _ in range(400):
            if task["state"] in {"completed", "partial", "cancelled", "expired", "failed"}:
                return task
            time.sleep(0.01)
            task = self.post("smart/task", {**self.guard, "task_id": task["id"]})
        raise AssertionError(task)

    def run(self, capability, scope=None, **params):
        return self.finish(self.post("smart/run", {**self.guard, "capability": capability, "scope": scope or {"kind": "deck"}, "params": params}))

    def accept(self, proposal, ids):
        body = {**self.guard, "proposal_id": proposal["id"], "changes": ids}
        approval = self.post("smart/preview", body)["approval"]
        self.state = self.post("smart/apply", {**body, "approval": approval, "slide": self.state["slide"]["id"]})
        return self.state


@contextmanager
def studio(tmp_path, doc=None):
    Provenance.fail, Privacy.seen = 0, []
    server = make_server(doc or SPTDocument.new(), token="t", assistant=assistant(tmp_path))
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        with requests.Session() as http:
            http.trust_env = False
            http.get(server.base_url + "/?token=t").raise_for_status()
            http.headers.update({"X-SLAI-Spt": "1"})
            yield Client(http, server)
    finally:
        server.shutdown()
        server.server_close()
        thread.join()


def three_boxes():
    doc = SPTDocument.new()
    slide = doc.query_slides()[0]["id"]
    for n, text in enumerate(("One", "Two", "Three")):
        doc.add_text(slide, text, {"x": 100, "y": 100 + 120 * n, "width": 300, "height": 80})
    return doc


def test_run_preview_apply_and_undo(tmp_path):
    with studio(tmp_path, three_boxes()) as c:
        task = c.run("animation.review")
        assert task["state"] == "completed", task
        proposal = task["result"]
        before = c.state["revision"]
        state = c.accept(proposal, [proposal["changes"][0]["id"]])
        slide = c.doc.query_slides()[0]["id"]
        assert state["revision"] == before + 1 and len(c.doc.slide_details(slide)["timeline"]["tracks"]) == 3
        assert "audit" not in state                       # a deterministic tool owes no agent record
        c.post("edit", {**c.guard, "action": "undo"})
        assert not c.doc.slide_details(slide)["timeline"]["tracks"]


def test_an_edit_between_preview_and_apply_wins(tmp_path):
    with studio(tmp_path, three_boxes()) as c:
        proposal = c.run("animation.review")["result"]
        body = {**c.guard, "proposal_id": proposal["id"], "changes": [proposal["changes"][0]["id"]]}
        approval = c.post("smart/preview", body)["approval"]
        c.state = c.post("edit", {**c.guard, "action": "apply", "operations": [{"op": "rename_presentation", "title": "Mine"}]})
        assert c.raw("smart/apply", {**body, "approval": approval}).status_code == 409
        assert c.raw("smart/apply", {**body, **c.guard, "approval": approval}).status_code == 409
        assert c.doc.title == "Mine"


def test_bad_scope_and_unknown_tool_are_refused(tmp_path):
    with studio(tmp_path) as c:
        assert c.raw("smart/run", {**c.guard, "capability": "nope", "scope": {"kind": "deck"}}).status_code == 400
        assert c.raw("smart/run", {**c.guard, "capability": "design.variants", "scope": {"kind": "slide", "slide_ids": [c.state["slide"]["id"]]}}).status_code == 400


def test_a_task_belongs_to_its_presentation(tmp_path):
    with studio(tmp_path, three_boxes()) as c:
        task = c.run("layout.arrange")
        other = c.server.app.create(SPTDocument.new())
        answer = c.http.post(f"{c.server.base_url}/api/docs/{other.generation}/smart/task", json={"task_id": task["id"]})
        assert answer.status_code == 400


DOCUMENT = b"# Launch plan\nWe ship on 14 March with 3 teams.\n\n## Contact\nWrite to mira@example.com for access.\n\n## Next steps\nBook the room.\n"


def workflow(c, raw=DOCUMENT):
    answer = c.http.post(c.api + "smart/document", data=raw, params={"name": "plan.md", **c.guard, "brief": '{"duration_minutes": 5}'})
    assert answer.status_code == 200, answer.text
    return c.finish(answer.json()["data"])


def test_document_workflow_is_partial_when_a_check_cannot_run_and_applies_a_subset(tmp_path):
    with studio(tmp_path) as c:
        before = c.state["revision"]
        task = workflow(c)
        assert task["state"] == "partial", task
        proposal = task["result"]
        codes = {f["code"] for f in proposal["findings"]}
        assert "workflow.language-not-run" in codes and "workflow.privacy" in codes
        assert c.doc.revision == before                   # nothing is written before approval
        picked = [proposal["changes"][0]["id"], proposal["changes"][2]["id"]]
        state = c.accept(proposal, picked)
        titles = [s["title"] for s in state["slides"]]
        assert titles[-2:] == ["Launch plan", "Next steps"] and "Contact" not in titles
        assert state["audit"]["recorded"] is True and state["audit"]["local"] == "applied"
        history = c.get("assistant/history")
        assert [r["kind"] for r in history["records"]] == ["workflow.document"]


def test_an_owed_provenance_record_survives_a_failure_and_is_delivered_once(tmp_path):
    with studio(tmp_path) as c:
        proposal = workflow(c)["result"]
        Provenance.fail = 1
        state = c.accept(proposal, [proposal["changes"][0]["id"]])
        assert state["audit"]["recorded"] is False
        store = c.server.app.store
        owed = store.outbox_pending()
        assert [row["event"] for row in owed] == [state["audit"]["event_id"]]
        assert c.server.app.deliver_provenance(owed[0]["event"])["recorded"] is True
        assert store.outbox_pending() == []
        c.server.app.deliver_provenance()
        assert len(c.get("assistant/history")["records"]) == 1


def test_a_rejected_change_owes_no_record(tmp_path):
    from applications.spt.workspace import Workspace
    store = Workspace(tmp_path / "w")
    store.assistant_intent("e1", "doc", "gen", 1, "k", "p", "o", "a", {"x": 1})
    assert store.outbox_pending() == []                   # held until the commit is known
    store.assistant_outcome("e1", "rejected")
    with store.db() as db:
        assert db.execute("SELECT count(*) FROM assistant_outbox").fetchone()[0] == 0


def test_the_owed_record_is_on_disk_for_the_next_run(tmp_path):
    from applications.spt.workspace import Workspace
    first = Workspace(tmp_path / "w")
    first.assistant_intent("e2", "doc", "gen", 1, "k", "p", "o", "a", {"x": 1})
    first.assistant_outcome("e2", "applied", 2)
    again = Workspace(tmp_path / "w")
    assert [(r["event"], r["after_revision"], r["payload"]) for r in again.outbox_pending()] == [("e2", 2, {"x": 1})]


@pytest.mark.parametrize("path", ["assistant/proofread", "assistant/privacy"])
def test_governed_mode_blocks_agents_without_a_runtime(tmp_path, monkeypatch, path):
    monkeypatch.setenv("SPT_AGENT_POLICY", "governed")
    with studio(tmp_path, three_boxes()) as c:
        answer = c.raw(path, c.guard)
        assert answer.status_code >= 400 and "Governed agent work is not available" in answer.text
        assert Privacy.seen == []
        assert c.run("animation.review")["state"] == "completed"      # deterministic tools are unaffected


def test_governed_mode_blocks_the_reader_before_it_loads(tmp_path, monkeypatch):
    monkeypatch.setenv("SPT_AGENT_POLICY", "governed")
    with studio(tmp_path) as c:
        for path in ("assistant/outline", "smart/document"):
            answer = c.http.post(c.api + path, data=DOCUMENT, params={"name": "plan.md", **c.guard})
            assert answer.status_code >= 400 and "Governed agent work" in answer.text
        assert "reader" not in c.server.app.assistant.hub._agents


def test_privacy_covers_link_addresses_and_dataset_cells(tmp_path):
    doc = SPTDocument.new()
    doc.apply([{"op": "put_dataset", "dataset": {"id": str(uuid4()), "name": "Attendees",
               "columns": [{"key": "mail", "name": "Mail", "type": "text"}], "rows": [["hidden.person@example.com"]]}}])
    with studio(tmp_path, doc) as c:
        result = c.post("assistant/privacy", c.guard)
        assert "hidden.person@example.com" in Privacy.seen
        assert any(f["field"] == "dataset" for f in result["findings"])
        assert "hidden.person" not in str(result)


def test_inventory_separates_presence_from_a_working_probe(tmp_path):
    with studio(tmp_path) as c:
        inventory = c.get("smart")
        assert len(inventory["tools"]) == 8
        by_id = {a["id"]: a for a in inventory["agents"]}
        assert by_id["translation"]["state"] == "unavailable"
        assert "evidence" not in by_id["reader"]
        assert c.post("smart/probe", {"capability": "reader"})["state"] == "working"
        assert c.post("smart/probe", {"capability": "spelling"})["state"] == "failed"
        assert {a["id"]: a for a in c.get("smart")["agents"]}["reader"]["state"] == "working"


def test_datasets_can_be_listed_and_edited_through_the_ordinary_edit_route(tmp_path):
    with studio(tmp_path) as c:
        key = str(uuid4())
        c.state = c.post("edit", {**c.guard, "action": "apply", "operations": [{"op": "put_dataset", "dataset": {
            "id": key, "name": "Sales", "columns": [{"key": "n", "name": "N", "type": "number"}], "rows": [[1], [2]]}}]})
        assert c.get("smart/datasets")["datasets"][0]["rows"] == 2
        assert c.post("smart/dataset", {**c.guard, "dataset_id": key})["dataset"]["rows"] == [[1], [2]]
