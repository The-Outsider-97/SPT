"""Scale measurements: ``python -m applications.spt.tests.benchmark_scale [--json FILE]``.

Measures what a person waits for as a deck grows: opening, saving, one edit (the server's whole answer to it, which is what the editor
receives after every change), undo, one slide's drawing, and the size of what the editor is sent. Medians of several runs, with the matrix
and the machine recorded; the numbers say nothing about other machines. Nothing here asserts a threshold: it is for deciding what to
optimize and for noticing when something changed by a lot (the test in test_scale.py uses generous ceilings).
"""
import argparse
import json
import platform
import statistics
import sys
import tempfile
import time
from pathlib import Path

from applications.spt.server import Studio
from src.utils.spt import SPTDocument

BOX = {"x": 10, "y": 10, "width": 120, "height": 60}


def build(slides, objects, tracks=0):
    doc = SPTDocument.new("Scale")
    first = doc.query_slides()[0]["id"]
    ids = [first] + [doc.add_slide(f"Slide {n}") for n in range(1, slides)]
    ops = []
    for n, slide in enumerate(ids):
        for k in range(objects):
            eid = f"{n:04d}{k:04d}-0000-4000-8000-{n:04d}{k:08d}"[:36]
            ops.append({"op": "insert_object", "slide_id": slide, "element_id": eid, "kind": "text" if k % 2 else "shape",
                        "bounds": {"x": (k % 20) * 40, "y": (k // 20) * 30, "width": 36, "height": 26}, **({"text": f"Item {k}"} if k % 2 else {})})
            if k < tracks:
                ops.append({"op": "add_animation", "slide_id": slide, "track": {"target_id": eid, "property": "opacity", "trigger": "on-click", "duration": 1,
                                                                                "keyframes": [{"offset": 0, "value": 0}, {"offset": 1, "value": 1}]}})
    for start in range(0, len(ops), 500):
        doc.apply(ops[start:start + 500])
    return doc, ids


def timed(fn, runs=5):
    samples = []
    for _ in range(runs):
        began = time.perf_counter()
        fn()
        samples.append((time.perf_counter() - began) * 1000)
    return round(statistics.median(samples), 1)


def measure(slides, objects, tracks=0):
    doc, ids = build(slides, objects, tracks)
    raw = doc.dumps()
    out = {"slides": slides, "objects_per_slide": objects, "tracks_per_slide": tracks, "bytes": len(raw),
           "open_ms": timed(lambda: SPTDocument.from_bytes(raw)), "save_ms": timed(doc.dumps),
           "validate_ms": timed(doc.validate), "draw_one_slide_ms": timed(lambda: doc.compile_slide(ids[len(ids) // 2]))}
    with tempfile.TemporaryDirectory() as scratch:
        app = Studio(SPTDocument.from_bytes(raw, mode="write"), data_dir=Path(scratch))
        slide = ids[len(ids) // 2]
        counter = [0]

        def one_edit():
            counter[0] += 1
            app.document.apply([{"op": "update_slide", "slide_id": slide, "updates": {"title": f"t{counter[0]}"}}])

        def edit_and_answer():
            one_edit()
            app.state(slide)

        out["edit_ms"] = timed(one_edit)
        out["edit_and_state_ms"] = timed(edit_and_answer)
        out["state_bytes"] = len(json.dumps(app.state(slide), default=str))
        out["undo_ms"] = timed(lambda: (one_edit(), app.document.undo()))
        out["recovery_snapshot_ms"] = timed(lambda: (app.autosave.store.record(app.generation, app.document, app.document.dumps(), True, 5)), runs=3)
    return out


MATRIX = [(1, 10, 0), (10, 10, 0), (100, 10, 0), (300, 10, 0), (10, 100, 0), (10, 500, 0), (1, 1000, 0), (50, 50, 20), (10, 200, 200)]


def main(argv=None):
    parser = argparse.ArgumentParser()
    parser.add_argument("--json")
    parser.add_argument("--quick", action="store_true")
    args = parser.parse_args(argv)
    rows = []
    for slides, objects, tracks in (MATRIX[:5] if args.quick else MATRIX):
        row = measure(slides, objects, tracks)
        rows.append(row)
        print(json.dumps(row), flush=True)
    report = {"machine": {"platform": platform.platform(), "python": platform.python_version()}, "rows": rows}
    if args.json:
        Path(args.json).write_text(json.dumps(report, indent=2), encoding="utf-8")
    return 0


if __name__ == "__main__":
    sys.exit(main())
