"""Smart Layout: constraint-aware analysis and a small set of bounded, explainable rearrangements.

Geometry comes from the native compiler (world transforms included); nothing here re-implements it. Arrangements only
move or resize unlocked, visible, top-level objects whose animation stays correct when they move. Every alternative is
checked against the same hard constraints after it is computed and is dropped, with a reason, if it breaks one.

The score is a documented heuristic for ranking alternatives. It is not a measure of design quality and no result is
claimed to be optimal.
"""
from __future__ import annotations

import time
from itertools import combinations
from statistics import median

from ..context import thaw
from ..proposals import Change, Draft, Finding

WEIGHTS = {"overlap": 6.0, "margin": 4.0, "alignment": 1.0, "spacing": 1.0, "disruption": 0.6}
NEAR = 8.0              # edges closer than this (pt), but not equal, look like a missed alignment
SAME = 0.5              # closer than this is equal
DEFAULT_MARGIN = 0.04   # of the shorter canvas side, only when the deck defines no margins
MIN_SIZE = 12.0
MAX_ITEMS = 60
BUDGET_SECONDS = 0.6    # per slide, for all alternatives together
MAX_PASSES = 120
BACKGROUND_SHARE = 0.85
ABSOLUTE = {"x", "y", "geometry", "morph"}
SIZE_TRACKS = {"width", "height", "scale_x", "scale_y"}


class Box:
    __slots__ = ("x", "y", "w", "h")

    def __init__(self, x, y, w, h):
        self.x, self.y, self.w, self.h = x, y, w, h

    @classmethod
    def of(cls, bounds):
        return cls(bounds["x"], bounds["y"], bounds["width"], bounds["height"])

    @property
    def r(self): return self.x + self.w

    @property
    def b(self): return self.y + self.h

    def copy(self): return Box(self.x, self.y, self.w, self.h)

    def cut(self, o):
        return max(0.0, min(self.r, o.r) - max(self.x, o.x)) * max(0.0, min(self.b, o.b) - max(self.y, o.y))

    def holds(self, o):
        return self.x <= o.x + SAME and self.y <= o.y + SAME and self.r >= o.r - SAME and self.b >= o.b - SAME


class Item:
    """One top-level object as the optimizer sees it: its world envelope, and why it may not move, if it may not."""

    def __init__(self, element, envelope, fixed, resizable):
        self.element, self.id = element, element["id"]
        self.name = element["name"] or element["kind"]
        self.box = envelope
        self.base = Box.of(element["bounds"])
        self.fixed, self.resizable = fixed, resizable
        self.text = element["kind"] == "text" or (element["kind"] == "shape" and "paragraphs" in element["payload"])


def _words(element):
    return "\n".join("".join(r["text"] for r in p["runs"]) for p in element["payload"].get("paragraphs", ()))


def items_of(doc, ctx, slide, exceptions=()):
    from applications.spt.smart_review import frame
    scene = doc.compile_slide(slide["id"], authored=True)
    world = {c["id"]: frame(c) for c in scene["commands"]}
    tracks = {}
    for track in slide["timeline"]["tracks"]:
        tracks.setdefault(track["target_id"], []).append(track)
        if track.get("morph"):
            tracks.setdefault(track["morph"]["to"], []).append(track)
    selected = ctx.scope.element_ids
    width, height = ctx.canvas["width"], ctx.canvas["height"]
    out = []
    for element in slide["elements"]:
        e = thaw(element)
        if not e["visible"] or e["parent_id"] is not None or e["kind"] in ("connector", "group") or e["id"] not in world:
            continue
        x0, y0, x1, y1 = world[e["id"]]
        box = Box(x0, y0, x1 - x0, y1 - y0)
        decorative = e["accessibility"]["role"] == "decorative" and not _words(e).strip()
        if (decorative and box.w * box.h >= BACKGROUND_SHARE * width * height) or e["id"] in exceptions:
            continue
        own = tracks.get(e["id"], [])
        fixed = None
        if e["locked"]:
            fixed = "it is locked"
        elif selected and e["id"] not in selected:
            fixed = "it is not selected"
        elif e.get("placeholder"):
            fixed = "its position comes from the template"
        elif any(t["property"] in ABSOLUTE and not t.get("relative") for t in own):
            fixed = "its animation uses positions on the slide, which moving it would break"
        elif decorative:
            fixed = "it is decoration"
        out.append(Item(e, box, fixed, not fixed and not any(t["property"] in SIZE_TRACKS for t in own)
                        and e["transform"]["rotation"] == 0 and e["style"].get("text_fit") != "scale"))
    return out


def safe_area(ctx):
    width, height = ctx.canvas["width"], ctx.canvas["height"]
    m = ctx.extensions["margins"]
    if m:
        return Box(m["left"], m["top"], width - m["left"] - m["right"], height - m["top"] - m["bottom"]), True
    pad = DEFAULT_MARGIN * min(width, height)
    return Box(pad, pad, width - 2 * pad, height - 2 * pad), False


def _collides(a, b):
    """Overlap that is probably unintended. A box fully inside another reads as a card or backdrop and is allowed."""
    area = a.cut(b)
    if area <= 4:
        return 0.0
    if a.holds(b) or b.holds(a):
        return 0.0
    return area


def penalty(items, boxes, safe, canvas_area):
    total = {key: 0.0 for key in WEIGHTS}
    for a, b in combinations(range(len(items)), 2):
        if items[a].fixed and items[b].fixed:
            continue
        total["overlap"] += _collides(boxes[a], boxes[b]) / canvas_area * 10
        for p, q in ((boxes[a].x, boxes[b].x), (boxes[a].y, boxes[b].y)):
            if SAME < abs(p - q) <= NEAR:
                total["alignment"] += 0.05
    diagonal = (safe.w ** 2 + safe.h ** 2) ** 0.5
    for item, box in zip(items, boxes):
        if item.fixed:
            continue
        out = max(0, safe.x - box.x) + max(0, safe.y - box.y) + max(0, box.r - safe.r) + max(0, box.b - safe.b)
        total["margin"] += out / diagonal
        total["disruption"] += (abs(box.x - item.box.x) + abs(box.y - item.box.y)
                                + abs(box.w - item.box.w) + abs(box.h - item.box.h)) / diagonal / max(1, len(items))
    for axis, cross, size in (("x", "y", "w"), ("y", "x", "h")):
        for row in _bands(boxes, cross):
            if len(row) >= 3:
                ordered = sorted(row, key=lambda i: getattr(boxes[i], axis))
                gaps = [getattr(boxes[n], axis) - getattr(boxes[p], axis) - getattr(boxes[p], size) for p, n in zip(ordered, ordered[1:])]
                total["spacing"] += (max(gaps) - min(gaps)) / diagonal
    parts = {key: round(value * WEIGHTS[key], 4) for key, value in total.items()}
    return round(sum(parts.values()), 4), parts


def _bands(boxes, axis):
    """Groups of box indexes whose extents on ``axis`` overlap by more than half of the smaller one."""
    size = "h" if axis == "y" else "w"
    bands = []
    for i in sorted(range(len(boxes)), key=lambda k: (getattr(boxes[k], axis), k)):
        for band in bands:
            j = band[0]
            lo = max(getattr(boxes[i], axis), getattr(boxes[j], axis))
            hi = min(getattr(boxes[i], axis) + getattr(boxes[i], size), getattr(boxes[j], axis) + getattr(boxes[j], size))
            if hi - lo > 0.5 * min(getattr(boxes[i], size), getattr(boxes[j], size)):
                band.append(i)
                break
        else:
            bands.append([i])
    return bands


# --------------------------------------------------------------------------------------------------------- alternatives
def align(items, boxes, safe, deadline):
    out = [b.copy() for b in boxes]
    for axis in ("x", "y"):
        order = sorted(range(len(out)), key=lambda i: (getattr(out[i], axis), i))
        cluster = []
        for i in [*order, None]:
            if i is not None and (not cluster or getattr(out[i], axis) - getattr(out[cluster[-1]], axis) <= NEAR):
                cluster.append(i)
                continue
            if len(cluster) > 1:
                anchors = [k for k in cluster if items[k].fixed] or cluster
                target = median(sorted(getattr(out[k], axis) for k in anchors))
                for k in cluster:
                    if not items[k].fixed:
                        setattr(out[k], axis, target)
            cluster = [i] if i is not None else []
    return out


def distribute(items, boxes, safe, deadline):
    out = [b.copy() for b in boxes]
    for axis, cross, size in (("x", "y", "w"), ("y", "x", "h")):
        for band in _bands(out, cross):
            if len(band) < 3:
                continue
            ordered = sorted(band, key=lambda i: (getattr(out[i], axis), i))
            inner = ordered[1:-1]
            if any(items[i].fixed for i in inner):
                continue
            first, last = out[ordered[0]], out[ordered[-1]]
            free = getattr(last, axis) - (getattr(first, axis) + getattr(first, size)) - sum(getattr(out[i], size) for i in inner)
            if free < 0:
                continue
            gap, cursor = free / (len(inner) + 1), getattr(first, axis) + getattr(first, size)
            for i in inner:
                cursor += gap
                setattr(out[i], axis, cursor)
                cursor += getattr(out[i], size)
    return out


def inside(items, boxes, safe, deadline):
    out = [b.copy() for b in boxes]
    for item, box in zip(items, out):
        if item.fixed or box.w > safe.w + SAME or box.h > safe.h + SAME:
            continue
        box.x = min(max(box.x, safe.x), safe.r - box.w)
        box.y = min(max(box.y, safe.y), safe.b - box.h)
    return out


def separate(items, boxes, safe, deadline):
    out = inside(items, boxes, safe, deadline)
    gap = 6.0
    for _ in range(MAX_PASSES):
        if time.monotonic() > deadline:
            break
        worst = None
        for a, b in combinations(range(len(out)), 2):
            area = _collides(out[a], out[b])
            if area and not (items[a].fixed and items[b].fixed) and (worst is None or area > worst[0]):
                worst = (area, a, b)
        if worst is None:
            break
        _, a, b = worst
        mover, anchor = (b, a) if not items[b].fixed else (a, b)
        m, f = out[mover], out[anchor]
        moves = [(f.r + gap - m.x, 0), (f.x - gap - m.r, 0), (0, f.b + gap - m.y), (0, f.y - gap - m.b)]
        legal = [(dx, dy) for dx, dy in moves
                 if m.x + dx >= safe.x - SAME and m.r + dx <= safe.r + SAME and m.y + dy >= safe.y - SAME and m.b + dy <= safe.b + SAME]
        if not legal:
            break
        def cost(move):
            trial = Box(m.x + move[0], m.y + move[1], m.w, m.h)
            return (sum(_collides(trial, o) for k, o in enumerate(out) if k != mover), abs(move[0]) + abs(move[1]), move)
        dx, dy = min(legal, key=cost)
        m.x += dx
        m.y += dy
    return out


def grid(items, boxes, safe, deadline):
    movable = [i for i, item in enumerate(items) if not item.fixed]
    if len(movable) < 2 or any(not items[i].resizable for i in movable):
        return None
    top = safe.y
    for i, item in enumerate(items):
        if item.fixed and boxes[i].y < safe.y + safe.h * 0.35:
            top = max(top, boxes[i].b + 12)
    columns = 2 if len(movable) <= 4 else 3
    rows = -(-len(movable) // columns)
    gap = 16.0
    cw, ch = (safe.w - gap * (columns - 1)) / columns, (safe.b - top - gap * (rows - 1)) / rows
    if cw < MIN_SIZE * 3 or ch < MIN_SIZE * 3:
        return None
    out = [b.copy() for b in boxes]
    ordered = sorted(movable, key=lambda i: (round(boxes[i].y / 40), boxes[i].x, i))
    for n, i in enumerate(ordered):
        box = out[i]
        x, y = safe.x + (n % columns) * (cw + gap), top + (n // columns) * (ch + gap)
        if items[i].text:
            box.x, box.y, box.w, box.h = x, y, cw, ch
        else:                                   # pictures, charts and shapes keep their aspect ratio
            scale = min(cw / box.w, ch / box.h, 1.5)
            box.w, box.h = box.w * scale, box.h * scale
            box.x, box.y = x + (cw - box.w) / 2, y + (ch - box.h) / 2
    return out


ALTERNATIVES = (
    ("align", "Line up edges that nearly align", align),
    ("distribute", "Even out the gaps in rows and columns", distribute),
    ("inside", "Move objects inside the margins", inside),
    ("separate", "Separate overlapping objects", separate),
    ("grid", "Arrange as a grid", grid),
)


def hard_violations(items, boxes, canvas):
    """Why this arrangement may not be offered. Empty means every hard constraint holds."""
    out = []
    for item, box in zip(items, boxes):
        same = all(abs(getattr(box, k) - getattr(item.box, k)) < 0.01 for k in Box.__slots__)
        if same:
            continue
        if item.fixed:
            out.append(f"{item.name} would move, but {item.fixed}")
        elif box.w < MIN_SIZE or box.h < MIN_SIZE:
            out.append(f"{item.name} would become smaller than {MIN_SIZE:g} pt")
        elif (abs(box.w - item.box.w) > 0.01 or abs(box.h - item.box.h) > 0.01) and not item.resizable:
            out.append(f"{item.name} cannot be resized safely")
        elif not item.text and abs(box.w * item.box.h - box.h * item.box.w) > 0.01 * item.box.w * item.box.h:
            out.append(f"{item.name} would lose its aspect ratio")
        elif box.x < -SAME or box.y < -SAME or box.r > canvas["width"] + SAME or box.b > canvas["height"] + SAME:
            out.append(f"{item.name} would leave the slide")
    return out


def _operations(items, boxes):
    ops = []
    for item, box in zip(items, boxes):
        dx, dy, dw, dh = box.x - item.box.x, box.y - item.box.y, box.w - item.box.w, box.h - item.box.h
        if max(map(abs, (dx, dy, dw, dh))) < 0.01:
            continue
        ops.append({"op": "update_element", "element_id": item.id, "updates": {"bounds": {
            "x": round(item.base.x + dx, 3), "y": round(item.base.y + dy, 3),
            "width": round(item.base.w + dw, 3), "height": round(item.base.h + dh, 3)}}})
    return ops


# ------------------------------------------------------------------------------------------------------------- findings
def text_fit(element, resolved):
    """``(needed_height, basis)`` for a text box, or None when it cannot be estimated."""
    paragraphs = element["payload"].get("paragraphs") or ()
    if not paragraphs or not _words(element).strip():
        return None
    style = resolved
    pad = float(style.get("padding", 0) or 0)
    width = element["bounds"]["width"] - 2 * pad
    if width <= 0:
        return None
    measure, basis = None, "heuristic"
    try:
        from src.utils.presentation_formats import spt_glyphs as G
        face = (str(style.get("font_family", "")), 400, False)
        font, _ = G._font(*face)
        units = font["head"].unitsPerEm

        def measure(text, size):
            return sum(a for _, a, _, _ in G._shape(face, text, 0)) * size / units
        measure("x", 10)
        basis = "font metrics"
    except Exception:          # noqa: BLE001 - no usable font file here; fall back to a labelled estimate
        def measure(text, size):
            return len(text) * size * 0.5
    height = 0.0
    for paragraph in paragraphs:
        base = {**style, **paragraph.get("style", {})}
        size = max([float({**base, **r.get("style", {})}.get("font_size", 24)) for r in paragraph["runs"]] or [float(base.get("font_size", 24))])
        line_height = size * float(base.get("line_spacing", 1.15))
        text = "".join(r["text"] for r in paragraph["runs"])
        for hard in text.split("\n"):
            lines, used = 1, 0.0
            space = measure(" ", size)
            for word in hard[:4000].split():
                w = measure(word, size)
                if used and used + space + w > width:
                    lines += max(1, int(w // width) + 1)
                    used = w % width
                else:
                    used += (space if used else 0) + w
            height += lines * line_height
    return height + 2 * pad, basis


def findings_for(doc, ctx, slide, items, safe, has_margins):
    out = []
    sid = slide["id"]
    width, height = ctx.canvas["width"], ctx.canvas["height"]
    animated = {t["target_id"] for t in slide["timeline"]["tracks"]}
    resolved = {c["id"]: c["style"] for c in doc.compile_slide(sid, authored=True)["commands"]}
    for item in items:
        b = item.box
        if ctx.scope.element_ids and item.id not in ctx.scope.element_ids:
            continue
        outside = b.r <= 0 or b.b <= 0 or b.x >= width or b.y >= height
        if outside and item.id in animated:
            out.append(Finding("info", "layout.offstage", f"{item.name} starts off the slide and is animated; that looks intentional.", "rule", sid, item.id))
        elif outside:
            out.append(Finding("violation", "layout.off-canvas", f"{item.name} is completely off the slide.", "measured", sid, item.id))
        elif (b.x < -SAME or b.y < -SAME or b.r > width + SAME or b.b > height + SAME):
            out.append(Finding("warning", "layout.clipped", f"{item.name} extends past the edge of the slide and will be clipped unless that is a deliberate bleed.", "measured", sid, item.id))
        elif not item.fixed and not safe.holds(b):
            out.append(Finding("warning" if has_margins else "suggestion", "layout.margin",
                               f"{item.name} reaches outside the {'slide margins' if has_margins else 'default 4% safe area'}.", "measured" if has_margins else "heuristic", sid, item.id))
        if item.text and item.element["style"].get("text_fit") not in ("auto", "scale", "grow"):
            fit = text_fit(item.element, resolved.get(item.id, item.element["style"]))
            if fit and fit[0] > item.base.h * 1.08 + 2:
                out.append(Finding("warning", "layout.text-overflow", f"The text in {item.name} needs about {fit[0]:.0f} pt of height; its box is {item.base.h:.0f} pt.",
                                   fit[1], sid, item.id, {"needed": round(fit[0], 1), "height": round(item.base.h, 1)}))
    for a, b in combinations(items, 2):
        if ctx.scope.element_ids and not {a.id, b.id} & ctx.scope.element_ids:
            continue
        if _collides(a.box, b.box) > 0.05 * min(a.box.w * a.box.h, b.box.w * b.box.h):
            both_text = a.text and b.text
            out.append(Finding("warning" if both_text else "suggestion", "layout.overlap", f"{a.name} and {b.name} overlap. Check that this is intended.", "heuristic", sid, a.id, {"other": b.id}))
        else:
            for axis, edge in (("x", "left edges"), ("y", "top edges")):
                delta = abs(getattr(a.box, axis) - getattr(b.box, axis))
                if SAME < delta <= NEAR and not (a.fixed and b.fixed):
                    out.append(Finding("suggestion", "layout.near-miss", f"The {edge} of {a.name} and {b.name} are {delta:.1f} pt apart.", "measured", sid, a.id, {"other": b.id}))
    visible = [i for i in items if not i.element["accessibility"]["role"] == "decorative"]
    if not ctx.scope.element_ids and len(visible) >= 2:
        used = sum(min(i.box.w * i.box.h, safe.w * safe.h) for i in visible) / (safe.w * safe.h)
        if used < 0.12:
            out.append(Finding("info", "layout.space", f"The objects cover about {used:.0%} of the usable area. That can be deliberate.", "heuristic", sid))
    return out


def analyze(doc, ctx, params):
    exceptions = set(params.get("exceptions") or ())
    protect = set(params.get("protect") or ())
    draft = Draft(limitations=[
        "Positions are compared as rectangular frames after rotation. Shadows, glows and irregular outlines are not measured.",
        "Alternatives are ranked by a fixed heuristic score. None is claimed to be the best possible layout.",
        "Grouped objects and connectors are not moved directly; connectors follow the objects they join.",
    ], evidence=[{"kind": "score-weights", "weights": WEIGHTS}])
    for slide in ctx.slides:
        items = items_of(doc, ctx, slide, exceptions)
        for item in items:
            if item.id in protect and not item.fixed:
                item.fixed, item.resizable = "you protected it", False
        safe, has_margins = safe_area(ctx)
        if not has_margins and not draft.assumptions:
            draft.assumptions.append("This deck has no margins set, so a safe area of 4% of the slide is assumed.")
        draft.findings += findings_for(doc, ctx, slide, items, safe, has_margins)
        if len(items) > MAX_ITEMS:
            draft.findings.append(Finding("info", "layout.too-many", f"Slide {slide['number']} has more than {MAX_ITEMS} objects, so no arrangements were computed for it.", "rule", slide["id"]))
            continue
        for item in items:
            if not item.fixed and (item.box.w > safe.w + SAME or item.box.h > safe.h + SAME) and not safe.holds(item.box):
                draft.findings.append(Finding("info", "layout.infeasible", f"{item.name} is larger than the usable area, so it cannot be moved inside the margins without resizing it. No constraint was relaxed.", "measured", slide["id"], item.id))
        start = [i.box for i in items]
        area = ctx.canvas["width"] * ctx.canvas["height"]
        before, before_parts = penalty(items, start, safe, area)
        deadline = time.monotonic() + BUDGET_SECONDS
        seen = set()
        for key, title, fn in ALTERNATIVES:
            if time.monotonic() > deadline:
                draft.findings.append(Finding("info", "layout.budget", f"Slide {slide['number']}: the time budget ended before every arrangement was tried.", "rule", slide["id"]))
                break
            boxes = fn(items, start, safe, deadline)
            if boxes is None:
                continue
            operations = _operations(items, boxes)
            signature = repr(operations)
            if not operations or signature in seen:
                continue
            seen.add(signature)
            broken = hard_violations(items, boxes, ctx.canvas)
            if broken:
                draft.findings.append(Finding("info", "layout.rejected", f"Slide {slide['number']}: “{title}” was not offered because {broken[0]}.", "rule", slide["id"]))
                continue
            after, after_parts = penalty(items, boxes, safe, area)
            structural_before = before - before_parts["disruption"]
            if key != "grid" and after - after_parts["disruption"] >= structural_before - 1e-6:
                continue
            held = [i.name for i in items if i.fixed]
            detail = f"{len(operations)} object{'s' if len(operations) != 1 else ''} change. Heuristic score {before:.2f} → {after:.2f} (lower is tidier)."
            if held:
                detail += " Kept in place: " + ", ".join(held[:6]) + ("…" if len(held) > 6 else "") + "."
            draft.changes.append(Change(f"Slide {slide['number']}: {title}", operations, detail, group=f"layout:{slide['id']}", slide_id=slide["id"]))
    return draft


def consistency(doc, ctx, params):
    """Whole-deck: titles that sit somewhere else than the other titles on slides of the same layout."""
    draft = Draft(limitations=["Only title text boxes on slides that share a layout are compared."])
    families = {}
    for slide in ctx.slides:
        titles = [e for e in slide["elements"] if e["visible"] and e["kind"] == "text" and e["parent_id"] is None
                  and e["accessibility"]["role"] == "title"]
        if len(titles) == 1:
            families.setdefault(slide["layout_id"], []).append((slide, thaw(titles[0])))
    for members in families.values():
        if len(members) < 3:
            continue
        key = lambda e: (round(e["bounds"]["x"], 1), round(e["bounds"]["y"], 1))
        counts = {}
        for _, e in members:
            counts[key(e)] = counts.get(key(e), 0) + 1
        common, votes = max(counts.items(), key=lambda kv: (kv[1], -kv[0][0], -kv[0][1]))
        if votes * 2 <= len(members):
            draft.findings.append(Finding("info", "layout.no-majority", f"{len(members)} slides share a layout but their titles have no common position.", "measured"))
            continue
        for slide, e in members:
            if key(e) == common:
                continue
            message = f"The title on slide {slide['number']} is at {key(e)[0]:g}, {key(e)[1]:g} pt; {votes} slides with this layout have it at {common[0]:g}, {common[1]:g} pt."
            moving = any(t["target_id"] == e["id"] and t["property"] in ABSOLUTE and not t.get("relative") for t in slide["timeline"]["tracks"])
            if e["locked"] or moving:
                draft.findings.append(Finding("info", "layout.title-position", message + (" It is locked." if e["locked"] else " Its animation uses slide positions."), "measured", slide["id"], e["id"]))
                continue
            draft.findings.append(Finding("suggestion", "layout.title-position", message, "measured", slide["id"], e["id"]))
            draft.changes.append(Change(f"Slide {slide['number']}: move the title into line with the others",
                                        [{"op": "update_element", "element_id": e["id"], "updates": {"bounds": {**e["bounds"], "x": common[0], "y": common[1]}}}],
                                        message, slide_id=slide["id"]))
    return draft
