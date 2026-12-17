"""Bounded background execution for analysis and agent workflows.

States: queued → authorized → running → completed | partial | failed, or cancelled / expired.

Cancellation is cooperative. A task checks ``task.checkpoint()`` between steps; a step that is inside an opaque provider
call finishes on its own, and the task then reports ``work_stopped: false`` — only delivery of its result was suppressed.
"""
from __future__ import annotations

import threading
import time
from collections import OrderedDict
from concurrent.futures import ThreadPoolExecutor
from secrets import token_hex

from applications.tools.errors import BadRequest, Conflict, DependencyMissing

WORKERS = 2
MAX_PENDING = 8
MAX_KEPT = 64
DEADLINE = 180.0
FINAL = frozenset({"completed", "partial", "cancelled", "expired", "failed"})


class Cancelled(Exception):
    pass


class Expired(Exception):
    pass


class Task:
    def __init__(self, capability, generation, deadline):
        self.id = token_hex(12)
        self.capability, self.generation = capability, generation
        self.state = "queued"
        self.created = time.monotonic()
        self.started = self.finished = None
        self.deadline = self.created + deadline
        self.progress = None
        self.result = self.error = None
        self.partial = []
        self.work_stopped = True
        self._cancel = threading.Event()

    def checkpoint(self, done=None, total=None, step=None):
        if done is not None:
            self.progress = {"done": done, "total": total, "step": step}
        if self._cancel.is_set():
            raise Cancelled
        if time.monotonic() > self.deadline:
            raise Expired

    def describe(self):
        out = {"id": self.id, "capability": self.capability, "state": self.state, "progress": self.progress,
               "partial": list(self.partial),
               "queued_ms": round(((self.started or self.finished or time.monotonic()) - self.created) * 1000)}
        if self.started is not None:
            out["run_ms"] = round(((self.finished or time.monotonic()) - self.started) * 1000)
        if self.state == "completed" or self.state == "partial":
            out["result"] = self.result
        if self.error:
            out["error"] = self.error
        if self.state in ("cancelled", "expired"):
            out["work_stopped"] = self.work_stopped
        return out


def _category(exc):
    if isinstance(exc, DependencyMissing):
        return "provider_unavailable"
    if isinstance(exc, PermissionError):
        return "not_authorized"
    if isinstance(exc, Conflict):
        return "stale"
    if isinstance(exc, BadRequest):
        return "invalid_request"
    return "internal"


class Tasks:
    def __init__(self, workers=WORKERS, max_pending=MAX_PENDING):
        self._pool = ThreadPoolExecutor(workers, thread_name_prefix="spt-task")
        self._lock = threading.Lock()
        self._tasks = OrderedDict()
        self._max_pending = max_pending

    def submit(self, capability, generation, work, *, deadline=DEADLINE, authorize=None):
        """Run ``work(task)`` on a worker. ``authorize()`` runs first, on the worker, immediately before the work."""
        task = Task(capability, generation, deadline)
        with self._lock:
            if sum(t.state not in FINAL for t in self._tasks.values()) >= self._max_pending:
                raise BadRequest("The Assistant is busy. Try again when a current task finishes.")
            self._tasks[task.id] = task
            while len(self._tasks) > MAX_KEPT:
                key = next((k for k, t in self._tasks.items() if t.state in FINAL), None)
                if key is None:
                    break
                del self._tasks[key]
        self._pool.submit(self._run, task, work, authorize)
        return task

    def _run(self, task, work, authorize):
        entered = False
        try:
            task.checkpoint()
            if authorize is not None:
                authorize()
            task.state = "authorized"
            task.checkpoint()
            task.started, task.state = time.monotonic(), "running"
            entered = True
            result = work(task)
            task.work_stopped = False
            task.checkpoint()                       # a late cancel or deadline suppresses delivery
            task.result = result
            task.state = "partial" if task.partial else "completed"
        except Cancelled:
            task.state = "cancelled"
            task.work_stopped = task.work_stopped or not entered
        except Expired:
            task.state = "expired"
        except Exception as exc:                    # noqa: BLE001 - reported by category; raw provider text is not echoed
            category = _category(exc)
            message = getattr(exc, "message", None) or (str(exc) if category != "internal" else "The task failed unexpectedly.")
            task.error = {"category": category, "message": message, "type": type(exc).__name__}
            reason = (getattr(exc, "details", None) or {}).get("reason") if isinstance(getattr(exc, "details", None), dict) else None
            if reason:
                task.error["reason"] = reason
            task.state = "failed"
        finally:
            task.finished = time.monotonic()

    def get(self, task_id, generation):
        with self._lock:
            task = self._tasks.get(task_id)
        if task is None or task.generation != generation:
            raise BadRequest("That task is not running for this presentation.")
        return task

    def cancel(self, task_id, generation):
        task = self.get(task_id, generation)
        task._cancel.set()
        return task

    def cancel_generation(self, generation):
        with self._lock:
            for task in self._tasks.values():
                if task.generation == generation and task.state not in FINAL:
                    task._cancel.set()

    def close(self):
        with self._lock:
            for task in self._tasks.values():
                task._cancel.set()
        self._pool.shutdown(wait=False, cancel_futures=True)
