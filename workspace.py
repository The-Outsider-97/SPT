"""Local-only asset catalog and revision journal. Nothing here is needed to play a deck."""
from __future__ import annotations

import json
import math
import os
import sqlite3
import tempfile
import threading
import time
from contextlib import contextmanager
from hashlib import sha256
from pathlib import Path

from applications.tools.errors import BadRequest, Conflict
from applications.tools.storage import Pref, Prefs
from src.utils.presentation_formats.spt_elements import new_element
from src.utils.presentation_formats.spt_visual import SDRW, SVG, inspect_visual
from src.utils.presentation_formats.utils.spt_helpers import finite
from src.utils.spatial_formats.common.atomic import file_sha256
from src.utils.spt import SPTDocument, SPTError

DEFAULTS = {"enabled": True, "interval": 60, "retention": 5, "startup": True}
SETTINGS = {"enabled": Pref(bool), "interval": Pref(int, allowed=(30, 60, 300, 600, 900, 1800, 3600)),
            "retention": Pref(int, low=1, high=20), "startup": Pref(bool)}


def label(value):
    if not isinstance(value, str) or not 1 <= len(value.strip()) <= 255 or any(ord(c) < 32 for c in value):
        raise BadRequest("Enter a name between 1 and 255 characters.")
    return value.strip()


class Workspace:
    """One local SQLite transaction per catalog update or recovery checkpoint."""

    def __init__(self, directory):
        self.temp = None if directory else tempfile.TemporaryDirectory(prefix="spt-")
        root = Path(directory or self.temp.name)
        root.mkdir(mode=0o700, parents=True, exist_ok=True)
        self.path = root / "studio.sqlite"
        self.path.touch(mode=0o600, exist_ok=True)
        self.prefs = Prefs(root / "autosave.json", SETTINGS)
        with self.db() as db:
            db.executescript("""
                CREATE TABLE IF NOT EXISTS uploads(
                  id TEXT PRIMARY KEY, name TEXT, original TEXT, alt TEXT, created REAL, used REAL,
                  metadata TEXT, source BLOB, thumbnail BLOB);
                CREATE TABLE IF NOT EXISTS snapshots(
                  session TEXT, revision INTEGER, title TEXT, saved REAL, manual INTEGER,
                  digest TEXT, source BLOB, PRIMARY KEY(session,revision,manual));
                CREATE INDEX IF NOT EXISTS recent ON snapshots(saved);
            """)

    @contextmanager
    def db(self):
        db = sqlite3.connect(self.path, timeout=5)
        db.row_factory = sqlite3.Row
        try:
            db.execute("PRAGMA synchronous=FULL")
            with db:
                yield db
        finally:
            db.close()

    def register(self, name, raw, alt=""):
        name = label(name)
        meta, thumb = inspect_visual(name, raw)
        key = "sha256-" + sha256(raw).hexdigest()
        with self.db() as db:
            db.execute("BEGIN IMMEDIATE")
            if not db.execute("SELECT 1 FROM uploads WHERE id=?", (key,)).fetchone():
                count, total = db.execute("SELECT count(*),coalesce(sum(length(source)),0) FROM uploads").fetchone()
                if count >= 5000 or total+len(raw) > 2**31:
                    raise BadRequest("Uploads is full. Remove unused files before adding more.")
                db.execute("INSERT INTO uploads VALUES(?,?,?,?,?,?,?,?,?)",
                           (key, name, name, alt or Path(name).stem, time.time(), 0, json.dumps(meta), raw, thumb))
        return key

    def entries(self):
        with self.db() as db:
            rows = db.execute("SELECT id,name,original,alt,created,used,metadata FROM uploads ORDER BY created DESC")
            return [{**{k: row[k] for k in row.keys() if k != "metadata"},
                     **{k: v for k, v in json.loads(row["metadata"]).items() if k not in ("outline", "paint")}}
                    for row in rows]

    def thumbnail(self, key):
        with self.db() as db:
            row = db.execute("SELECT metadata,thumbnail FROM uploads WHERE id=?", (key,)).fetchone()
            if not row:
                raise BadRequest("This upload has been removed.")
            mime = json.loads(row["metadata"])["media_type"]
            return (SVG if mime in (SDRW, SVG) else "image/png"), row["thumbnail"]

    def manage(self, data):
        with self.db() as db:
            if data["action"] == "remove":
                db.execute("DELETE FROM uploads WHERE id=?", (data["id"],))
            elif data["action"] == "rename":
                db.execute("UPDATE uploads SET name=? WHERE id=?", (label(data["name"]), data["id"]))
            else:
                raise BadRequest("Unknown Uploads command.")

    def insert(self, doc, slide, keys, x=None, y=None, alt=None):
        if not isinstance(keys, list) or not 1 <= len(keys) <= 32 or not all(isinstance(k, str) for k in keys):
            raise BadRequest("Insert between 1 and 32 assets at a time.")
        canvas = doc.compile_slide(slide, authored=True)["canvas"]
        w, h = canvas["width"], canvas["height"]
        x = w/2 if x is None else finite(x, "drop x")
        y = h/2 if y is None else finite(y, "drop y")
        cols = math.ceil(math.sqrt(len(keys)))
        rows = math.ceil(len(keys)/cols)
        cw, ch = min(w*.5, w/cols), min(h*.60, h/rows)
        left = max(0, min(w-cw*cols, x-cw/2))
        top = max(0, min(h-ch*rows, y-ch/2))
        items, ops, files, total = [], [], {}, 0
        with self.db() as db:
            for i, key in enumerate(keys):
                row = db.execute("SELECT name,original,alt,metadata,source FROM uploads WHERE id=?", (key,)).fetchone()
                if not row or key != "sha256-"+sha256(row["source"]).hexdigest():
                    raise BadRequest("A file was removed or damaged. Upload it again.")
                meta = json.loads(row["metadata"])
                mime = meta["media_type"]
                if key not in files:
                    total += len(row["source"])
                    if total > 128*1024*1024:
                        raise BadRequest("Insert at most 128 MiB at once.")
                    files[key] = (row["source"], mime, row["original"], None)
                ratio = meta["width"]/meta["height"]
                width = min(cw, ch*ratio) * (.92 if len(keys) > 1 else 1)
                height = width/ratio
                cx = left + (i % cols + .5)*cw if len(keys)>1 else x
                cy = top + (i // cols + .5)*ch if len(keys)>1 else y
                bounds = {"x": max(0, min(w-width, cx-width/2)), "y": max(0, min(h-height, cy-height/2)),
                          "width": width, "height": height}
                drawing = mime == SDRW
                payload = {"asset_id": key, "visual": True}
                if drawing:
                    payload["view"] = {k: meta[k] for k in ("unit", "bounds", "outline", "paint") if k in meta}
                else:
                    payload["fit"] = "contain"
                item = new_element("sdrw" if drawing else "image", bounds, payload=payload,
                                   name=row["name"], role="image", alt_text=alt or row["alt"] or row["name"])
                items.append(item["id"])
                ops.append({"op": "add_element", "slide_id": slide, "element": item})
            db.executemany("UPDATE uploads SET used=? WHERE id=?", [(time.time(), k) for k in files])
            doc.apply_with_assets(files.values(), ops, expected_revision=doc.revision)
        return items

    def history(self, exclude=""):
        with self.db() as db:
            return [dict(row) for row in db.execute(
                """SELECT session,revision,title,saved,manual,length(source) AS size FROM snapshots
                   WHERE session<>? ORDER BY saved DESC""", (exclude,))]

    def record(self, session, doc, raw, manual, retention):
        now = time.time()
        with self.db() as db:
            db.execute("BEGIN IMMEDIATE")
            previous = db.execute("SELECT max(revision) FROM snapshots WHERE session=? AND manual=?",
                                  (session, manual)).fetchone()[0]
            if previous and previous > doc.revision:
                raise Conflict("A newer snapshot already exists.")
            db.execute("INSERT OR REPLACE INTO snapshots VALUES(?,?,?,?,?,?,?)",
                       (session, doc.revision, doc.title, now, manual, sha256(raw).hexdigest(), raw))
            db.execute("""DELETE FROM snapshots WHERE rowid IN (SELECT rowid FROM snapshots
                          WHERE session=? AND manual=? ORDER BY revision DESC LIMIT -1 OFFSET ?)""",
                       (session, manual, 1 if manual else retention))
            db.execute("""DELETE FROM snapshots WHERE session IN (SELECT session FROM snapshots
                          GROUP BY session ORDER BY max(saved) DESC LIMIT -1 OFFSET 10)""")
        return now

    def recover(self, session, manual=False, revision=None):
        with self.db() as db:
            rows = db.execute("""SELECT digest,source,revision FROM snapshots WHERE session=? AND manual=?
                                 ORDER BY revision DESC""", (session, manual))
            for digest, raw, number in rows:
                if revision is not None and number != revision:
                    continue
                if digest != sha256(raw).hexdigest():
                    continue
                try:
                    doc = SPTDocument.from_bytes(raw)
                    doc.validate().raise_for_errors()
                    return doc
                except SPTError:
                    continue
        raise BadRequest("No valid snapshot remains for this selection.")

    def discard(self, session):
        with self.db() as db:
            db.execute("DELETE FROM snapshots WHERE session=?", (session,))


def replace_file(path, expected, raw):
    """Only for a launch-authorized destination. Abort on changed, missing or redirected source."""
    fd, temp = tempfile.mkstemp(dir=path.parent, prefix=".spt-", suffix=".tmp")
    try:
        with os.fdopen(fd, "wb") as stream:
            stream.write(raw)
            stream.flush()
            os.fsync(stream.fileno())
        if path.is_symlink() or not path.is_file() or file_sha256(path) != expected:
            raise Conflict("File changed on disk. Save As to keep both versions.")
        os.replace(temp, path)
        if os.name == "posix":
            handle = os.open(path.parent, os.O_RDONLY)
            try:
                os.fsync(handle)
            finally:
                os.close(handle)
    finally:
        Path(temp).unlink(missing_ok=True)


class AutoSave:
    """Debounce native revisions in the server so a browser crash does not cancel pending saves."""

    def __init__(self, app, directory, write_file):
        self.app, self.store = app, Workspace(directory)
        self.settings = {**DEFAULTS, **self.store.prefs.snapshot()}
        self.writer = threading.Lock()
        self.timer = None
        self.reset(write_file)

    def reset(self, write_file=False):
        if self.timer:
            self.timer.cancel()
        doc = self.app.document
        if write_file and (doc.read_only or not doc.path or doc.path.suffix.lower() != ".spt" or not doc.source_digest):
            raise BadRequest("Choose a writable .spt file at launch to enable file autosave.")
        self.path = doc.path if write_file else None
        self.expected = doc.source_digest
        self.original = doc.snapshot() if doc.source_digest else None
        self.seen = self.saved = doc.revision
        self.since = self.stamp = 0
        self.error, self.saving = "", False

    def status(self):
        return {"settings": self.settings, "generation": self.app.generation, "revision": self.saved,
                "time": self.stamp, "error": self.error, "saving": self.saving,
                "destination": self.path.name if self.path else None}

    def changed(self, force=False):
        revision = self.app.document.revision
        if not force and revision == self.seen:
            return
        self.seen = revision
        now = time.monotonic()
        if self.timer:
            if (self.timer.is_alive() and self.settings["enabled"] and self.since
                    and now >= self.since + self.settings["interval"]):
                return  # Keep the due writer scheduled through a burst of edits.
            self.timer.cancel()
        if self.saved == revision or not self.settings["enabled"]:
            return
        self.since = self.since or now
        wait = max(0, min(2, self.since + self.settings["interval"] - now))
        self.timer = threading.Timer(wait, self.flush, args=(self.app.generation,))
        self.timer.daemon = True
        self.timer.start()

    def flush(self, session, manual=False, expected=None):
        # Never wait for the writer while holding the editor lock.
        with self.writer:
            with self.app.lock:
                if session != self.app.generation or (expected is not None and expected != self.app.document.revision):
                    if expected is not None:
                        raise Conflict("The presentation changed before saving.")
                    return
                if not manual and (not self.settings["enabled"] or self.saved == self.app.document.revision):
                    return
                doc = self.app.document.snapshot()
                path, original, digest = self.path, self.original, self.expected
                self.saving = True
                self.since = 0
            try:
                raw = doc.dumps()
                SPTDocument.from_bytes(raw).validate().raise_for_errors()
                if original and not manual:
                    self.store.record(session, original, original.dumps(), True, 1)
                stamp = self.store.record(session, doc, raw, manual, self.settings["retention"])
                with self.app.lock:
                    if session != self.app.generation:
                        return
                    self.original = None
                    if path and self.app.document.revision == doc.revision:
                        replace_file(path, digest, raw)
                        self.expected = sha256(raw).hexdigest()
                    self.saved, self.stamp, self.error = doc.revision, stamp, ""
                return raw
            except Exception as exc:
                with self.app.lock:
                    if session == self.app.generation:
                        self.error = str(exc) or "Could not write the presentation."
                if manual:
                    raise
            finally:
                with self.app.lock:
                    if session == self.app.generation:
                        self.saving = False
                        if doc.revision != self.app.document.revision:
                            self.changed(True)
