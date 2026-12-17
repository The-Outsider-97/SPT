"""Application state, document sessions and the native proposal transaction boundary."""

import json
import os
import sqlite3
from copy import deepcopy
from hashlib import sha256
from pathlib import Path
from secrets import token_hex
from threading import Lock, RLock
from time import monotonic

from applications.tools.errors import BadRequest, Conflict
from src.utils.presentation_formats import spt_shapes as shapes

from ..assistant import Assistant
from ..templates import Library
from ..workspace import AutoSave, Sessions, Workspace, label
from .settings import ROOT


PROPOSAL_TTL = 15 * 60  # process-local, never restored as an approval

from applications.tools.errors import DependencyMissing

from ..intelligence.capabilities import Inventory
from ..intelligence.policy import Policy
from ..intelligence.tasks import Tasks


def _digest(value):
    return sha256(json.dumps(value, sort_keys=True, ensure_ascii=False,
                             separators=(",", ":"), allow_nan=False).encode("utf-8")).hexdigest()


class Studio(Sessions):
    def __init__(self, document, prefs=None, assistant=None, client_dir=None, data_dir=None, write_file=False):
        super().__init__(Workspace(data_dir))
        self.library = Library(self.store)
        self.client_dir = Path(client_dir) if client_dir else ROOT / "dist"
        self.assistant = assistant if assistant is not None else Assistant(data_dir)
        self.policy = Policy.from_environment()
        self.inventory = Inventory(self.assistant, self.policy)
        self.tasks = Tasks()
        self._delivering = Lock()
        self.prefs = prefs
        self.appearance = prefs.snapshot() if prefs else {}
        self.clip = None
        explicit = bool(document.path or document.revision != 1 or document.title != "Untitled")
        launched = self.restore(document if explicit else None, write_file)
        self.launched = explicit          # a file was named at launch: open it at once, not Home
        if not self.sessions or (explicit and not launched):
            self.create(document, write_file=write_file)
        self.persist()

    def deliver_provenance(self, event=None):
        """Send owed audit events to the Provenance Agent. Safe to repeat: the agent deduplicates by event id.

        Returns the outcome for ``event`` when given. An event that cannot be delivered stays queued on disk and is tried
        again with the next agent change, including after a restart. Never call this while holding a deck lock.
        """
        outcome = {"recorded": False, "reason": "The change is queued for the Provenance Agent and will be retried."}
        with self._delivering:
            try:
                owed = self.store.outbox_pending()
            except sqlite3.Error:
                return outcome
            for row in owed:
                try:
                    self.policy.require_agents()
                except DependencyMissing as exc:
                    return {"recorded": False, "reason": exc.message}
                result = self.assistant.record(row["kind"], row["agent"], row["document"], row["before_revision"],
                                               row["after_revision"], row["payload"], event_id=row["event"])
                try:
                    self.store.outbox_result(row["event"], bool(result.get("recorded")))
                except sqlite3.Error:
                    pass
                if row["event"] == event:
                    outcome = result
        return outcome

    def create(self, document, *, name=None, write_file=False, recovered=False, remember=True):
        with self.guard:
            self.check_capacity()
            deck = Deck(self, document, name, write_file)
            if recovered:
                deck.autosave.portable = 0
                deck.autosave.saved = 0
                deck.autosave.original = deck.autosave.expected = None
            self.register(deck, remember=remember)
            if recovered:
                deck.autosave.changed(True)
            return deck

    def __getattr__(self, key):
        # The original single-deck Python API remains available to embedded callers.
        if key.startswith("_") or "sessions" not in self.__dict__:
            raise AttributeError(key)
        return getattr(self.resolve(), key)


class Deck:
    def __init__(self, desk, document, name, write_file):
        self.desk = desk
        self.lock = RLock()
        self.assistant = desk.assistant
        self.client_dir = desk.client_dir
        self.closed = False
        self.replace(document)
        if name:
            self.filename = label(name)
        self.autosave = AutoSave(self, desk.store, write_file)
        self.autosave.settings = desk.settings

    @property
    def dirty(self):
        return self.autosave.portable != self.document.revision

    def summary(self):
        return {"generation": self.generation, "revision": self.document.revision, "name": self.filename,
                "title": self.document.title, "dirty": self.dirty, "save": self.autosave.status(),
                "view": self.view, "presenting": self.show is not None,
                "canReveal": bool(self.location and hasattr(os, "startfile"))}

    def replace(self, document):
        # Keep generation publication atomic with registry replacement. Shutdown
        # and a competing lookup cannot see a half-replaced registered session.
        with self.lock, self.desk.guard:
            old = getattr(self, "generation", None)
            if old:
                self.check_session(old)
                if self.desk.sessions.get(old) is not self:
                    raise Conflict("This presentation session is no longer registered.")
            self.document = document
            self.location = document.path
            self.pending_save = None
            self.filename = document.path.name if document.path else document.title[:96] + ".spt"
            self.generation = token_hex(12)
            self.view = {}
            self.proposals = {}
            self.show = None
            self.show_id = None
            if old:
                self.autosave.reset()
                self.desk.sessions.pop(old, None)
                self.desk.store.protected.discard(old)
                self.desk.register(self)

    def state(self, selected=None):
        doc = self.document
        self.autosave.changed()
        self.proposals = {k: v for k, v in self.proposals.items()
                          if v["revision"] == doc.revision and v["expires"] > monotonic()}
        slides = doc.query_slides(limit=None)
        if selected not in {s["id"] for s in slides}:
            selected = slides[0]["id"]
        return {
            "generation": self.generation,
            "revision": doc.revision,
            "title": doc.title,
            "slides": slides,
            "sections": getattr(doc, "sections", None),
            "read_only": doc.read_only,
            "history": doc.history_state(),
            "slide": doc.slide_details(selected),
            "scene": doc.compile_slide(selected, authored=True, prompts=True),
            "layouts": doc.layouts,
            "templates": doc.templates,
            "templateEdit": doc.template_edit,
            "clipboard": self.clipboard(),
            "music": doc.music,
            "margins": doc.margins,
            "guides": doc.guides,
            "session_variables": getattr(doc, "session_variables", []),
            "dynamic_models": hasattr(doc, "model_render_data"),
            "superimposed_layers": getattr(doc, "superimposed_layers", None),
            "tab": self.summary(),
            "sounds": doc.sounds(),
            "shapeHandles": shape_handles(doc, selected),
        }

    def clipboard(self):
        clip = self.desk.clip
        if not clip:
            return None
        if clip["kind"] == "slides":
            return {"kind": "slides", "label": f"{len(clip['items'])} slides"}
        count = sum(e["kind"] != "group" for e in clip["elements"])
        label = (
            clip["slide"]["title"]
            if clip["kind"] == "slide"
            else f"{count} object{'' if count == 1 else 's'}"
        )
        return {"kind": clip["kind"], "label": label}

    def remember(self, version, kind, value):
        """Publish only against the exact deck snapshot used by an agent. Called under the studio lock."""
        self.check(version)
        # A browser's explicit Apply is a one-shot approval of its selected subset,
        # not permission for an agent to generate new operations or change the scope.
        content = deepcopy(value)
        proposal_id = content.get("id")
        if (not isinstance(proposal_id, str) or not 1 <= len(proposal_id) <= 128
                or {"envelope", "digest", "expires"}.intersection(content)):
            raise BadRequest("Invalid assistant proposal identity.")
        # A provider must never replace a preview already shown to the user.
        self.proposals = {k: v for k, v in self.proposals.items()
                          if v["revision"] == self.document.revision and v["expires"] > monotonic()}
        if (kind, proposal_id) in self.proposals:
            raise Conflict("This assistant proposal identity has already been used.")
        envelope = {"kind": kind, "document": self.document.document_id,
                    "generation": self.generation, "revision": self.document.revision,
                    "content": deepcopy(content)}
        self.proposals[kind, proposal_id] = {
            **content, "revision": self.document.revision, "envelope": envelope,
            "digest": _digest(envelope), "expires": monotonic() + PROPOSAL_TTL,
        }
        while len(self.proposals) > 4:
            del self.proposals[next(iter(self.proposals))]

    def proposal(self, data, kind, key):
        self.check(data)
        proposal_id = data.get(key)
        if not isinstance(proposal_id, str) or not 1 <= len(proposal_id) <= 128:
            raise BadRequest("Choose a valid assistant proposal.")
        value = self.proposals.get((kind, proposal_id))
        if not value or value["revision"] != self.document.revision or value["expires"] <= monotonic():
            self.proposals.pop((kind, proposal_id), None)
            raise Conflict("This proposal is no longer current. Run the check or read the document again.")
        envelope = value["envelope"]
        content = {k: v for k, v in value.items() if k not in {"envelope", "digest", "expires"}}
        if (envelope["document"] != self.document.document_id or envelope["generation"] != self.generation
                or envelope["revision"] != self.document.revision or envelope["kind"] != kind
                or envelope["content"].get("id") != proposal_id
                or _digest(envelope) != value["digest"]
                or content != {**envelope["content"], "revision": envelope["revision"]}):
            raise Conflict("This proposal is no longer valid.")
        return value

    def apply_assistant(self, proposal, operations, kind, actor, provenance=None):
        """Validate on a native snapshot, then write a local audit intent before applying.
        Called only under the deck lock by the existing authenticated Apply routes.
        This is a local user approval boundary, not a SLAI Governance authorization.
        """
        doc = self.document
        before = doc.revision
        with doc.snapshot() as candidate:
            candidate.apply(operations, expected_revision=before)
        if proposal["expires"] <= monotonic():
            raise Conflict("This proposal expired during validation.")
        event = token_hex(16)
        store = self.desk.store
        try:
            owed = None if provenance is None else {**provenance, "proposal_digest": proposal["digest"]}
            store.assistant_intent(event, doc.document_id, self.generation, before, kind,
                                   proposal["digest"], _digest(operations), actor, owed)
        except sqlite3.Error as exc:
            raise BadRequest("Could not persist the assistant audit intent; no changes were applied.") from exc
        try:
            self.check_session(proposal["envelope"]["generation"])
            if proposal["expires"] <= monotonic():
                raise Conflict("This proposal expired before committing.")
            doc.apply(operations, expected_revision=before, operation_id=event)
        except Exception:
            try:
                store.assistant_outcome(event, "rejected")
            except (sqlite3.Error, Conflict):
                pass  # pending intent remains visible; do not mask the original rejection
            raise
        # A crash or persistence error here is an unresolved intent, not proof of
        # a committed or saved deck. Never automatically reapply pending operations.
        # Invalidate every preview immediately on commit, even if response rendering fails.
        self.proposals.clear()
        try:
            store.assistant_outcome(event, "applied", doc.revision)
            local = "applied"
        except (sqlite3.Error, Conflict):
            local = "pending"
        return event, local

    def check_session(self, generation):
        """Revalidate the resolved session while holding its lock, not just at lookup."""
        if self.closed or self.desk.closing or generation != self.generation:
            raise Conflict("This presentation session is no longer available.")

    def check(self, data):
        self.check_session(data.get("generation"))
        if str(data.get("revision")) != str(self.document.revision):
            raise Conflict("The deck changed in another window. Refresh before editing.")


def shape_handles(doc, slide_id):
    """Where the on-canvas handles of each parametric shape on this slide go. Derived, never stored."""
    out = {}
    for element in doc.slide_details(slide_id)["elements"]:
        if element["kind"] == "shape" and "params" in element["payload"]:
            found = shapes.handles(element)
            if found:
                out[element["id"]] = found
    return out
