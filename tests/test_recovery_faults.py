"""Faults the recovery path has to survive, and the numbers that say how much work a fault can cost.

The coverage matrix (what is protected against what) is in docs/VERIFICATION.md. Each test here is one row of it, with the fault
really injected: a process killed in the middle of a write, a full disk, a locked or damaged catalog, a failing flush to the device.
"""
import os
import random
import signal
import sqlite3
import subprocess
import sys
import time
from hashlib import sha256
from pathlib import Path

import pytest

from applications.spt.server import Studio
from applications.spt.workspace import Workspace, replace_file
from applications.tools.errors import BadRequest
from src.utils.spt import SPTDocument

BOX = dict(x=0, y=0, width=80, height=45)


def add(doc):
    return doc.add_shape(doc.query_slides()[0]["id"], BOX, text="x")


def deck_on_disk(tmp_path):
    path = tmp_path / "deck.spt"
    SPTDocument.new("Faults").save(path)
    return path, Studio(SPTDocument.open(path, mode="write"), data_dir=tmp_path / "data", write_file=True)


# ------------------------------------------------------------------------------------------------ a process killed mid-write
WRITER = """
import sys, time
from pathlib import Path
from applications.spt.workspace import replace_file
from hashlib import sha256
path, payload_size = Path(sys.argv[1]), int(sys.argv[2])
current = path.read_bytes()
print("ready", flush=True)
for n in range(10_000):
    new = bytes([n % 251]) * payload_size
    replace_file(path, sha256(current).hexdigest(), new)
    current = new
"""


def test_killing_the_process_at_random_moments_never_leaves_a_torn_file(tmp_path):
    """SIGKILL (or the nearest the platform has) while the file is being replaced, 40 times, at moments chosen by a fixed seed."""
    path = tmp_path / "deck.spt"
    first = b"\x00" * 3_000_000
    path.write_bytes(first)
    rng = random.Random(7)
    seen_values, kills = set(), 0
    for _ in range(40):
        child = subprocess.Popen([sys.executable, "-B", "-c", WRITER, str(path), "3000000"], stdout=subprocess.PIPE, text=True,
                                 env={**os.environ, "PYTHONPATH": str(Path(__file__).resolve().parents[3])})
        assert child.stdout.readline().strip() == "ready"
        time.sleep(rng.uniform(0.0, 0.15))                    # the moment of the kill is the variable here, not a wait for anything to happen
        child.send_signal(signal.SIGKILL if hasattr(signal, "SIGKILL") else signal.SIGTERM)
        child.wait(10)
        kills += 1
        data = path.read_bytes()
        assert len(data) == 3_000_000 and len(set(data)) == 1, "the file is neither the old content nor a complete new one"
        seen_values.add(data[0])
    assert kills == 40 and len(seen_values) > 1, "the writer never got far enough for the test to mean anything"
    assert not [p for p in tmp_path.iterdir() if p.name != "deck.spt" and not p.name.startswith(".spt-")], "unexpected files"


# ------------------------------------------------------------------------------------------------ the device or the catalog fails
@pytest.mark.parametrize("where", ["fsync", "replace", "write"])
def test_a_failing_device_leaves_the_file_alone_and_the_next_save_recovers(tmp_path, monkeypatch, where):
    path, app = deck_on_disk(tmp_path)
    original = path.read_bytes()
    add(app.document)
    boom = OSError(28, "No space left on device")
    with monkeypatch.context() as patch:
        if where == "fsync":
            patch.setattr("applications.spt.workspace.os.fsync", lambda fd: (_ for _ in ()).throw(boom))
        elif where == "replace":
            patch.setattr("applications.spt.workspace.os.replace", lambda *a: (_ for _ in ()).throw(boom))
        else:
            real = os.fdopen

            class Failing:
                def __init__(self, stream):
                    self.stream = stream

                def __enter__(self):
                    return self

                def __exit__(self, *exc):
                    self.stream.close()

                def write(self, data):
                    raise boom
            patch.setattr("applications.spt.workspace.os.fdopen", lambda *a, **k: Failing(real(*a, **k)))
        app.autosave.flush(app.generation)
    assert app.autosave.error, "the failure was not reported"
    assert path.read_bytes() == original, "a failed write changed the file"
    assert not list(tmp_path.glob(".spt-*.tmp")), "a failed write left its temporary file"
    assert app.autosave.store.recover(app.generation).dumps() == app.document.dumps(), "the recovery copy was not kept"
    app.autosave.flush(app.generation)
    assert not app.autosave.error and path.read_bytes() == app.document.dumps()


@pytest.mark.parametrize("message", ["database or disk is full", "database is locked", "disk I/O error"])
def test_a_catalog_that_cannot_be_written_is_reported_never_raised_from_the_timer(tmp_path, monkeypatch, message):
    path, app = deck_on_disk(tmp_path)
    original = path.read_bytes()
    add(app.document)
    real = app.autosave.store.record

    def failing(*args, **kwargs):
        raise sqlite3.OperationalError(message)
    monkeypatch.setattr(app.autosave.store, "record", failing)
    assert app.autosave.flush(app.generation) is None                        # a background save reports and returns
    assert message in app.autosave.error and path.read_bytes() == original, "the file must wait for a recovery copy that exists"
    with pytest.raises(sqlite3.OperationalError):
        app.autosave.flush(app.generation, True)                              # a save the person asked for says so
    monkeypatch.setattr(app.autosave.store, "record", real)
    app.autosave.flush(app.generation)
    assert not app.autosave.error and path.read_bytes() == app.document.dumps()


def test_a_damaged_catalog_is_set_aside_not_deleted_and_start_up_goes_on(tmp_path):
    data = tmp_path / "data"
    first = Studio(SPTDocument.new("Before"), data_dir=data)
    add(first.document)
    first.autosave.flush(first.generation, True)
    del first
    catalog = data / "studio.sqlite"
    kept = catalog.read_bytes()
    catalog.write_bytes(kept[: len(kept) // 2] + b"\xff" * 4096)             # half a catalog and then garbage
    again = Studio(SPTDocument.new("After"), data_dir=data)
    aside = list(data.glob("studio.sqlite.damaged-*"))
    assert len(aside) == 1 and aside[0].stat().st_size > 0, "the damaged catalog must be kept for hand recovery"
    assert any("recovery catalog could not be read" in w for w in again.warnings)
    add(again.document)
    again.autosave.flush(again.generation, True)                              # and a working catalog is back
    assert again.autosave.store.recover(again.generation, True)


def test_the_whole_catalog_missing_or_empty_starts_clean(tmp_path):
    data = tmp_path / "data"
    Workspace(data)
    (data / "studio.sqlite").write_bytes(b"")
    app = Studio(SPTDocument.new("x"), data_dir=data)
    assert not list(data.glob("studio.sqlite.damaged-*")) and not app.warnings


# ------------------------------------------------------------------------------------------------ quotas and retention
def test_recovery_copies_stay_inside_a_byte_budget_and_the_newest_of_every_session_survives(tmp_path):
    store = Workspace(tmp_path)
    store.budget = 300_000
    blob = b"b" * 90_000
    for session in ("closed-a", "closed-b", "open"):
        for revision in range(1, 6):
            fake = type("D", (), {"revision": revision, "title": "T", "document_id": session})()
            store.record(session, fake, blob + bytes([revision]), False, 20)
    store.protected = {"open"}
    last = type("D", (), {"revision": 6, "title": "T", "document_id": "open"})()
    store.record("open", last, blob + b"\x06", False, 20)
    with store.db() as db:
        total = db.execute("SELECT sum(length(source)) FROM snapshots").fetchone()[0]
        newest = {r[0]: r[1] for r in db.execute("SELECT session, max(revision) FROM snapshots GROUP BY session")}
    assert total <= 300_000 + 90_001, "the budget was not kept"
    assert newest == {"closed-a": 5, "closed-b": 5, "open": 6}, newest


def test_retention_keeps_the_newest_n_and_every_manual_save_slot(tmp_path):
    app = Studio(SPTDocument.new(), data_dir=tmp_path)
    a, session = app.autosave, app.generation
    a.settings["retention"] = 3
    for _ in range(9):
        add(app.document)
        a.flush(session)
    with a.store.db() as db:
        kept = [r[0] for r in db.execute("SELECT revision FROM snapshots WHERE session=? AND manual=0 ORDER BY revision", (session,))]
    assert kept == sorted(kept)[-3:] and len(kept) == 3 and kept[-1] == app.document.revision


# ------------------------------------------------------------------------------------------------ how much work can be lost
def wait_for(condition, seconds):
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        if condition():
            return True
        time.sleep(0.02)
    return condition()


def test_loss_window_after_the_last_edit_is_the_debounce_not_the_interval(tmp_path):
    """Measured: an edit followed by quiet is in a recovery copy after at most the 2 s debounce (plus the time to write it)."""
    app = Studio(SPTDocument.new(), data_dir=tmp_path)
    a = app.autosave
    started = time.monotonic()
    add(app.document)
    app.state()                                                               # what the editor's next request does: it notices the revision
    assert wait_for(lambda: a.saved == app.document.revision, 6)
    window = time.monotonic() - started
    assert window < 3.5, f"loss window after a quiet edit was {window:.2f} s"
    print(f"\nMEASURED loss window after the last edit: {window:.2f} s (debounce 2 s)")


def test_loss_window_during_continuous_editing_is_bounded_by_the_interval(tmp_path):
    """Measured with the interval shortened to 3 s: an edit every 0.25 s for 9 s still produces a recovery copy within interval + debounce."""
    app = Studio(SPTDocument.new(), data_dir=tmp_path)
    a = app.autosave
    a.settings["interval"] = 3
    began = time.monotonic()
    first_copy = None
    n = 0
    while time.monotonic() - began < 9:
        add(app.document)
        app.state()
        n += 1
        if first_copy is None and a.stamp:
            first_copy = time.monotonic() - began
        time.sleep(0.25)
    assert first_copy is not None, "continuous editing never produced a recovery copy: the debounce starves the save"
    assert first_copy <= 3 + 2 + 1, f"first recovery copy after {first_copy:.2f} s of continuous editing with a 3 s interval"
    print(f"\nMEASURED loss window during continuous editing: first copy after {first_copy:.2f} s with interval 3 s ({n} edits)")
