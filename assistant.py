"""SLAI's agents inside SPT. An agent reads and proposes; the deck changes only when a person applies a proposal.

* **Reader Agent** reads a Word, PDF, Markdown, text or HTML file, and SPT lays its text out as slides.
* **Language Agent** tools (SLAI's spell checker, NLP engine and grammar processor) proofread titles, slide text and speaker notes,
  through the same checking layer SLAI Writer uses (``applications.slai_writer.proofing``).
* **Privacy Agent** looks for personal data and secrets before a deck is shared.
* **Provenance Agent** keeps a tamper-evident record of every change made from an agent's proposal.

Agents load on first use through :class:`~applications.tools.agents.AgentHub`, never at start-up, and run outside the editor's lock so
that editing carries on while one is loading. When one cannot be loaded the feature says so and why; nothing stands in for it.

The language model behind rewriting, summarising and translation is deliberately not offered here: see the README.
"""

from __future__ import annotations

import importlib
import re
from hashlib import sha256
from pathlib import Path, PurePosixPath
from secrets import token_hex
from tempfile import TemporaryDirectory
from threading import RLock

from applications.tools.agents import AgentHub, AgentSpec
from applications.tools.errors import BadRequest, Conflict, DependencyMissing

from .outline import slides_from_text

SPECS = (
    AgentSpec("reader", "Reader Agent", "reader_agent", "ReaderAgent", "slides from a document"),
    AgentSpec("spelling", "Language Agent spelling checker", "language.modules.spell_checker", "SpellChecker", "spelling"),
    AgentSpec("nlp", "Language Agent NLP engine", "language.nlp_engine", "NLPEngine", "grammar"),
    AgentSpec("grammar", "Language Agent grammar processor", "language.grammar_processor", "GrammarProcessor", "grammar"),
    AgentSpec("privacy", "Privacy Agent", "privacy_agent", "PrivacyAgent", "checking a deck before it is shared"),
    AgentSpec("provenance", "Provenance Agent", "provenance_agent", "ProvenanceAgent", "recording what agents changed"),
)
PROOFREADER = "applications.slai_writer.proofing"
DOCUMENT_TYPES = (".docx", ".pdf", ".md", ".txt", ".html")
LANGUAGES = ("en", "nl")
MAX_TEXT = 200_000  # characters proofread or scanned in one request
KINDS = {
    "email": "Email address",
    "phone": "Phone number",
    "ssn": "Social security number",
    "credit_card": "Card number",
    "ipv4": "Network address",
    "passport": "Passport number",
    "national_id": "Identity number",
    "date_of_birth": "Date that may be a birth date",
}
WHERE = {"title": "Title", "text": "Text", "notes": "Speaker notes", "alt": "Image description"}


def make_hub(**options):
    hub = AgentHub(SPECS, **options)
    hub.register_factory("spelling", lambda module: module.SpellChecker())
    hub.register_factory("nlp", lambda module: module.NLPEngine())
    hub.register_factory(
        "grammar",
        lambda module: module.GrammarProcessor(rule_engine=hub.require("nlp").rule_engine),
    )
    return hub


def _lines(value):
    """Speaker notes are a list; each entry is a string or a record with text."""
    for index, entry in enumerate(value):
        text = entry if isinstance(entry, str) else entry.get("text") if isinstance(entry, dict) else None
        if isinstance(text, str):
            yield index, text


def _splice(runs, start, end, replacement):
    """Replace characters ``start:end`` of a paragraph, each run keeping its own style."""
    out, position = [], 0
    for run in runs:
        text, size = run["text"], len(run["text"])
        if position <= start < position + size:
            text = text[: start - position] + replacement + text[max(end - position, 0) :]
        elif start < position < end:
            text = text[end - position :]
        position += size
        if text:
            out.append({**run, "text": text})
    return out or [{**runs[0], "text": ""}]


def deck_texts(doc, *, alt_text=False):
    """Every line of words in the deck, each with where it came from."""
    out = []
    for number, row in enumerate(doc.query_slides(limit=None), 1):
        slide = doc.slide_details(row["id"])

        def add(where, text, element=None, line=0, entry=0, locked=False):
            if text.strip():
                out.append(
                    {
                        "slide_id": slide["id"],
                        "slide_number": number,
                        "where": where,
                        "element_id": element,
                        "entry": entry,
                        "line": line,
                        "text": text,
                        "locked": locked,
                    }
                )

        add("title", slide["title"])
        for element in slide["elements"]:
            if element["kind"] in {"shape", "text"} and "paragraphs" in element["payload"]:
                for line, paragraph in enumerate(element["payload"]["paragraphs"]):
                    add("text", "".join(r["text"] for r in paragraph["runs"]), element["id"], line, locked=element["locked"])
            if alt_text and element["accessibility"].get("alt_text"):
                add("alt", element["accessibility"]["alt_text"], element["id"])
        for entry, text in _lines(slide["notes"]):
            for line, part in enumerate(text.split("\n")):
                add("notes", part, line=line, entry=entry)
    if sum(len(item["text"]) for item in out) > MAX_TEXT:
        raise BadRequest("This deck has too much text to check in one go.")
    return out


class Assistant:
    def __init__(self, data_dir=None, hub=None, proofreader_module=PROOFREADER):
        self.hub = hub or make_hub()
        self.data_dir = Path(data_dir) if data_dir else None
        self.proofreader_module = proofreader_module
        self.lock = RLock()  # agents are used one request at a time
        self.outline = None  # the last document read, waiting to be turned into slides
        self.report = None  # the last proofreading, waiting for fixes to be applied
        self._proofreader = None

    def status(self):
        """Cheap: says which agents this SLAI checkout has, without loading any of them."""
        rows = []
        for key, spec in self.hub.specs.items():
            rows.append({"key": key, "label": spec.label, "present": self.hub.present(key)})
        return {"agents": rows, "document_types": list(DOCUMENT_TYPES)}

    # ------------------------------------------------------------------------------------------- Reader Agent
    def read_document(self, name, raw):
        name = PurePosixPath(str(name).replace("\\", "/")).name
        suffix = Path(name).suffix.lower()
        if suffix not in DOCUMENT_TYPES:
            raise BadRequest("Choose a Word (.docx), PDF, Markdown, text or HTML file.")
        if not raw:
            raise BadRequest("That file is empty.")
        with self.lock, TemporaryDirectory(prefix="spt-read-") as folder:
            path = Path(folder) / ("document" + suffix)
            path.write_bytes(raw)
            agent = self.hub.require("reader")
            with self.hub.timed("Reader Agent", "parse") as call:
                answer = agent.perform_task(
                    {
                        "files": [str(path)],
                        "operation": "parse",
                        "include_documents": True,
                        "include_content": True,
                        "use_cache": False,
                    }
                )
                documents = (answer.get("payload") or {}).get("documents") or []
                content = documents[0].get("content") if documents else None
                call["ok"] = isinstance(content, str)
        if not isinstance(content, str) or not content.strip():
            raise BadRequest(
                "The Reader Agent found no text in that file. A scanned page is a picture and has none.",
                details={"status": str(answer.get("status"))},
            )
        slides, truncated = slides_from_text(content, suffix, Path(name).stem)
        self.outline = {
            "id": token_hex(8),
            "name": name,
            "sha256": sha256(raw).hexdigest(),
            "slides": slides,
        }
        return {**self.outline, "truncated": truncated}

    # ----------------------------------------------------------------------------------------- Language Agent
    def _writer_proofreader(self, root):
        if self._proofreader is None:
            try:
                module = importlib.import_module(self.proofreader_module)
            except ImportError as exc:
                raise DependencyMissing(
                    "Proofreading uses SLAI Writer's checking layer, which was not found",
                    details={"reason": str(exc)},
                    hint="applications/slai_writer must be present in the SLAI folder.",
                ) from exc
            self._proofreader = module.Proofreader(
                slai_root=root,
                spell_provider=lambda: self.hub.require("spelling"),
                grammar_provider=self._grammar,
            )
        return self._proofreader

    def _grammar(self, blocks):
        """SLAI's grammar processor as Writer's layer expects it: only concrete, localised, confident corrections."""
        nlp, grammar = self.hub.require("nlp"), self.hub.require("grammar")
        found = []
        with self.hub.timed("Language Agent", "grammar"):
            for block, text in blocks:
                parsed = nlp.analyze_text(text)
                result = grammar.analyze_tokens(
                    list(parsed.tokens or ()),
                    dependencies=list(parsed.dependencies or ()),
                    full_text_snippet=text,
                )
                for issue in result.issues or ():
                    span, replacement = issue.source_text_char_span, issue.replacement
                    if (issue.confidence or 0) < 0.8 or not replacement or not span:
                        continue
                    found.append(
                        {
                            "block": block,
                            "start": int(span[0]),
                            "end": int(span[1]) + 1,
                            "message": issue.description,
                            "replacement": replacement,
                            "confidence": issue.confidence,
                            "rule": str(getattr(issue, "rule_id", None) or issue.code),
                        }
                    )
        return found

    def proofread(self, texts, revision, *, root, language="en", ignore=()):
        if language not in LANGUAGES:
            raise BadRequest("Proofreading is available for English and Dutch.")
        blocks = [
            (str(i), item["text"], "heading" if item["where"] == "title" else "paragraph")
            for i, item in enumerate(texts)
        ]
        with self.lock:
            checker = self._writer_proofreader(root)
            notes = []
            if language == "en":
                try:
                    self.hub.require("spelling")
                except DependencyMissing as exc:
                    notes.append(f"{exc.message}.")
            with self.hub.timed("Language Agent", "proofread"):
                result = checker.check(
                    blocks, language=language, kinds=("spelling", "grammar"), known_words=ignore
                )
        issues = []
        for issue in result.issues:
            item = texts[int(issue["block"])]
            issues.append(
                {
                    "id": f"{issue['block']}-{issue['start']}-{issue['id']}",
                    "slide_id": item["slide_id"],
                    "slide_number": item["slide_number"],
                    "where": WHERE[item["where"]],
                    "element_id": item["element_id"],
                    "locked": item["locked"],
                    "word": issue["text"],
                    "message": issue["message"],
                    "suggestions": issue["suggestions"],
                    "context": issue["context"],
                    "category": issue["category"],
                    "_block": int(issue["block"]),
                    "_start": issue["start"],
                    "_end": issue["end"],
                }
            )
        self.report = {"id": token_hex(8), "revision": revision, "texts": texts, "issues": issues}
        return {
            "report_id": self.report["id"],
            "issues": [{k: v for k, v in i.items() if not k.startswith("_")} for i in issues],
            "providers": result.providers,
            "reason": " ".join(filter(None, [result.reason, *notes])) or None,
            "truncated": result.truncated,
        }

    def corrections(self, doc, report_id, fixes):
        """Native operations for the chosen suggestions, and how many of them they carry out."""
        report = self.report
        if not report or report["id"] != report_id or report["revision"] != doc.revision:
            raise Conflict("The deck has changed since it was checked. Check it again.")
        by_id = {i["id"]: i for i in report["issues"]}
        wanted = {}
        for fix in fixes:
            issue = by_id.get(fix.get("id"))
            if not issue or fix.get("replacement") not in issue["suggestions"]:
                raise BadRequest("That correction is not one the check offered.")
            if not issue["locked"]:
                wanted.setdefault(issue["_block"], []).append((issue["_start"], issue["_end"], fix["replacement"]))
        count, operations, notes, payloads = 0, [], {}, {}
        for block, edits in wanted.items():
            item = report["texts"][block]
            line, limit, kept = item["text"], len(item["text"]), []
            for start, end, replacement in sorted(edits, reverse=True):
                if end <= limit:  # two findings on the same letters: the later one stands
                    line, limit, count = line[:start] + replacement + line[end:], start, count + 1
                    kept.append((start, end, replacement))
            slide_id = item["slide_id"]
            if item["where"] == "title":
                operations.append({"op": "update_slide", "slide_id": slide_id, "updates": {"title": line}})
            elif item["where"] == "text":
                element = item["element_id"]
                if element not in payloads:
                    elements = doc.slide_details(slide_id)["elements"]
                    payloads[element] = next(e for e in elements if e["id"] == element)["payload"]
                paragraph = payloads[element]["paragraphs"][item["line"]]
                for start, end, replacement in kept:  # last first, so earlier positions still hold
                    paragraph["runs"] = _splice(paragraph["runs"], start, end, replacement)
            else:
                entries = notes.setdefault(slide_id, doc.slide_details(slide_id, include_elements=False)["notes"])
                entry = entries[item["entry"]]
                parts = (entry if isinstance(entry, str) else entry["text"]).split("\n")
                parts[item["line"]] = line
                text = "\n".join(parts)
                entries[item["entry"]] = text if isinstance(entry, str) else {**entry, "text": text}
        operations += [
            {"op": "update_element", "element_id": element, "updates": {"payload": payload}}
            for element, payload in payloads.items()
        ]
        operations += [
            {"op": "update_slide", "slide_id": slide_id, "updates": {"notes": entries}}
            for slide_id, entries in notes.items()
        ]
        return operations, count

    # ------------------------------------------------------------------------------------------ Privacy Agent
    def privacy(self, texts):
        payload = {f"k{i}": item["text"] for i, item in enumerate(texts)}
        with self.lock:
            agent = self.hub.require("privacy")
            with self.hub.timed("Privacy Agent", "identify_entities"):
                result = agent.data_id.identify_entities(payload)
        rows = [
            (e["path"], KINDS.get(e["entity_type"], e["entity_type"].replace("_", " ").capitalize()), e.get("preview"), e.get("severity"))
            for e in result["detected_entities"]
        ] + [
            # The agent's own preview of these quotes the line in full, so it is not passed on.
            (a["path"], f"Mentions {a['attribute'].replace('_', ' ')} details", None, None)
            for a in result["sensitive_attributes"]
        ]
        findings, seen = [], set()
        for path, label, preview, severity in rows:
            match = re.search(r"k(\d+)", path)
            if not match or (path, label) in seen:
                continue
            seen.add((path, label))
            item = texts[int(match.group(1))]
            findings.append(
                {
                    "slide_id": item["slide_id"],
                    "slide_number": item["slide_number"],
                    "where": WHERE[item["where"]],
                    "element_id": item["element_id"],
                    "kind": label,
                    "preview": preview,
                    "severity": severity,
                }
            )
        findings.sort(key=lambda f: f["slide_number"])
        return {"findings": findings, "scanned": len(texts)}

    # --------------------------------------------------------------------------------------- Provenance Agent
    def _ledger(self):
        if self.data_dir is None:
            raise DependencyMissing("There is no data folder to keep the record in")
        agent = self.hub.require("provenance")
        return agent, agent.audit_ledger(self.data_dir / "agent_changes.jsonl")

    def record(self, kind, agent_id, document_id, before, after, payload):
        """Note a change made from an agent's proposal. The change has happened either way, so a failure is reported, not raised."""
        try:
            with self.lock:
                agent, ledger = self._ledger()
                with self.hub.timed("Provenance Agent", "record_audit_event"):
                    agent.record_audit_event(
                        ledger,
                        event_id=token_hex(16),
                        kind=kind,
                        actor={"id": agent_id, "type": "ai"},
                        subject={"deck": document_id},
                        revision={"before": before, "after": after},
                        payload=payload,
                    )
            return {"recorded": True}
        except Exception as exc:  # noqa: BLE001 - the reason is shown to the person
            return {"recorded": False, "reason": getattr(exc, "message", None) or str(exc)}

    def history(self, document_id):
        with self.lock:
            agent, ledger = self._ledger()
            with self.hub.timed("Provenance Agent", "verify_audit"):
                verdict = agent.verify_audit(ledger)
            records = [r for r in ledger.records() if r.get("subject", {}).get("deck") == document_id]
        return {
            "intact": bool(verdict.get("ok")),
            "records": [
                {"at": r["ts"], "kind": r["kind"], "agent": r["actor"]["id"], "detail": r["payload"]}
                for r in reversed(records[-50:])
            ],
        }
