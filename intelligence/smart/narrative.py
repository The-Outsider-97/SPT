"""Smart Narrative: a structured brief, a source-mapped outline, a loss report, and deterministic deck review.

This is text structure, not language understanding. Outlines are built from the document's own headings and sentences;
nothing is summarized or generated. Checks that would need semantics (does the evidence support the claim?) are
reported as things to verify.
"""
from __future__ import annotations

import re
import unicodedata
from uuid import uuid4

from applications.spt.outline import slides_from_text

from ..context import thaw
from ..proposals import Change, Draft, Finding

DETAIL = ("brief", "standard", "detailed")
FIELDS = {"purpose": 500, "audience": 300, "language": 35}
WORDS_PER_MINUTE = 130
CONCLUSION = re.compile(r"^(?:conclusions?|summary|next steps|takeaways?|recommendations?|wrap[- ]?up|conclusies?|samenvatting|vervolgstappen)\b", re.I)
AGENDA = re.compile(r"^(?:agenda|contents|outline|overview|inhoud|overzicht)\b", re.I)
NUMBER = re.compile(r"(?<![\w.,])[-+−]?\d+(?:[.,  ]\d+)*(?:\s?(?:%|‰|°C|°F|€|\$|£|EUR|USD|GBP|kg|g|km|cm|mm|m|ms|s|h|GB|MB|kWh|kW|MW|W|V|Hz)(?!\w))?")
QUOTED = re.compile(r"[\"“]([^\"”]{3,400})[\"”]")


def brief_of(value):
    value = value if isinstance(value, dict) else {}
    out = {key: str(value.get(key) or "")[:limit] for key, limit in FIELDS.items()}
    minutes = value.get("duration_minutes")
    out["duration_minutes"] = minutes if type(minutes) in (int, float) and 0 < minutes <= 600 else None
    out["detail"] = value.get("detail") if value.get("detail") in DETAIL else "standard"
    return out


def numbers_in(text):
    return [re.sub(r"\s+", "", unicodedata.normalize("NFKC", m.group())).replace("−", "-") for m in NUMBER.finditer(text)]


def protected_differences(source, proposed):
    """What a rewording changed that it must not: numbers with their units, and quoted passages. Empty means none found."""
    out = []
    a, b = sorted(numbers_in(source)), sorted(numbers_in(proposed))
    if a != b:
        out.append(f"numbers or units changed: {', '.join(a) or 'none'} → {', '.join(b) or 'none'}")
    for quote in QUOTED.findall(source):
        if quote not in proposed:
            out.append(f"the quotation “{quote[:60]}” is no longer word for word")
    return out


def loss_report(text, suffix, *, partial=False, truncated=False):
    """What the extracted text shows signs of, that slides made from it will not reproduce as-is."""
    out = []
    def add(kind, count, message):
        if count:
            out.append({"kind": kind, "count": count, "message": message})
    add("table", len(re.findall(r"(?m)^\s*\|?(?:\s*:?-{3,}:?\s*\|)+", text)), "tables become lines of text; the original rows are kept in speaker notes")
    add("image", len(re.findall(r"!\[[^\]]*\]\([^)]*\)|<img\b", text)), "pictures are not imported")
    add("equation", len(re.findall(r"\$\$.+?\$\$|(?<!\$)\$[^$\n]+\$(?!\$)|\\begin\{equation\}", text, re.S)) if suffix in (".md", ".txt", ".html") else 0, "equations are imported as their source text, not typeset")
    add("code", len(re.findall(r"(?m)^\s*(?:```|~~~)", text)) // 2, "code blocks are kept in speaker notes")
    add("link", len(re.findall(r"(?<!!)\[[^\]]+\]\([^)]+\)", text)), "links become plain text; their addresses are kept in speaker notes")
    add("footnote", len(re.findall(r"(?m)^\[\^[^\]]+\]:", text)), "footnotes are imported as ordinary text")
    if partial:
        out.append({"kind": "partial", "count": 1, "message": "the Reader Agent recovered only part of this document"})
    if truncated:
        out.append({"kind": "truncated", "count": 1, "message": "the document needs more than 60 slides; the rest was not imported"})
    if suffix in (".pdf", ".docx"):
        out.append({"kind": "layout", "count": 1, "message": "only extracted text was available: pictures, scanned pages, embedded objects and page numbers cannot be checked"})
    return out


def _locate(text, title, after):
    """1-based line in the extracted text where ``title`` occurs, or None. Never a page number."""
    base = re.sub(r" \(\d+\)$", "", title).casefold()
    for number, line in enumerate(text.splitlines(), 1):
        if number > after and base and base in re.sub(r"[#*_`\[\]]", "", line).casefold():
            return number
    return None


def outline(text, suffix, name, brief):
    """``(planned slides, truncated)`` with a role, key message, source location and suggested speaking time per slide."""
    slides, truncated = slides_from_text(text, suffix, name)
    line = 0
    for index, slide in enumerate(slides):
        title = slide["title"]
        role = ("conclusion" if CONCLUSION.match(title) else "agenda" if AGENDA.match(title) else
                "section" if not slide["lines"] else "opening" if index == 0 else
                "evidence" if any(numbers_in(l) for l in slide["lines"]) else "content")
        found = _locate(text, title, line)
        if found:
            line = found - 1
        slide["role"] = role
        slide["key_message"] = slide["lines"][0].removeprefix("• ") if slide["lines"] else title
        slide["source"] = {"heading": re.sub(r" \(\d+\)$", "", title), "extracted_line": found}
    minutes = brief["duration_minutes"]
    if minutes and slides:
        weight = [max(8, sum(len(l.split()) for l in [*s["lines"], *s["notes"]])) for s in slides]
        for slide, w in zip(slides, weight):
            slide["seconds"] = round(minutes * 60 * w / sum(weight))
    return slides, truncated


def fidelity(text, slides):
    """Numbers in the source that appear nowhere in the planned slides or their notes."""
    kept = set(numbers_in("\n".join("\n".join([s["title"], *s["lines"], *s["notes"]]) for s in slides)))
    source = dict.fromkeys(numbers_in(text))
    missing = [n for n in source if n not in kept]
    return {"numbers_in_source": len(source), "numbers_missing": missing[:50], "missing_count": len(missing)}


def _paragraphs(e):
    return ["".join(r["text"] for r in p["runs"]) for p in e["payload"].get("paragraphs", ())]


def review(doc, ctx, params):
    brief = brief_of(params.get("brief"))
    draft = Draft(limitations=[
        "This review compares text, structure and numbers. It does not judge whether a claim is true or well argued.",
        "Word counts are compared with the time available only when the brief gives a duration.",
    ])
    deck_scope = ctx.scope.kind == "deck"
    linked_slides = set()
    sentences, skeletons = {}, {}
    total_words = 0
    visible = [s for s in ctx.slides if not s["hidden"]]
    for slide in ctx.slides:
        for e in slide["elements"]:
            action = e.get("action") or {}
            if action.get("slide_id"):
                linked_slides.add(action["slide_id"])
            elif action.get("kind") == "sequence":
                for steps in (action["steps"], action.get("else_steps", ())):
                    linked_slides.update(step["slide_id"] for step in steps if step["op"] == "navigate")
    for slide in visible:
        sid, number = slide["id"], slide["number"]
        texts = [thaw(e) for e in ctx.targets(slide) if e["visible"] and e["kind"] in ("text", "shape") and "paragraphs" in e["payload"]]
        words = 0
        has_number = False
        for e in texts:
            for line in _paragraphs(e):
                words += len(line.split())
                has_number = has_number or bool(numbers_in(line))
                for sentence in re.split(r"(?<=[.!?])\s+", line):
                    norm = " ".join(sentence.casefold().split())
                    if len(norm.split()) >= 6:
                        sentences.setdefault(norm, []).append((number, sid, e["id"], sentence))
                        nums = numbers_in(sentence)
                        if nums:
                            skeletons.setdefault(NUMBER.sub("#", norm), {}).setdefault(tuple(nums), (number, sid, e["id"], sentence))
            body = _paragraphs(e)
            long_text = sum(len(p.split()) for p in body)
            movable = (long_text > 70 and len(body) == 1 and "\n" not in body[0] and e["kind"] == "text" and not e["locked"]
                       and not any(p.get("style") or len(p["runs"]) != 1 or p["runs"][0].get("style") for p in e["payload"]["paragraphs"])
                       and not any(t["target_id"] == e["id"] for t in slide["timeline"]["tracks"]))
            parts = re.split(r"(?<=[.!?])\s+", body[0].strip(), maxsplit=1) if movable else []
            if len(parts) == 2:
                record = thaw(doc.slide_details(sid, include_elements=False))
                draft.changes.append(Change(f"Slide {number}: show the first sentence and move the full paragraph to the speaker notes",
                    [{"op": "set_text", "element_id": e["id"], "text": parts[0]},
                     {"op": "update_slide", "slide_id": sid, "updates": {"notes": [*record["notes"], body[0]]}}],
                    f"On the slide: “{parts[0][:160]}”. The {long_text}-word paragraph is kept word for word in the notes.", group=f"notes:{sid}", slide_id=sid))
            lines = "\n".join(body).split("\n")
            if (deck_scope and len(lines) >= 10 and all(p.strip() for p in lines) and e["kind"] == "text" and not e["locked"]
                    and len(texts) <= 2 and not slide["timeline"]["tracks"]
                    and not any(p.get("style") or len(p["runs"]) != 1 or p["runs"][0].get("style") for p in e["payload"]["paragraphs"])):
                half = (len(lines) + 1) // 2
                new_slide, new_text = str(uuid4()), str(uuid4())
                title = slide["title"][:225] + " (continued)"
                ops = [{"op": "set_text", "element_id": e["id"], "text": "\n".join(lines[:half])},
                       {"op": "add_slide", "slide_id": new_slide, "title": title, "index": number},
                       {"op": "insert_object", "slide_id": new_slide, "element_id": new_text, "kind": "text", "name": e["name"],
                        "bounds": e["bounds"], "text": lines[half], "style": e["style"]},
                       {"op": "set_text", "element_id": new_text, "text": "\n".join(lines[half:])}]
                draft.changes.append(Change(f"Slide {number}: split {len(lines)} lines over two slides", ops,
                                            f"The first {half} lines stay. The other {len(lines) - half} move, unchanged, to a new slide “{title}”.", slide_id=sid))
        total_words += words
        sources = slide["source_refs"]
        if has_number and not sources:
            draft.findings.append(Finding("review", "narrative.unsourced", f"Slide {number} states figures and has no source recorded. Check where they come from.", "rule", sid))
        if words > 120:
            draft.findings.append(Finding("suggestion", "narrative.dense", f"Slide {number} shows {words} words. That may be right for a handout and a lot for a talk.", "heuristic", sid))
        if not slide["title"].strip() or slide["title"].strip().casefold() in ("untitled slide", "title slide"):
            draft.findings.append(Finding("suggestion", "narrative.title", f"Slide {number} has no descriptive title.", "rule", sid))
    for places in sentences.values():
        slides_hit = sorted({p[0] for p in places})
        if len(slides_hit) > 1:
            n, sid, eid, sentence = places[1]
            draft.findings.append(Finding("suggestion", "narrative.duplicate", f"The same sentence appears on slides {', '.join(map(str, slides_hit))}: “{sentence[:120]}”", "measured", sid, eid))
    for variants_ in skeletons.values():
        if len(variants_) > 1:
            (n1, s1, _, t1), (n2, s2, e2, t2) = list(variants_.values())[:2]
            draft.findings.append(Finding("review", "narrative.conflicting-numbers", f"Slides {n1} and {n2} say the same thing with different figures: “{t1[:100]}” and “{t2[:100]}”. Check which is right.", "heuristic", s2, e2))
    if deck_scope and len(visible) >= 4:
        endings = [s for s in visible if CONCLUSION.match(s["title"].strip())]
        if not endings:
            draft.findings.append(Finding("suggestion", "narrative.no-conclusion", "No slide is titled as a conclusion, summary or next steps. Check that the deck ends on what the audience should take away.", "heuristic"))
        elif len(endings) == 1 and endings[0]["number"] < visible[-1]["number"] - 1:
            order = [s["id"] for s in ctx.slides]
            moved = [s for s in order if s != endings[0]["id"]] + [endings[0]["id"]]
            message = f"“{endings[0]['title']}” is slide {endings[0]['number']} of {ctx.slide_total}."
            draft.findings.append(Finding("suggestion", "narrative.conclusion-position", message, "measured", endings[0]["id"]))
            draft.changes.append(Change(f"Move “{endings[0]['title'][:80]}” to the end", [{"op": "reorder_slides", "slide_order": moved}], message))
    minutes = brief["duration_minutes"]
    if minutes and deck_scope and visible:
        notes_words = sum(len(str(n.get("text", "") if isinstance(n, dict) else n).split()) for s in visible for n in s["notes"])
        spoken = notes_words or total_words
        estimate = spoken / WORDS_PER_MINUTE
        draft.findings.append(Finding("info", "narrative.duration", f"At about {WORDS_PER_MINUTE} words a minute, the {'speaker notes' if notes_words else 'slide text'} ({spoken} words) take roughly {estimate:.0f} min. The brief allows {minutes:g} min.", "heuristic"))
    return draft
