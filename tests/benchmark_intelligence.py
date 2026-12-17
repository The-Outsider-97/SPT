"""Latency and memory of the deterministic Smart tools on a synthetic deck.

Run from the SLAI root:  python -m applications.spt.tests.benchmark_intelligence [slides] [repeats]
"""
import os
import platform
import statistics
import sys
import time
import tracemalloc
from uuid import uuid4

from applications.spt.intelligence import capabilities as C, context as X
from src.utils.spt import SPTDocument


def deck(slides):
    doc = SPTDocument.new("Benchmark")
    ops, first = [], doc.query_slides()[0]["id"]
    for n in range(slides):
        sid = first if n == 0 else str(uuid4())
        if n:
            ops.append({"op": "add_slide", "slide_id": sid, "title": f"Slide {n + 1}"})
        for k in range(6):
            ops.append({"op": "insert_object", "slide_id": sid, "kind": "text", "text": f"Item {k + 1} on slide {n + 1} reports a value of {n + k}.",
                        "bounds": {"x": 70 + (k % 2) * 410 + k, "y": 90 + (k // 2) * 135 + n % 5, "width": 360, "height": 90},
                        "style": {"font_size": 20}})
    doc.apply(ops)
    return doc


def measure(work, repeats):
    work()
    times = []
    for _ in range(repeats):
        start = time.perf_counter()
        work()
        times.append((time.perf_counter() - start) * 1000)
    tracemalloc.start()
    work()
    peak = tracemalloc.get_traced_memory()[1] / 2 ** 20
    tracemalloc.stop()
    times.sort()
    return statistics.median(times), times[min(len(times) - 1, int(len(times) * .95))], peak


def main(slides=40, repeats=20):
    doc = deck(slides)
    print(f"{platform.system()} {platform.machine()}, {os.cpu_count()} CPU cores, Python {platform.python_version()}")
    print(f"{slides} slides, {slides * 6} text objects, {repeats} timed runs after one warm-up. Peak is traced Python memory in a separate run.\n")
    print("| Tool | p50 | p95 | Peak |\n| --- | ---: | ---: | ---: |")
    scope = X.Scope.parse({"kind": "deck"})
    for key, capability in C.SMART.items():
        if key == "design.brand":
            continue
        def work(capability=capability):
            capability.analyze(doc, X.project(doc, scope, notes=True), {})
        p50, p95, peak = measure(work, repeats)
        print(f"| `{key}` | {p50:,.0f} ms | {p95:,.0f} ms | {peak:,.1f} MiB |")


if __name__ == "__main__":
    main(*map(int, sys.argv[1:3]))
