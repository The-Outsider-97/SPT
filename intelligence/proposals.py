"""The proposal contract shared by agent workflows and the deterministic smart tools.

A capability returns a :class:`Draft`: advice-only findings plus zero or more *changes*. A change is a small set of
native operations a person can accept or leave. Changes in the same ``group`` are alternatives (at most one can be
accepted) and ``depends_on`` names changes that must be accepted with it.

Lifecycle::

    publish()  validate the draft against scope, locks and the native validator; store it on the deck session
    preview()  dry-run an exact selection on a snapshot; return a diff and the approval digest for that selection
    apply()    accept that approval digest; revalidate everything; one native, undoable transaction

The approval digest covers the stored proposal, the selected changes, their operations, the deck generation and
revision and the policy in force. Changing any of them invalidates it. A proposal is consumed by its first commit.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from secrets import compare_digest, token_hex

from applications.tools.errors import BadRequest, Conflict

from .context import digest

MAX_CHANGES = 400
MAX_OPERATIONS = 5000
MAX_FINDINGS = 500
SEVERITIES = ("violation", "warning", "suggestion", "review", "info")

# The native operations a proposal may contain at all. Each capability declares a subset of these.
ELEMENT_OPS = frozenset({"update_element", "set_text", "set_rich_text", "add_effect"})
SLIDE_OPS = frozenset({"update_slide", "add_slide", "remove_slide", "reorder_slides", "fill_placeholders", "insert_object",
                       "add_animation", "set_animation_sequence", "set_layout"})
DECK_OPS = frozenset({"set_theme", "put_dataset", "bind_dataset"})
KNOWN_OPS = ELEMENT_OPS | SLIDE_OPS | DECK_OPS


@dataclass(frozen=True)
class Finding:
    severity: str
    code: str
    message: str
    basis: str                       # how it was determined: "measured", "rule", "heuristic", ...
    slide_id: str | None = None
    element_id: str | None = None
    data: dict = field(default_factory=dict)

    def to_dict(self):
        return {"severity": self.severity, "code": self.code, "message": self.message, "basis": self.basis,
                "slide_id": self.slide_id, "element_id": self.element_id, **({"data": self.data} if self.data else {})}


@dataclass(frozen=True)
class Change:
    title: str
    operations: list
    detail: str = ""
    group: str | None = None
    depends_on: tuple = ()
    slide_id: str | None = None
    id: str = field(default_factory=lambda: token_hex(8))


@dataclass
class Draft:
    findings: list = field(default_factory=list)
    changes: list = field(default_factory=list)
    assumptions: list = field(default_factory=list)
    evidence: list = field(default_factory=list)
    limitations: list = field(default_factory=list)


def _check_operation(doc_slides, owners, locked, scope, operation, allowed, created):
    op = operation.get("op") if isinstance(operation, dict) else None
    if op not in allowed or op not in KNOWN_OPS:
        raise BadRequest(f"A proposal from this tool may not contain the operation {op!r}.")
    if operation.get("unlock"):
        raise BadRequest("A proposal may not unlock an object.")
    element = operation.get("element_id")
    slide = operation.get("slide_id")
    if op == "insert_object" or op == "add_slide":
        created.update(v for v in (operation.get("element_id") if op == "insert_object" else None,
                                   operation.get("slide_id") if op == "add_slide" else None) if v)
    if element is not None and element not in created:
        if element not in owners:
            raise BadRequest("A proposed change names an object that is not in the presentation.")
        if element in locked:
            raise BadRequest("A proposed change touches a locked object.")
        if scope.element_ids and element not in scope.element_ids:
            raise BadRequest("A proposed change reaches outside the selected objects.")
        if scope.kind != "deck" and owners[element] not in scope.slide_ids:
            raise BadRequest("A proposed change reaches outside the chosen slides.")
    if slide is not None and slide not in created:
        if slide not in doc_slides:
            raise BadRequest("A proposed change names a slide that is not in the presentation.")
        if scope.kind != "deck" and slide not in scope.slide_ids:
            raise BadRequest("A proposed change reaches outside the chosen slides.")
    if op in DECK_OPS | {"reorder_slides", "remove_slide"} and scope.kind != "deck" and op != "bind_dataset":
        raise BadRequest("That change affects the whole deck. Run it with the whole deck as its scope.")
    if op == "set_animation_sequence":
        before = {t["id"]: t for t in doc_slides[slide]["timeline"]["tracks"]}
        after = {t.get("id"): t for t in operation["tracks"]}
        for key, track in before.items():
            if track["target_id"] in locked and after.get(key) != track:
                raise BadRequest("A proposed change retimes the animation of a locked object.")


def publish(deck, version, capability, scope, draft, *, policy, provider=None, task_id=None):
    """Validate ``draft`` and store it on the deck session. Call under the deck lock. Returns what a client may see."""
    deck.check(version)
    doc = deck.document
    if len(draft.changes) > MAX_CHANGES or sum(len(c.operations) for c in draft.changes) > MAX_OPERATIONS:
        raise BadRequest("That proposal is too large to review safely. Choose a smaller scope.")
    ids = [c.id for c in draft.changes]
    if len(set(ids)) != len(ids):
        raise BadRequest("The proposal contains duplicate change ids.")
    slides = {row["id"]: doc.slide_details(row["id"]) for row in doc.query_slides(limit=None)}
    owners = {e["id"]: sid for sid, s in slides.items() for e in s["elements"]}
    locked = {e["id"] for s in slides.values() for e in s["elements"] if e["locked"]}
    for change in draft.changes:
        if not change.operations:
            raise BadRequest("A proposed change has no operations.")
        if any(d not in ids or d == change.id for d in change.depends_on):
            raise BadRequest("A proposed change depends on a change that is not in the proposal.")
        created = set()
        for dependency in draft.changes:
            if dependency.id in change.depends_on:
                for operation in dependency.operations:
                    if operation.get("op") == "add_slide":
                        created.add(operation.get("slide_id"))
                    if operation.get("op") == "insert_object":
                        created.add(operation.get("element_id"))
        for operation in change.operations:
            _check_operation(slides, owners, locked, scope, operation, capability.operations, created)
    proposal_id = token_hex(16)
    public = {
        "id": proposal_id, "task_id": task_id,
        "capability": {"id": capability.id, "version": capability.version},
        "provider": provider or {"kind": "deterministic"},
        "scope": scope.describe(),
        "findings": [f.to_dict() for f in draft.findings[:MAX_FINDINGS]],
        "findings_truncated": len(draft.findings) > MAX_FINDINGS,
        "changes": [{"id": c.id, "title": c.title, "detail": c.detail, "group": c.group, "depends_on": list(c.depends_on),
                     "slide_id": c.slide_id, "operations": len(c.operations)} for c in draft.changes],
        "assumptions": list(draft.assumptions), "evidence": list(draft.evidence), "limitations": list(draft.limitations),
    }
    deck.remember(version, "proposal", {
        "id": proposal_id, "public": public, "policy": policy.digest(), "agent": bool(capability.agent),
        "operations": {c.id: c.operations for c in draft.changes},
    })
    return {**public, "revision": doc.revision, "generation": deck.generation}


def _selection(stored, picked):
    changes = {c["id"]: c for c in stored["public"]["changes"]}
    if (not isinstance(picked, list) or not picked or not all(isinstance(p, str) for p in picked)
            or len(set(picked)) != len(picked) or any(p not in changes for p in picked)):
        raise BadRequest("Choose at least one of the proposed changes.")
    chosen = set(picked)
    groups = {}
    for key in chosen:
        missing = [d for d in changes[key]["depends_on"] if d not in chosen]
        if missing:
            raise BadRequest(f"“{changes[key]['title']}” needs “{changes[missing[0]]['title']}” to be accepted with it.")
        group = changes[key]["group"]
        if group is not None:
            if group in groups:
                raise BadRequest(f"“{changes[key]['title']}” and “{changes[groups[group]]['title']}” are alternatives. Choose one.")
            groups[group] = key
    ordered = [key for key in changes if key in chosen]                   # proposal order, not request order
    return ordered, [op for key in ordered for op in stored["operations"][key]]


def _approval(stored, deck, ordered, operations, policy):
    return digest({"proposal": stored["digest"], "changes": ordered, "operations": operations,
                   "document": deck.document.document_id, "generation": deck.generation,
                   "revision": deck.document.revision, "policy": policy.digest()})


def diff(before, after):
    """What differs between two native documents, by slide and object. Values, not prose."""
    old = {r["id"]: before.slide_details(r["id"]) for r in before.query_slides(limit=None)}
    new = {r["id"]: after.slide_details(r["id"]) for r in after.query_slides(limit=None)}
    out = {"slides_added": [k for k in new if k not in old], "slides_removed": [k for k in old if k not in new],
           "reordered": [k for k in old if k in new] != [k for k in new if k in old],
           "theme": before.theme != after.theme, "objects": [], "slides": [], "timeline": []}
    for key in [k for k in new if k in old]:
        a, b = old[key], new[key]
        fields = [f for f in ("title", "notes", "layout_id", "background") if a[f] != b[f]]
        if fields:
            out["slides"].append({"slide_id": key, "fields": fields})
        ea, eb = {e["id"]: e for e in a["elements"]}, {e["id"]: e for e in b["elements"]}
        for eid in eb.keys() | ea.keys():
            x, y = ea.get(eid), eb.get(eid)
            if x == y:
                continue
            if x is None or y is None:
                out["objects"].append({"slide_id": key, "element_id": eid, "change": "added" if x is None else "removed"})
                continue
            changed = [f for f in ("bounds", "style", "payload", "transform", "z_index") if x.get(f) != y.get(f)]
            row = {"slide_id": key, "element_id": eid, "name": y.get("name") or y["kind"], "change": "changed", "fields": changed}
            if "bounds" in changed:
                row["bounds"] = [x["bounds"], y["bounds"]]
            out["objects"].append(row)
        ta = {t["id"]: t for t in a["timeline"]["tracks"]}
        tb = {t["id"]: t for t in b["timeline"]["tracks"]}
        for tid in ta.keys() | tb.keys():
            x, y = ta.get(tid), tb.get(tid)
            if x != y:
                one = y or x
                out["timeline"].append({"slide_id": key, "track_id": tid, "target_id": one["target_id"], "property": one["property"],
                                        "change": "added" if x is None else "removed" if y is None else "changed",
                                        "before": x and {k: x.get(k) for k in ("trigger", "delay", "duration", "order")},
                                        "after": y and {k: y.get(k) for k in ("trigger", "delay", "duration", "order")}})
    return out


def preview(deck, data, policy, *, scenes=4):
    """Dry-run a selection. The live document is never touched. Call under the deck lock."""
    stored = deck.proposal(data, "proposal", "proposal_id")
    if stored["agent"]:
        policy.require_agents()
    if stored["policy"] != policy.digest():
        raise Conflict("The agent policy changed since this proposal was made. Run it again.")
    ordered, operations = _selection(stored, data.get("changes"))
    doc = deck.document
    with doc.snapshot() as candidate:
        candidate.apply(operations, expected_revision=doc.revision)
        what = diff(doc, candidate)
        touched = list(dict.fromkeys(
            [r["slide_id"] for r in what["objects"]] + [r["slide_id"] for r in what["slides"]]
            + [r["slide_id"] for r in what["timeline"]] + what["slides_added"]))
        if what["theme"] and not touched:
            touched = [r["id"] for r in doc.query_slides(limit=scenes)]
        known = {r["id"] for r in doc.query_slides(limit=None)}
        pictures = [{"slide_id": s,
                     "before": doc.compile_slide(s, authored=True) if s in known else None,
                     "after": candidate.compile_slide(s, authored=True)} for s in touched[:scenes]]
    return {"changes": ordered, "diff": what, "scenes": pictures, "scenes_omitted": max(0, len(touched) - scenes),
            "approval": _approval(stored, deck, ordered, operations, policy)}


def apply(deck, data, policy):
    """Commit an approved selection as one native transaction. Call under the deck lock."""
    stored = deck.proposal(data, "proposal", "proposal_id")
    if stored["agent"]:
        policy.require_agents()
    if stored["policy"] != policy.digest():
        raise Conflict("The agent policy changed since this proposal was made. Run it again.")
    ordered, operations = _selection(stored, data.get("changes"))
    given = data.get("approval")
    if not isinstance(given, str) or not compare_digest(given.encode(), _approval(stored, deck, ordered, operations, policy).encode()):
        raise Conflict("That approval does not match these changes. Preview them again.")
    capability = stored["public"]["capability"]["id"]
    actor = "slai." + capability if stored["agent"] else capability
    event, local = deck.apply_assistant(stored, operations, capability, actor,
                                        provenance={"changes": len(ordered), "operations": len(operations),
                                                    "provider": stored["public"]["provider"].get("kind", "deterministic")}
                                        if stored["agent"] else None)
    return {"event_id": event, "local": local, "changes": ordered, "agent": stored["agent"]}
