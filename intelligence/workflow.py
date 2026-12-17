"""Document → reviewed slides: Reader, deterministic outline, fidelity checks, Privacy and Language, then one proposal.

The steps and their order are fixed here; a document cannot add or skip one. Reader is required. Privacy and Language
are checks: when one cannot run, the task finishes as ``partial`` and says which, and the proposal is still offered for
review. Nothing is written to the deck until a person previews and applies the proposal.

When SLAI's Planning Agent package is importable, the steps are also recorded in its ``RevisionWorkflowStore`` (in
memory, for this task), which enforces the dependency order. Without it the same order runs without that record.
"""
from __future__ import annotations

import re

from dataclasses import dataclass
from uuid import uuid4

from applications.tools.errors import BadRequest, DependencyMissing

from .proposals import Change, Draft, Finding
from .smart import narrative


@dataclass(frozen=True)
class _Capability:
    id: str = "workflow.document"
    version: int = 1
    operations: frozenset = frozenset({"add_slide", "insert_object", "set_text", "update_slide"})
    agent: bool = True


CAPABILITY = _Capability()
STEPS = ("read", "outline", "privacy", "language", "compose")
# The two checks are optional, so nothing depends on them: a check that fails must not block the proposal.
_ADDRESS = re.compile(r"\b[\w.+-]+@[\w-]+(?:\.[\w-]+)+\b|\b(?:https?://|www\.)\S+", re.IGNORECASE)


def prose(blocks):
    """The same blocks without e-mail and web addresses, which a proofreader misreads as words."""
    cleaned = [{**b, "text": _ADDRESS.sub(" ", b["text"])} for b in blocks]
    return [b for b in cleaned if b["text"].strip()]


NEEDS = {"read": (), "outline": ("read",), "privacy": ("outline",), "language": ("outline",), "compose": ("outline",)}


class _Record:
    """Optional Planning Agent record of the run. ``enter`` claims a step; ``leave`` completes or fails it."""

    def __init__(self):
        self.store = self.plan = self.attempt = None
        try:
            from src.agents.planning.revision_workflow import RevisionTask, RevisionWorkflowStore
            store = RevisionWorkflowStore(":memory:")
            tasks = [RevisionTask(task_id=name, depends_on=NEEDS[name], capability=f"spt.{name}") for name in STEPS]
            plan = store.create_plan("spt-document-workflow", tasks, {}, plan_id=uuid4().hex)
            self.store, self.plan = store, plan["plan_id"] if isinstance(plan, dict) else plan.plan_id
        except Exception:                    # noqa: BLE001 - the record is optional; the order below is not
            self.store = None

    def enter(self, step):
        if self.store:
            self.attempt = self.store.claim_task(self.plan, step)

    def leave(self, step, error=None):
        if self.store:
            self.store.complete_task(self.plan, step, self.attempt["run_id"], output_refs=(), error=error)

    @property
    def kind(self):
        return "slai.planning.RevisionWorkflowStore" if self.store else "spt.sequential"


def _changes(slides, name, digest, canvas):
    width, height = canvas["width"], canvas["height"]
    scale = height / 540
    source = {"kind": "document", "name": name, "sha256": digest}
    out = []
    for number, planned in enumerate(slides, 1):
        sid = str(uuid4())
        ops = [{"op": "add_slide", "slide_id": sid, "title": planned["title"][:240]}]

        def text(label, value, top, tall, size):
            eid = str(uuid4())
            ops.append({"op": "insert_object", "slide_id": sid, "element_id": eid, "kind": "text", "name": label,
                        "bounds": {"x": round(width * .06, 3), "y": round(height * top, 3), "width": round(width * .88, 3), "height": round(height * tall, 3)},
                        "text": value.split("\n")[0], "style": {"font_size": round(size * scale, 2), "text_fit": "auto"}})
            if "\n" in value:
                ops.append({"op": "set_text", "element_id": eid, "text": value})

        text("Heading", planned["title"], .07, .17, 36)
        if planned["lines"]:
            text("Body", "\n".join(planned["lines"]), .28, .66, 22)
        where = planned["source"]["extracted_line"]
        ops.append({"op": "update_slide", "slide_id": sid, "updates": {"notes": planned["notes"],
                    "source_refs": [{**source, **({"extracted_line": where} if where else {})}]}})
        detail = f"{planned['role'].capitalize()}. " + (planned["key_message"][:220] if planned["key_message"] else "")
        if where:
            detail += f" From line {where} of the extracted text."
        if planned.get("seconds"):
            detail += f" About {planned['seconds']} s."
        out.append(Change(f"{number}. {planned['title'][:120]}", ops, detail))
    return out


def run(task, assistant, policy, *, name, raw, brief, canvas, revalidate, root):
    """Returns ``(draft, provider)``. Runs on a task worker, without the deck lock."""
    record = _Record()
    brief = narrative.brief_of(brief)
    draft = Draft(limitations=[
        "Slides are laid out from the document's own headings and sentences. Nothing is summarised, rewritten or translated.",
        "Source locations are line numbers in the text the Reader Agent extracted. They are not page numbers.",
    ])
    ran = []

    def step(number, key, label, work, required=False):
        task.checkpoint(number, len(STEPS), label)
        policy.require_agents()                 # re-checked at every boundary, not once per task
        record.enter(key)
        try:
            value = work()
        except (DependencyMissing, BadRequest) as exc:
            record.leave(key, error=type(exc).__name__)
            if required:
                raise
            reason = (getattr(exc, "details", None) or {}).get("reason") or getattr(exc, "message", None) or str(exc)
            task.partial.append({"step": key, "reason": str(reason)[:300]})
            draft.findings.append(Finding("review", f"workflow.{key}-not-run", f"{label} did not run: {str(reason)[:300]}", "not computed"))
            return None
        record.leave(key)
        return value

    read = step(0, "read", "Reading the document", lambda: assistant.read_document(name, raw, revalidate=revalidate, keep_text=True), required=True)
    ran.append("Reader Agent")
    text, suffix = read["text"], read["suffix"]

    def outline():
        slides, truncated = narrative.outline(text, suffix, read["name"].rsplit(".", 1)[0], brief)
        if not slides:
            raise BadRequest("No usable headings or paragraphs were found in that document.")
        return slides, truncated
    slides, truncated = step(1, "outline", "Outlining", outline, required=True)

    blocks = [{"text": value, "where": "text", "slide_id": str(n), "slide_number": n, "element_id": None, "line": 0, "entry": 0}
              for n, s in enumerate(slides, 1) for value in [s["title"], *s["lines"], *s["notes"]] if value.strip()]
    found = step(2, "privacy", "Checking for personal data", lambda: assistant.privacy(blocks, revalidate=revalidate))
    if found is not None:
        ran.append("Privacy Agent")
        for item in found["findings"][:100]:
            draft.findings.append(Finding("warning", "workflow.privacy", f"Planned slide {item['slide_number']}: possible {item['kind'].lower()}. Check before you share the deck.", "provider"))

    language = (brief["language"] or "en").lower()[:2]
    def proof():
        if language not in ("en", "nl"):
            raise DependencyMissing("Proofreading is available for English and Dutch")
        return assistant.proofread(prose(blocks), None, root=root, language=language, revalidate=revalidate)
    checked = step(3, "language", "Proofreading", proof)
    if checked is not None:
        ran += checked["providers"]
        for issue in checked["issues"][:100]:
            hint = f" Suggested: {issue['suggestions'][0]}." if issue["suggestions"] else ""
            draft.findings.append(Finding("suggestion", "workflow.language", f"Planned slide {issue['slide_number']}: “{issue['word']}”. {issue['message']}{hint}", "provider"))

    def compose():
        check = narrative.fidelity(text, slides)
        draft.evidence.append({"kind": "numeric-fidelity", **check})
        if check["missing_count"]:
            draft.findings.append(Finding("warning", "workflow.numbers-missing", "These figures from the document are not on the planned slides or in their notes: " + ", ".join(check["numbers_missing"][:12]) + ".", "measured"))
        for loss in narrative.loss_report(text, suffix, partial=read["partial"], truncated=truncated):
            draft.findings.append(Finding("review", f"workflow.loss-{loss['kind']}", loss["message"][0].upper() + loss["message"][1:] + ".", "rule"))
        draft.changes = _changes(slides, read["name"], read["sha256"], canvas)
    step(4, "compose", "Preparing slides for review", compose, required=True)
    if brief["audience"] or brief["purpose"]:
        draft.assumptions.append("Purpose and audience are recorded with the proposal. They do not change how the text is laid out.")
    draft.evidence.append({"kind": "brief", **brief})
    draft.evidence.append({"kind": "source", "name": read["name"], "sha256": read["sha256"]})
    task.checkpoint(len(STEPS), len(STEPS), "Ready for review")
    return draft, {"kind": "slai", "agents": ran, "workflow": record.kind}
