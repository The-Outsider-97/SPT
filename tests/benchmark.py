"""Run from the SLAI root with python -m applications.spt.tests.benchmark."""
from statistics import median
from time import perf_counter

from src.utils.spt import SPTDocument


def run():
    doc = SPTDocument.new("Scene benchmark")
    slide = doc.query_slides()[0]["id"]
    for i in range(60):
        target = doc.add_shape(slide, {"x": i * 5, "y": i, "width": 60, "height": 42})
        doc.apply([{"op": "set_motion_path", "element_id": target, "slide_id": slide,
                    "trigger": "absolute", "shape": "curve", "orient": "follow",
                    "points": [{"x": n * 40, "y": (-1)**n * 25, "duration": .5} for n in range(1, 7)]}])
    times = []
    for _ in range(3):
        start = perf_counter()
        for i in range(180):
            doc.compile_slide(slide, time_seconds=i / 60)
        times.append(round(1000 * (perf_counter() - start) / 180, 3))
    print("60 objects / 180 tracks / 180 timestamps, ms per scene", times, "median", median(times))


if __name__ == "__main__":
    run()
