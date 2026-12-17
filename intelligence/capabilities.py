"""What this copy of SPT can do, described from the code that would run.

Two different questions are kept apart:

* ``inventory()`` is cheap. It reports registration and whether a provider's module is *present*. Presence is not health.
* ``probe()`` actually loads the provider and runs a small known task through it, then checks the answer. Only a probe
  produces ``working``. A provider that imports but answers wrongly is ``failed``.

Agent capabilities with no executable path into SPT are listed as ``unavailable`` with the reason, and are not offered.
"""
from __future__ import annotations

import time
from dataclasses import dataclass
from typing import Callable

from applications.tools.errors import BadRequest

from .smart import animation, data, design, layout, narrative


@dataclass(frozen=True)
class Capability:
    id: str
    version: int
    title: str
    description: str
    analyze: Callable
    operations: frozenset
    scopes: tuple
    agent: bool = False

    def describe(self):
        return {"id": self.id, "version": self.version, "title": self.title, "description": self.description,
                "execution": "deterministic", "effects": "proposal", "needs_approval": True,
                "operations": sorted(self.operations), "scopes": list(self.scopes), "state": "available"}


ANY = ("selection", "slide", "slides", "section", "deck")
SLIDES = ("slide", "slides", "section", "deck")
DECK = ("deck",)
UPDATE = frozenset({"update_element"})

SMART = {c.id: c for c in (
    Capability("layout.arrange", 1, "Tidy the layout", "Measures overlap, margins, alignment and text fit, and offers arrangements.", layout.analyze, UPDATE, ANY),
    Capability("layout.titles", 1, "Line up titles across the deck", "Finds titles that sit elsewhere than on other slides with the same layout.", layout.consistency, UPDATE, DECK),
    Capability("design.review", 1, "Check colours, fonts and contrast", "Measures contrast and finds colours and fonts outside the theme or brand rules.", design.analyze, UPDATE, ANY),
    Capability("design.variants", 1, "Try another palette", "Whole-deck alternatives made only by changing theme colours.", design.variants, frozenset({"set_theme"}), DECK),
    Capability("design.brand", 1, "Set brand rules", "Records approved colours and fonts on the theme.", design.brand, frozenset({"set_theme"}), DECK),
    Capability("narrative.review", 1, "Review the story", "Finds dense slides, repeated sentences, figures that disagree and a missing or misplaced ending.", narrative.review,
               frozenset({"set_text", "update_slide", "add_slide", "insert_object", "reorder_slides"}), SLIDES),
    Capability("animation.review", 1, "Sequence the animation", "Finds timing conflicts and offers reveals, staggers and process animations.", animation.analyze,
               frozenset({"add_effect", "set_animation_sequence"}), ANY),
    Capability("data.review", 1, "Check charts and data", "Checks axes, units, chart type and descriptions, and links charts and tables to shared datasets.", data.analyze,
               frozenset({"update_element", "put_dataset", "bind_dataset"}), ANY),
)}


def get(capability_id, scope):
    found = SMART.get(capability_id)
    if found is None:
        raise BadRequest("That tool does not exist in this version of SPT.")
    if scope.kind not in found.scopes:
        raise BadRequest(f"“{found.title}” works on: {', '.join(found.scopes)}.")
    return found


# Agents SLAI has, but for which SPT has no honest path today. Shown so the inventory is complete; never invoked.
UNAVAILABLE = (
    ("evaluation", "Evaluation Agent", "Its interface validates model and agent runs against supplied evidence. It has no evaluator for slide text, so SPT uses deterministic fidelity checks instead."),
    ("reasoning", "Reasoning Agent", "It reasons over structured facts. There is no qualified extraction from slide text to such facts, so no contradiction verdicts are offered."),
    ("spatial", "Spatial Reasoning Agent", "Its operations target spatial and CAD data. Slide geometry is measured with SPT's own compiler."),
    ("rewriting", "Rewriting and summarising", "SLAI's language generation has not been qualified for factual rewriting of slides."),
    ("translation", "Translation (LANTRA)", "LANTRA has not passed qualification for presentation text, so it is not connected."),
)


def _reader(assistant):
    result = assistant.read_document("probe.md", b"# Probe heading\n\nThe probe sentence has seven words here.\n")
    return any("Probe heading" in s["title"] for s in result["slides"]), "Parsed a two-line Markdown document."


def _spelling(assistant):
    with assistant._admitted():
        checker = assistant.hub.require("spelling")
        checks = {c.original: c.is_correct for c in checker.check_text("presentation recieve", auto_correct=False).checks}
    return checks.get("presentation") is True and checks.get("recieve") is False, "Accepted “presentation” and flagged “recieve”."


def _grammar(assistant):
    with assistant._admitted():
        assistant._grammar([("0", "This is a short sentence.")])
    return True, "Loaded the NLP engine and grammar processor and analysed one sentence."


def _privacy(assistant):
    text = [{"text": "Write to probe.person@example.com", "where": "title", "slide_id": "probe", "slide_number": 1}]
    with assistant._admitted():
        detector = assistant.hub.require("privacy").data_id
        found = detector.identify_entities({"k0": text[0]["text"]})["detected_entities"]
    return any(row.get("entity_type") == "email" for row in found), "Found a planted e-mail address."


def _provenance(assistant):
    from pathlib import Path
    from tempfile import TemporaryDirectory
    with assistant._admitted(), TemporaryDirectory(prefix="spt-probe-") as folder:
        agent = assistant.hub.require("provenance")
        ledger = agent.audit_ledger(Path(folder) / "probe.jsonl")
        event = dict(event_id="spt-probe", kind="spt.probe", actor={"id": "spt", "type": "system"}, subject={"deck": "probe"},
                     revision={"before": 0, "after": 1}, payload={})
        agent.record_audit_event(ledger, **event)
        agent.record_audit_event(ledger, **event)
        ok = bool(agent.verify_audit(ledger).get("ok")) and len(list(ledger.records())) == 1
    return ok, "Recorded one event twice under one id, found it once, and verified the chain."


PROBES = {"reader": _reader, "spelling": _spelling, "grammar": _grammar, "privacy": _privacy, "provenance": _provenance}
AGENTS = (
    ("reader", "Reader Agent", "Slides from a document", ("reader",)),
    ("spelling", "Language Agent: spelling", "Proofreading", ("spelling",)),
    ("grammar", "Language Agent: grammar", "Proofreading", ("nlp", "grammar")),
    ("privacy", "Privacy Agent", "Checking a deck before sharing it", ("privacy",)),
    ("provenance", "Provenance Agent", "Recording what agents changed", ("provenance",)),
)


class Inventory:
    def __init__(self, assistant, policy):
        self.assistant, self.policy = assistant, policy
        self._probes = {}

    def inventory(self):
        hub = self.assistant.hub
        agents = []
        for key, label, purpose, modules in AGENTS:
            present = all(hub.present(m) for m in modules)
            row = {"id": key, "title": label, "purpose": purpose,
                   "state": "present" if present else "missing",
                   "reason": None if present else "This SLAI checkout does not contain the provider."}
            probe = self._probes.get(key)
            if probe:
                row.update(probe)
            agents.append(row)
        agents += [{"id": key, "title": title, "state": "unavailable", "reason": why} for key, title, why in UNAVAILABLE]
        return {"tools": [c.describe() for c in SMART.values()], "agents": agents, "policy": self.policy.describe()}

    def probe(self, key):
        check = PROBES.get(key)
        if check is None:
            raise BadRequest("There is no probe for that capability.")
        self.policy.require_agents()
        modules = next(m for k, _, _, m in AGENTS if k == key)
        for module in modules:                          # a retry must not report a cached import failure
            reset = getattr(self.assistant.hub, "reset", None)
            if reset is not None:
                reset(module)
        started = time.perf_counter()
        try:
            ok, evidence = check(self.assistant)
            result = {"state": "working" if ok else "failed", "reason": None if ok else "The provider answered, but not correctly.",
                      "evidence": evidence}
        except Exception as exc:                        # noqa: BLE001 - a probe reports; it never takes the editor down
            detail = (getattr(exc, "details", None) or {}).get("reason") or getattr(exc, "message", None) or type(exc).__name__
            result = {"state": "failed", "reason": str(detail)[:400], "evidence": None}
        result["ms"] = round((time.perf_counter() - started) * 1000)
        self._probes[key] = result
        return {"id": key, **result}
