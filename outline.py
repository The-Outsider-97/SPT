"""Lay the plain text the Reader Agent returns out as slides: headings start slides, long prose moves to the speaker notes.

Nothing is semantically summarized or rewritten. Plain-text layout is approximate; link destinations, table syntax and code are retained in notes when available from the Reader. The slide limit is explicit.
"""

from __future__ import annotations

import re

MAX_SLIDES = 60
LINES_PER_SLIDE = 6
HEIGHT_PER_SLIDE = 10  # wrapped lines that fit under a title
LINE_WIDTH = 70  # characters
LONG = 160  # a longer paragraph is shown by its first sentence

HEADING = re.compile(r"^#{1,6}\s+(.*?)\s*#*$")
BULLET = re.compile(r"^\s*(?:[-*+•●▪◦‣]|\d{1,2}[.)]|[a-z]\))\s+(.*)$")
RULE = re.compile(r"^[\s|:=_*-]+$")
LINK = re.compile(r"!?\[([^\]]*)\]\([^)]*\)")
MARKS = re.compile(r"(\*\*|__|`|(?<!\w)[*_](?=\w)|(?<=\w)[*_](?!\w))")


def _plain(text):
    return MARKS.sub("", LINK.sub(r"\1", text)).strip()


def _kept(raw, value):
    """The source line, only when flattening it loses something a reader cannot recover: a link or picture address.

    Emphasis marks alone are not kept, or every bold bullet would reappear in the speaker notes.
    """
    return raw if LINK.search(raw) and _plain(raw) != raw.strip() else None


def _is_heading(line, following, previous, after_heading):
    """For text without heading marks: a short line without closing punctuation that introduces something."""
    return bool(
        following
        and len(line) <= 70
        and len(line.split()) <= 10
        and (line[0].isupper() or line[0].isdigit())
        and line[-1] not in ".,;:!?"
        and (after_heading or not previous or previous[-1] in ".!?:")
        and not BULLET.match(line)
    )


def _blocks(text, suffix):
    """(kind, visible text, original if flattened) in extracted reading order.

    This is a deterministic text outline, not semantic summarization. Keep
    source strings that would otherwise lose links, table syntax or code.
    No source page number can be inferred from these text blocks.
    """
    lines = text.replace("\r\n", "\n").replace("\r", "\n").replace("\f", "\n").split("\n")
    marked = suffix == ".md" or any(HEADING.match(line) for line in lines)
    # Calculate the next nonempty line once rather than searching a long
    # run of blank lines again at each heading candidate.
    following = [""] * len(lines)
    next_line = ""
    if not marked:
        for i in range(len(lines)-1, -1, -1):
            following[i] = next_line
            if lines[i].strip():
                next_line = lines[i].strip()
    out, joinable = [], False
    fence = None
    fenced = []
    for index, raw in enumerate(lines):
        line = raw.strip()
        if fence is not None:
            fenced.append(raw)
            if re.fullmatch(re.escape(fence[0]) + "{" + str(len(fence)) + ",}", line):
                out.append(("verbatim", "Code block — see speaker notes", "\n".join(fenced)))
                fence, fenced = None, []
            continue
        opening = re.match(r"^(\x60{3,}|~{3,})", line) if marked else None
        if opening:
            fence, fenced, joinable = opening.group(1), [raw], False
            continue
        if not line:
            joinable = False
            continue
        if RULE.match(line):
            # A Markdown table separator contains column/alignment information.
            if marked and "|" in line:
                out.append(("verbatim", "", raw))
            joinable = False
            continue
        heading, bullet = HEADING.match(line), BULLET.match(raw)
        previous = lines[index - 1].strip() if index else ""
        if heading:
            value = heading.group(1)
            out.append(("heading", _plain(value), _kept(raw, value)))
            joinable = False
        elif bullet:
            value = bullet.group(1)
            out.append(("bullet", _plain(value), _kept(raw, value)))
            joinable = suffix == ".pdf"
        elif not marked and _is_heading(line, following[index], previous,
                                          bool(out) and out[-1][:2] == ("heading", _plain(previous))):
            out.append(("heading", _plain(line), _kept(raw, line)))
            joinable = False
        else:
            if line.startswith("|"):
                value = " – ".join(c.strip() for c in line.strip("|").split("|") if c.strip())
                out.append(("paragraph", _plain(value), raw))
                joinable = False
                continue
            value = _plain(line)
            if joinable and out and out[-1][1] and out[-1][1][-1] not in ".!?:":
                kind, previous_value, original = out[-1]
                # Preserve raw markup if either half was transformed.
                source = None
                if original is not None or _kept(raw, line):
                    source = (original if original is not None else previous_value) + "\n" + raw
                out[-1] = (kind, f"{previous_value} {value}", source)
            else:
                out.append(("paragraph", value, _kept(raw, line)))
            joinable = suffix in (".pdf", ".md")
    if fence is not None:
        out.append(("verbatim", "Unclosed code block — see speaker notes", "\n".join(fenced)))
    return [(kind, value, original) for kind, value, original in out if value or original]

def _shorten(text):
    """What goes on the slide for a long paragraph."""
    first = re.split(r"(?<=[.!?])\s+", text, maxsplit=1)[0]
    return first if len(first) <= LONG else first[:LONG].rsplit(" ", 1)[0] + " …"


def _height(line):
    return 1 + len(line) // LINE_WIDTH


def slides_from_text(text, suffix, fallback_title):
    """``([{title, lines, notes}], truncated)``."""
    sections = [[fallback_title, [], None]]
    blocks = _blocks(text, suffix)
    if not blocks:
        return [], False
    for kind, value, original in blocks:
        if kind == "heading":
            sections.append([value or fallback_title, [], original])
        else:
            sections[-1][1].append((kind, value, original))
    if len(sections) > 1 and not sections[0][1]:
        del sections[0]
    slides = []
    for title, items, heading_source in sections:
        pages = [{"lines": [], "notes": [heading_source] if heading_source else []}]
        for kind, value, original in items:
            if not value:
                pages[-1]["notes"].append(original)
                continue
            shown = value if len(value) <= LONG else _shorten(value)
            if kind == "bullet":
                shown = "• " + shown
            page = pages[-1]
            if page["lines"] and (
                len(page["lines"]) >= LINES_PER_SLIDE
                or sum(map(_height, page["lines"])) + _height(shown) > HEIGHT_PER_SLIDE
            ):
                page = {"lines": [], "notes": []}
                pages.append(page)
            page["lines"].append(shown)
            if original is not None:
                page["notes"].append(original)
            elif len(value) > LONG:
                page["notes"].append(value)
        for number, page in enumerate(pages, 1):
            suffix_ = f" ({number})" if number > 1 else ""
            if len(slides) >= MAX_SLIDES:
                return slides, True
            if len(title) > 240 and number == 1 and not heading_source:
                page["notes"].insert(0, title)
            slides.append({"title": title[:240-len(suffix_)] + suffix_, **page})
    return slides, False
