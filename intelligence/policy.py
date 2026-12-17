"""Where agent work is authorized, and what SPT refuses when it is not.

Two modes, chosen by the host and never by a document, a request body or an agent:

``local`` (default)
    A person at this computer starts every task, agents run in this process on local data, and every change needs that
    person's approval of an exact operation set. No SLAI Governance decision is claimed.

``governed`` (``SPT_AGENT_POLICY=governed``)
    Agent-backed capabilities run only while SLAI Communication has a runtime installed that authorizes and requires a
    record of each execution (``communication_integration.governed_runtime``). ``observe_execution`` is a no-op without
    that runtime, so observation alone is never treated as authorization: without the runtime these capabilities fail
    closed. Deterministic tools, ordinary editing and playback are unaffected.
"""
from __future__ import annotations

import os
import sys
from dataclasses import dataclass
from hashlib import sha256

from applications.tools.errors import DependencyMissing

MODES = ("local", "governed")
ENV = "SPT_AGENT_POLICY"


def _runtime():
    """The installed Communication runtime, without importing SLAI's package as a side effect."""
    manager = sys.modules.get("src.communication.communication_manager")
    return manager.installed_communication() if manager is not None else None


@dataclass(frozen=True)
class Policy:
    mode: str = "local"

    @classmethod
    def from_environment(cls):
        raw = os.environ.get(ENV, "local").strip().lower() or "local"
        # An unknown value must not silently become the permissive mode.
        return cls(raw if raw in MODES else "governed")

    def enforcement(self):
        """``(enforced, reason)`` for the boundary as it is right now."""
        runtime = _runtime()
        if runtime is None:
            return False, "No SLAI Communication runtime is installed in this process."
        if getattr(runtime, "execution_records", None) != "required":
            return False, "The installed Communication runtime does not require execution records."
        return True, "SLAI Communication authorizes and records each agent execution."

    def require_agents(self):
        if self.mode == "local":
            return
        enforced, reason = self.enforcement()
        if not enforced:
            raise DependencyMissing("Governed agent work is not available", details={"reason": reason},
                                    hint="Ordinary editing and the deterministic tools still work.")

    def describe(self):
        enforced, reason = self.enforcement()
        if self.mode == "local":
            reason = ("Agents run on this computer when you start them. Changes need your approval. "
                      "No SLAI Governance authorization is claimed.")
        return {"mode": self.mode, "governed": self.mode == "governed" and enforced,
                "agents_allowed": self.mode == "local" or enforced, "reason": reason}

    def digest(self):
        state = self.describe()
        return sha256(f"{state['mode']}|{state['governed']}|{state['agents_allowed']}".encode()).hexdigest()
