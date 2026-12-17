"""Conservative, read-only authoring advice on the native compiled scene.

No model calls, second renderer, or document operations. Frame intersections
are not pixel intersections; a finding is advice, never a proof of clipping.
"""
from collections import defaultdict
from math import cos, radians, sin, tan
import re

MAX_SCENE_OBJECTS = 128
MAX_SCENE_SLIDES = 64
EPSILON = 0.01
HEX = re.compile(r"#[0-9a-fA-F]{6}\Z")


def frame(command):
    """World-space bounding envelope of the existing renderer's frame.

    The native compiler has already resolved parent transforms. Use the SVG
    transform order (translate, rotate, skewX, skewY, scale); no effect extents.
    """
    b, t = command["bounds"], command["transform"]
    angle = radians(t["rotation"])
    cx, sx = cos(angle), sin(angle)
    kx, ky = tan(radians(t.get("skew_x", 0))), tan(radians(t.get("skew_y", 0)))
    corners = []
    for x, y in ((0, 0), (b["width"], 0), (0, b["height"]), (b["width"], b["height"])):
        x, y = x * t["scale_x"], y * t["scale_y"]
        y += ky * x
        x += kx * y
        corners.append((b["x"] + cx*x - sx*y, b["y"] + sx*x + cx*y))
    return (min(x for x, _ in corners), min(y for _, y in corners),
            max(x for x, _ in corners), max(y for _, y in corners))


def intersection(a, b):
    return max(0, min(a[2], b[2])-max(a[0], b[0])) * max(0, min(a[3], b[3])-max(a[1], b[1]))


def area(b):
    return (b[2]-b[0])*(b[3]-b[1])


def contrast_ratio(foreground, background):
    """WCAG relative luminance ratio for opaque sRGB hex colors only."""
    def luminance(color):
        channels = [int(color[i:i+2], 16)/255 for i in (1, 3, 5)]
        linear = [v/12.92 if v <= .04045 else ((v+.055)/1.055)**2.4 for v in channels]
        return sum(a*b for a, b in zip(linear, (.2126, .7152, .0722)))
    if not all(isinstance(c, str) and HEX.fullmatch(c) for c in (foreground, background)):
        return None
    a, b = sorted((luminance(foreground), luminance(background)))
    return (b+.05)/(a+.05)


def _plain_text(command):
    return command["kind"] == "text" and any(
        run["text"].strip() for p in command["payload"].get("paragraphs", ()) for run in p["runs"])


def _contrast(command, background):
    # Only uniform, opaque plain text on a solid slide. Rich run styling,
    # links, compositing, auto-fit and textured/embedded backgrounds need
    # renderer-based review; do not infer a passing ratio.
    style = command["style"]
    if set(background) != {"fill"} or style.get("opacity", 1) != 1:
        return None
    if any(style.get(k) for k in ("fill_paint", "shadow", "glow", "reflection", "blur", "blend", "fill")):
        return None
    if any(p.get("style") or any(r.get("style") for r in p["runs"])
           for p in command["payload"].get("paragraphs", ())):
        return None
    return contrast_ratio(style.get("color"), background["fill"])


def scene_findings(scene, slide, selected=None):
    """Yield (object ID, message) for visible authored objects in scope.

    Other visible objects and master art remain context for a selection.
    Deliberate overlaps are possible, especially with animations. No automatic
    move is issued. Ignore decorative and connector frames for layout advice.
    """
    commands = scene["commands"]
    by_id = {e["id"]: e for e in slide["elements"]}
    boxes = [(c, frame(c)) for c in commands]
    tracked = {t["target_id"] for t in slide["timeline"]["tracks"]}
    tracked.update(t["morph"]["to"] for t in slide["timeline"]["tracks"] if t.get("morph"))
    width, height = scene["canvas"]["width"], scene["canvas"]["height"]
    for i, (c, b) in enumerate(boxes):
        eid = c["id"]
        e = by_id.get(eid)
        if e is None or (selected is not None and eid not in selected):
            continue
        if c["kind"] in {"connector", "group"} or c["accessibility"]["role"] == "decorative":
            continue
        if eid not in tracked and e.get("parent_id") not in tracked:
            if b[0] < -EPSILON or b[1] < -EPSILON or b[2] > width+EPSILON or b[3] > height+EPSILON:
                yield eid, "Layout: authored frame extends outside the slide. Review intentional bleed or clipping."
        if not _plain_text(c):
            continue
        for other, ob in boxes:
            if other["id"] == eid or not _plain_text(other) or other.get("master"):
                continue
            if selected is None and other["id"] < eid:
                continue
            if selected is not None and other["id"] in selected and other["id"] < eid:
                continue
            if (eid in tracked or other["id"] in tracked or e.get("parent_id") in tracked
                    or by_id.get(other["id"], {}).get("parent_id") in tracked):
                continue
            smaller = min(area(b), area(ob))
            if smaller > EPSILON and intersection(b, ob)/smaller >= .1:
                yield eid, f"Layout: text frames overlap ({other.get('name') or other['id']}). Check whether this is intentional."
        # Any intersecting frame can affect the real background, even master
        # art. Do not claim a contrast measurement in that case.
        if eid in tracked or e.get("parent_id") in tracked or any(
                j != i and intersection(b, ob) > EPSILON for j, (_, ob) in enumerate(boxes)):
            continue
        ratio = _contrast(c, scene["background"])
        if ratio is not None and ratio < 3:
            yield eid, f"Design: solid text/background contrast is {ratio:.2f}:1, below even the WCAG large-text benchmark (3:1). Review colors."
        elif ratio is not None and ratio < 4.5:
            yield eid, f"Design: solid text/background contrast is {ratio:.2f}:1; review against the WCAG normal-text benchmark (4.5:1)."


def chart_findings(payload):
    """Advice on the existing snapshot, without coercion or recalculation."""
    kind = payload.get("chart_type", "column")
    series = payload["series"]
    units = {s.get("unit") for s in series if isinstance(s.get("unit"), str) and s["unit"]}
    if len(units) > 1:
        yield "Data: series use different declared units. Check that the common scale or grouping is meaningful."
    if kind in {"column", "bar"} and payload.get("axes", {}).get("y_min", 0) > 0:
        yield "Data: positive axis minimum on a bar/column chart can exaggerate differences; review the baseline."
    if kind in {"pie", "donut"} and len(series) > 1:
        yield "Data: pie/donut rendering uses the first series; review the additional series or choose a comparison chart."
    categories = payload.get("categories", [])
    if kind != "scatter" and categories:
        if len(set(categories)) < len(categories):
            yield "Data: repeated category labels may make values ambiguous."
        if any(len(s.get("values", [])) != len(categories) for s in series):
            yield "Data: category and value counts differ. Inspect the chart's table before presenting."


def animation_findings(slide, selected=None):
    """Compare replacement intervals using the authoritative auto-preview plan."""
    from src.utils.presentation_formats.spt_timeline import preview_plan

    timeline = slide["timeline"]
    starts, _, _ = preview_plan(timeline)
    intervals = defaultdict(list)
    for t in timeline["tracks"]:
        if t["id"] not in starts or t.get("composition", "replace") != "replace":
            continue
        if selected is not None and t["target_id"] not in selected:
            continue
        start = starts[t["id"]]
        end = start + t.get("duration", 1) * t.get("repeat", 1)
        if end > start:
            intervals[t["target_id"], t["property"]].append((start, end))
    for (eid, prop), spans in intervals.items():
        end = -1
        for start, stop in sorted(spans):
            if start < end - EPSILON:
                yield eid, f"Animation: overlapping replacement intervals for {prop} in the automatic preview. Check cue timing."
                break
            end = max(end, stop)
