"""Smart Animation: conflict checks and sequencing proposals on the native timeline. No second scheduler."""
from __future__ import annotations

from collections import defaultdict
from statistics import median

from src.utils.presentation_formats.spt_effects import EFFECTS, ENTRANCE
from src.utils.presentation_formats.spt_timeline import preview_plan

from ..context import thaw
from ..proposals import Change, Draft, Finding

EPSILON = 0.01
STAGGER = 0.15
LONG_SHOW = 30.0
MAX_STEPS = 40


def _name(e):
    return e["name"] or e["kind"]


def _ordered(slide, elements):
    rank = {eid: n for n, eid in enumerate(slide["reading_order"])}
    return sorted(elements, key=lambda e: (rank.get(e["id"], len(rank)), e["bounds"]["y"], e["bounds"]["x"], e["id"]))


def findings_for(slide, scope_ids):
    out = []
    sid = slide["id"]
    timeline = thaw(slide["timeline"])
    if not timeline["tracks"]:
        return out
    elements = {e["id"]: e for e in slide["elements"]}
    starts, clicks, length = preview_plan(timeline)
    intervals = defaultdict(list)
    for t in timeline["tracks"]:
        eid = t["target_id"]
        if scope_ids and eid not in scope_ids:
            continue
        e = elements.get(eid)
        if t.get("muted"):
            out.append(Finding("info", "animation.muted", f"A {t['property'].replace('_', ' ')} effect on {_name(e)} is muted and will not play.", "rule", sid, eid))
            continue
        if e is not None and not e["visible"]:
            out.append(Finding("warning", "animation.hidden-target", f"{_name(e)} is hidden but still has an animation.", "rule", sid, eid))
        if t["repeat"] > 1 and t["duration"] == 0:
            out.append(Finding("violation", "animation.zero-repeat", f"An effect on {_name(e)} repeats {t['repeat']} times with no duration.", "rule", sid, eid))
        elif t["duration"] * t["repeat"] > 120:
            out.append(Finding("warning", "animation.long-loop", f"An effect on {_name(e)} runs for {t['duration'] * t['repeat']:.0f} seconds. An automatic show waits for it.", "measured", sid, eid))
        if t.get("composition", "replace") == "replace" and t["id"] in starts:
            begin = starts[t["id"]]
            intervals[eid, t["property"]].append((begin, begin + t["duration"] * t["repeat"]))
        if t["property"] in ("shift_x", "shift_y", "path_x", "path_y") and any(abs(k["value"]) > 3 for k in t["keyframes"]):
            out.append(Finding("warning", "animation.far-path", f"{_name(e)} travels more than three slide widths or heights. Check the path.", "heuristic", sid, eid))
    for (eid, prop), spans in intervals.items():
        end = -1.0
        for begin, stop in sorted(spans):
            if begin < end - EPSILON:
                out.append(Finding("warning", "animation.conflict", f"Two effects change the {prop.replace('_', ' ')} of {_name(elements.get(eid))} at the same time in the automatic preview.", "measured", sid, eid))
                break
            end = max(end, stop)
    if length > LONG_SHOW:
        out.append(Finding("suggestion", "animation.long-slide", f"Played automatically, the animation on slide {slide['number']} takes {length:.0f} seconds.", "measured", sid))
    return out


def _effect(sid, eid, trigger, delay=0.0, name="fade-in", duration=0.5):
    return {"op": "add_effect", "slide_id": sid, "element_id": eid, "effect": name, "trigger": trigger, "duration": duration, "delay": delay}


def _process_order(slide, candidates):
    """Objects joined by connectors, in flow order, each followed by the connector that leads to it. None if not a simple flow."""
    by_id = {e["id"]: e for e in candidates}
    after, incoming, via = defaultdict(list), defaultdict(int), {}
    for e in slide["elements"]:
        if e["kind"] != "connector":
            continue
        a, b = e["payload"]["start"].get("element_id"), e["payload"]["end"].get("element_id")
        if a in by_id and b in by_id and a != b:
            after[a].append(b)
            incoming[b] += 1
            via[a, b] = e
    nodes = {n for pair in via for n in pair}
    if len(nodes) < 2:
        return None
    rank = {e["id"]: n for n, e in enumerate(_ordered(slide, [by_id[n] for n in nodes]))}
    ready = sorted((n for n in nodes if not incoming[n]), key=rank.get)
    order = []
    remaining = dict(incoming)
    while ready:
        node = ready.pop(0)
        order.append(node)
        for nxt in after[node]:
            remaining[nxt] -= 1
            if not remaining[nxt]:
                ready.append(nxt)
                ready.sort(key=rank.get)
    if len(order) != len(nodes):
        return None                                  # a cycle has no first step; leave it to the author
    steps, shown = [], set()
    for node in order:
        leading = [edge for (a, b), edge in via.items() if b == node and a in shown and not edge["locked"]]
        steps.append((by_id[node], leading))
        shown.add(node)
    return steps


def analyze(doc, ctx, params):
    draft = Draft(limitations=[
        "New effects use the presentation's existing effects and timeline. With reduced motion on, they appear at once.",
        "Conflicts are detected on the automatic preview schedule. In a live show, click timing is the presenter's.",
    ])
    scope_ids = ctx.scope.element_ids
    for slide in ctx.slides:
        sid, number = slide["id"], slide["number"]
        draft.findings += findings_for(slide, scope_ids)
        timeline = thaw(slide["timeline"])
        animated = {t["target_id"] for t in timeline["tracks"]} | {t["morph"]["to"] for t in timeline["tracks"] if t.get("morph")}
        free = [thaw(e) for e in ctx.targets(slide)
                if e["visible"] and not e["locked"] and e["id"] not in animated and e["parent_id"] is None
                and e["kind"] not in ("group",) and e["accessibility"]["role"] != "decorative"]
        content = [e for e in _ordered(slide, free) if e["kind"] != "connector" and e["accessibility"]["role"] != "title"
                   and (e.get("placeholder") or {}).get("role") != "title"]
        group = f"animation:{sid}"
        if 2 <= len(content) <= MAX_STEPS:
            draft.changes.append(Change(f"Slide {number}: reveal {len(content)} objects one click at a time",
                [_effect(sid, e["id"], "on-click") for e in content],
                "Fade in, in reading order: " + " → ".join(_name(e) for e in content[:8]) + ("…" if len(content) > 8 else "") + ".", group=group, slide_id=sid))
            draft.changes.append(Change(f"Slide {number}: bring {len(content)} objects in together, slightly staggered",
                [_effect(sid, e["id"], "on-click" if n == 0 else "with-previous", round(n * STAGGER, 2)) for n, e in enumerate(content)],
                f"One click. Each object starts {STAGGER:g} s after the one before it.", group=group, slide_id=sid))
        steps = _process_order(slide, free)
        if steps and len(steps) <= MAX_STEPS:
            ops = []
            for element, leading in steps:
                for n, edge in enumerate(leading):
                    if edge["id"] not in animated and (not scope_ids or edge["id"] in scope_ids):
                        ops.append(_effect(sid, edge["id"], "on-click" if n == 0 else "with-previous"))
                first = not ops or not any(edge["id"] not in animated and (not scope_ids or edge["id"] in scope_ids) for edge in leading)
                ops.append(_effect(sid, element["id"], "on-click" if first else "after-previous", duration=0.4))
            draft.changes.append(Change(f"Slide {number}: play the diagram as a process", ops,
                "Each step appears with the connector that leads to it: " + " → ".join(_name(e) for e, _ in steps[:8]) + ".", group=group, slide_id=sid))
        locked = {e["id"] for e in slide["elements"] if e["locked"]}
        entrances = [t for t in timeline["tracks"] if EFFECTS.get(t.get("effect"), (None, None))[1] == ENTRANCE
                     and t["target_id"] not in locked and (not scope_ids or t["target_id"] in scope_ids) and t["duration"] > 0]
        durations = sorted({t["duration"] for t in entrances})
        if len(durations) > 1:
            target = round(median(t["duration"] for t in entrances), 2)
            ids = {t["id"] for t in entrances}
            tracks = [{**t, "duration": target} if t["id"] in ids else t for t in timeline["tracks"]]
            draft.changes.append(Change(f"Slide {number}: give the entrance effects one duration ({target:g} s)",
                [{"op": "set_animation_sequence", "slide_id": sid, "tracks": tracks}],
                f"They currently take between {durations[0]:g} s and {durations[-1]:g} s. Order, triggers, delays and easing stay as they are.", slide_id=sid))
        if params.get("emphasize"):
            e = next((thaw(x) for x in ctx.targets(slide) if x["id"] == params["emphasize"] and not x["locked"]), None)
            if e:
                draft.changes.append(Change(f"Slide {number}: emphasise {_name(e)}", [_effect(sid, e["id"], "on-click", name="pulse", duration=0.8)],
                                            "A single pulse on the next click, after the existing effects.", slide_id=sid))
    return draft
