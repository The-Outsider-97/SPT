"""Smart Design: measurable style checks and theme-first proposals on the native style cascade.

Contrast is computed only where the background behind the text is known to be one opaque colour. Anything else is
reported as needing manual review; no conformance is claimed.
"""
from __future__ import annotations

import re

from ..context import thaw
from ..proposals import Change, Draft, Finding

HEX = re.compile(r"#[0-9a-fA-F]{6}\Z")
COLOR_KEYS = ("color", "fill", "stroke")


def luminance(color):
    channels = [int(color[i:i + 2], 16) / 255 for i in (1, 3, 5)]
    linear = [v / 12.92 if v <= .04045 else ((v + .055) / 1.055) ** 2.4 for v in channels]
    return 0.2126 * linear[0] + 0.7152 * linear[1] + 0.0722 * linear[2]


def contrast(a, b):
    low, high = sorted((luminance(a), luminance(b)))
    return (high + .05) / (low + .05)


def _is_hex(value):
    return isinstance(value, str) and bool(HEX.fullmatch(value))


def _nearest(color, palette):
    rgb = [int(color[i:i + 2], 16) for i in (1, 3, 5)]
    def distance(item):
        other = [int(item[1][i:i + 2], 16) for i in (1, 3, 5)]
        r = (rgb[0] + other[0]) / 2
        d = [x - y for x, y in zip(rgb, other)]
        return ((2 + r / 256) * d[0] ** 2 + 4 * d[1] ** 2 + (2 + (255 - r) / 256) * d[2] ** 2, item[0])
    return min(palette.items(), key=distance)


def _runs_styled(element):
    return any(p.get("style") or any(r.get("style") for r in p["runs"]) for p in element["payload"].get("paragraphs", ()))


def _has_text(element):
    return any(r["text"].strip() for p in element["payload"].get("paragraphs", ()) for r in p["runs"])


def _backdrop(element, style, scene, index):
    """``(colour, None)`` when one opaque colour is behind the text, else ``(None, why not)``."""
    if style.get("opacity", 1) != 1 or any(style.get(k) for k in ("shadow", "glow", "reflection", "blur", "blend")):
        return None, "the text has transparency or an effect"
    if _runs_styled(element):
        return None, "parts of the text have their own formatting"
    commands = scene["commands"]
    command = commands[index]
    if element["kind"] == "shape" and (style.get("fill") or style.get("fill_paint")):
        if _is_hex(style.get("fill")) and not style.get("fill_paint") and style.get("fill_opacity", 1) == 1:
            return style["fill"], None
        return None, "the shape behind the text is not one opaque colour"
    b = command["bounds"]
    for below in reversed(commands[:index]):
        o = below["bounds"]
        if o["x"] + o["width"] <= b["x"] or o["x"] >= b["x"] + b["width"] or o["y"] + o["height"] <= b["y"] or o["y"] >= b["y"] + b["height"]:
            continue
        s = below["style"]
        covers = o["x"] <= b["x"] + .5 and o["y"] <= b["y"] + .5 and o["x"] + o["width"] >= b["x"] + b["width"] - .5 and o["y"] + o["height"] >= b["y"] + b["height"] - .5
        rect = below["kind"] == "shape" and below["payload"].get("shape") == "rectangle" and not below["payload"].get("geometry")
        if (covers and rect and _is_hex(s.get("fill")) and not s.get("fill_paint") and s.get("opacity", 1) == 1
                and s.get("fill_opacity", 1) == 1 and below["transform"]["rotation"] == 0):
            return s["fill"], None
        return None, "a picture, gradient or other object is behind the text"
    background = scene["background"]
    if set(background) == {"fill"} and _is_hex(background["fill"]):
        return background["fill"], None
    return None, "the slide background is not one solid colour"


def analyze(doc, ctx, params):
    theme = thaw(ctx.theme)
    colors = {k: v.lower() for k, v in theme.get("colors", {}).items() if _is_hex(v)}
    by_value = {}
    for token, value in colors.items():
        by_value.setdefault(value, token)
    brand = theme.get("brand") or {}
    approved_colors = {c.lower() for c in brand.get("colors", []) if _is_hex(c)}
    approved_fonts = {f.casefold() for f in brand.get("fonts", [])}
    theme_fonts = {f.casefold() for stack in theme.get("fonts", {}).values() for f in stack}
    draft = Draft(limitations=[
        "Contrast is calculated for unformatted text over one opaque colour. Other text is listed for manual review.",
        "Meeting a contrast ratio is one measurable property, not an accessibility certification.",
    ])
    fonts, sizes, bold, letters = {}, {}, 0, 0
    for slide in ctx.slides:
        sid, number = slide["id"], slide["number"]
        scene = doc.compile_slide(sid, authored=True)
        position = {c["id"]: n for n, c in enumerate(scene["commands"])}
        links, link_count = [], 0
        for frozen in ctx.targets(slide):
            e = thaw(frozen)
            if not e["visible"] or e["id"] not in position:
                continue
            command = scene["commands"][position[e["id"]]]
            style, own = command["style"], e["style"]
            name = e["name"] or e["kind"]
            text = _has_text(e)
            if text:
                family = style.get("font_family")
                if family:
                    fonts.setdefault(family, e["id"])
                size = style.get("font_size")
                if size:
                    sizes[round(float(size), 1)] = sizes.get(round(float(size), 1), 0) + 1
                for p in e["payload"].get("paragraphs", ()):
                    for r in p["runs"]:
                        n = len(r["text"])
                        letters += n
                        rs = {**own, **p.get("style", {}), **r.get("style", {})}
                        if rs.get("bold") or (rs.get("font_weight") or 400) >= 600:
                            bold += n
            # A hard-coded colour that equals a theme colour: link it, so a theme change reaches it. Looks identical.
            relink = {k: "@" + by_value[own[k].lower()] for k in COLOR_KEYS if _is_hex(own.get(k)) and own[k].lower() in by_value}
            if relink and not e["locked"]:
                links.append({"op": "update_element", "element_id": e["id"], "updates": {"style": {**own, **relink}}})
                link_count += len(relink)
            if approved_colors:
                for key in COLOR_KEYS:
                    value = style.get(key)
                    if _is_hex(value) and value.lower() not in approved_colors and key in own:
                        _, best = _nearest(value, {c: c for c in sorted(approved_colors)})
                        message = f"{name} uses {value} for its {key}, which is not one of the brand colours."
                        draft.findings.append(Finding("warning", "design.brand-color", message, "rule", sid, e["id"]))
                        if not e["locked"]:
                            draft.changes.append(Change(f"Slide {number}: use brand colour {best} for {name}", [{"op": "update_element", "element_id": e["id"], "updates": {"style": {**own, key: best}}}], message, group=f"style:{e['id']}", slide_id=sid))
            family = own.get("font_family")
            if text and family:
                allowed = approved_fonts or theme_fonts
                if allowed and family.casefold() not in allowed:
                    message = f"{name} is set in {family}, which is not {'an approved brand font' if approved_fonts else 'one of the theme fonts'}."
                    draft.findings.append(Finding("warning" if approved_fonts else "suggestion", "design.font", message, "rule", sid, e["id"]))
                    if not e["locked"]:
                        cleaned = {k: v for k, v in own.items() if k != "font_family"}
                        if approved_fonts:
                            cleaned["font_family"] = brand["fonts"][0]
                        draft.changes.append(Change(f"Slide {number}: use the {'brand' if approved_fonts else 'theme'} font for {name}", [{"op": "update_element", "element_id": e["id"], "updates": {"style": cleaned}}], message, group=f"style:{e['id']}", slide_id=sid))
            if text:
                behind, why = _backdrop(e, style, scene, position[e["id"]])
                ink = style.get("color")
                if behind is None or not _is_hex(ink):
                    draft.findings.append(Finding("review", "design.contrast-unknown", f"Contrast of {name} needs a look by eye: {why or 'its colour is not a plain colour'}.", "not computed", sid, e["id"]))
                else:
                    ratio = contrast(ink, behind)
                    large = float(style.get("font_size", 24)) >= 24
                    need = 3.0 if large else 4.5
                    if ratio < need:
                        data = {"ratio": round(ratio, 2), "required": need, "foreground": ink, "background": behind}
                        message = f"{name}: text contrast is {ratio:.2f}:1. WCAG 2.2 asks for {need:g}:1 for {'large' if large else 'normal'} text."
                        draft.findings.append(Finding("warning", "design.contrast", message, "measured", sid, e["id"], data))
                        options = [("@" + t, v) for t, v in colors.items()] + [("#000000", "#000000"), ("#ffffff", "#ffffff")]
                        if approved_colors:
                            options = [o for o in options if o[1] in approved_colors]
                        passing = [o for o in options if contrast(o[1], behind) >= need]
                        if passing and not e["locked"]:
                            pick = passing[0] if passing[0][0].startswith("@") else max(passing, key=lambda o: contrast(o[1], behind))
                            draft.changes.append(Change(f"Slide {number}: raise the contrast of {name} to {contrast(pick[1], behind):.1f}:1", [{"op": "update_element", "element_id": e["id"], "updates": {"style": {**own, "color": pick[0]}}}], message, group=f"style:{e['id']}", slide_id=sid))
        if links:
            draft.changes.append(Change(f"Slide {number}: link {link_count} colour{'s' if link_count != 1 else ''} to the theme", links,
                                        "These colours are typed in by hand and are identical to a theme colour. Nothing looks different now; a later theme change will reach them.", slide_id=sid))
    if len(fonts) > 3:
        draft.findings.append(Finding("warning", "design.font-variety", f"{len(fonts)} different fonts are in use: {', '.join(sorted(fonts))}.", "measured"))
    if len(sizes) > 7:
        draft.findings.append(Finding("suggestion", "design.size-variety", f"{len(sizes)} different text sizes are in use. A smaller scale is usually easier to follow.", "heuristic"))
    if letters > 200 and bold / letters > 0.4:
        draft.findings.append(Finding("suggestion", "design.emphasis", f"{bold / letters:.0%} of the text is bold, so bold no longer marks anything out.", "heuristic"))
    return draft


def _mix(a, b, t):
    return "#" + "".join(f"{round(int(a[i:i + 2], 16) * (1 - t) + int(b[i:i + 2], 16) * t):02x}" for i in (1, 3, 5))


def variants(doc, ctx, params):
    """Whole-deck palette alternatives, made only by changing theme colours."""
    theme = thaw(ctx.theme)
    colors = theme.get("colors", {})
    draft = Draft(limitations=["A variant changes theme colours only. Content, notes, links, animation and layout stay as they are."])
    base = {k: colors.get(k) for k in ("background", "text", "accent1", "accent2")}
    if not all(_is_hex(v) for v in base.values()):
        draft.findings.append(Finding("info", "design.no-palette", "This theme does not define background, text and two accent colours as plain colours, so no palette variants were made.", "rule"))
        return draft
    inherit = own = 0
    for slide in ctx.slides:
        for e in slide["elements"]:
            if any(_is_hex(e["style"].get(k)) for k in COLOR_KEYS):
                own += 1
            else:
                inherit += 1
    consequence = f"{inherit} object{'s' if inherit != 1 else ''} follow{'s' if inherit == 1 else ''} the theme. {own} ha{'s' if own == 1 else 've'} colours of {'its' if own == 1 else 'their'} own and will not change."
    draft.evidence.append({"kind": "theme-consequence", "following_theme": inherit, "own_colours": own})
    bg, ink = base["background"], base["text"]
    light = luminance(bg) > 0.4
    candidates = [
        ("Higher contrast", {"text": "#000000" if light else "#ffffff", "background": "#ffffff" if light else "#000000"}),
        ("Dark" if light else "Light", {"background": _mix(ink, "#000000", .35) if light else _mix(ink, "#ffffff", .9),
                                        "text": _mix(bg, "#ffffff", .5) if light else _mix(bg, "#000000", .35)}),
        ("Swapped accents", {"accent1": base["accent2"], "accent2": base["accent1"]}),
    ]
    brand = {c.lower() for c in (theme.get("brand") or {}).get("colors", [])}
    for title, patch in candidates:
        merged = {**colors, **patch}
        if merged == colors:
            continue
        if brand and any(v.lower() not in brand for v in patch.values()):
            draft.findings.append(Finding("info", "design.variant-brand", f"“{title}” was not offered because it uses colours outside the brand palette.", "rule"))
            continue
        ratio = contrast(merged["text"], merged["background"])
        if ratio < 4.5:
            continue
        draft.changes.append(Change(f"Theme: {title}", [{"op": "set_theme", "theme": {**theme, "colors": merged}}],
                                    f"Text on background {ratio:.1f}:1. {consequence}", group="theme-variant"))
    return draft


def brand(doc, ctx, params):
    """Record approved colours and fonts on the theme, where the other checks read them."""
    draft = Draft()
    colors = params.get("colors", [])
    fonts = params.get("fonts", [])
    if (not isinstance(colors, list) or not isinstance(fonts, list) or len(colors) > 64 or len(fonts) > 16
            or not all(_is_hex(c) for c in colors) or not all(isinstance(f, str) and re.fullmatch(r"[\w .-]{1,80}", f) for f in fonts)):
        draft.findings.append(Finding("violation", "design.brand-input", "Brand colours are #RRGGBB values and brand fonts are font names.", "rule"))
        return draft
    theme = thaw(ctx.theme)
    value = {"colors": [c.lower() for c in colors], "fonts": list(fonts)}
    updated = {k: v for k, v in theme.items() if k != "brand"}
    if colors or fonts:
        updated["brand"] = value
    if updated != theme:
        title = f"Set brand rules: {len(colors)} colours, {len(fonts)} fonts" if colors or fonts else "Remove the brand rules"
        draft.changes.append(Change(title, [{"op": "set_theme", "theme": updated}], "Stored in the deck's theme. Nothing on the slides changes until you accept a suggestion that uses it."))
    return draft
