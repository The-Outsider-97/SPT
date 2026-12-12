"""Copies of a deck to give to others: the .spt file, PDF, PowerPoint, pictures, a web page that plays, an outline.

The choices follow SLAI Writer's Export: a format, a file name, an optional password, and what a format cannot keep
is said before the copy is made. The editor draws the slides for PDF and pictures, so they look as they do on screen.
"""

import io
import json
import re
import zipfile
from base64 import b64encode
from importlib.util import find_spec
from pathlib import Path

from applications.tools.errors import BadRequest, DependencyMissing
from src.utils.presentation_formats.spt_timeline import active_until, sound_cues
from src.utils.spt import MIME_TYPE

PICTURE_LIMIT = 200 * 1024 * 1024
STEP = 1 / 30
SEGMENT_FRAMES = 1800  # a minute of movement between two clicks

PPTX_TYPE = "application/vnd.openxmlformats-officedocument.presentationml.presentation"
# id: (label, file ending, "pictures" if the editor has to draw the slides, what is not kept)
FORMATS = {
    "spt": ("SLAI Presentation", ".spt", False, []),
    "pdf": ("PDF", ".pdf", True, ["Animations, transitions and sound", "Selectable text: each page is a picture"]),
    "pptx": (
        "PowerPoint",
        ".pptx",
        False,
        [
            "Object effects and motion paths",
            "SDRW uses static vector artwork. SVG support and text layout vary by reader.",
            "WebP and BMP use their first frame as PNG.",
            "Sound effects and background music",
            "Flip and Spin transitions",
        ],
    ),
    "web": (
        "Web page that plays the show",
        ".html",
        False,
        ["Editing: it is for watching", "Speaker notes are left out"],
    ),
    "png": ("Pictures (PNG)", ".png", True, ["Animations, transitions and sound"]),
    "md": ("Outline (text and notes)", ".md", False, ["Pictures, layout, animations and sound"]),
}
_MODULES = (("spt:dom", "tools/web/src/dom.js"), ("spt:scene", "spt/src/client/scene.js"),
            ("spt:transitions", "spt/src/client/transitions.js"), ("spt:player", "spt/src/client/player.js"))


def formats():
    missing = None
    if find_spec("reportlab") is None:
        missing = "PDF needs the Python package reportlab. SLAI's own environment has it."
    return [
        {
            "id": key,
            "label": label,
            "ending": ending,
            "pictures": pictures,
            "lossy": lossy,
            "reason": missing if key == "pdf" else None,
        }
        for key, (label, ending, pictures, lossy) in FORMATS.items()
    ]


def file_name(name, ending):
    """A name Windows accepts, with the format's ending."""
    stem = " ".join(re.sub(r'[\x00-\x1f<>:"/\\|?*]+', " ", str(name or "")).split()).strip(" .")[:96] or "Presentation"
    if stem.lower().endswith(ending):
        stem = stem[: -len(ending)] or "Presentation"
    return stem + ending


def split_pictures(raw):
    """The upload is one JSON line `{"options": ..., "sizes": [...]}` followed by that many PNG or JPEG files."""
    head, _, body = raw.partition(b"\n")
    try:
        header = json.loads(head)
        sizes = header["sizes"]
        options = header.get("options") or {}
        if not isinstance(options, dict) or any(type(n) is not int or n <= 0 for n in sizes):
            raise ValueError
    except (ValueError, KeyError, TypeError) as exc:
        raise BadRequest("The slide pictures could not be read.") from exc
    if sum(sizes) != len(body):
        raise BadRequest("The slide pictures arrived incomplete.")
    pictures, at = [], 0
    for size in sizes:
        picture = body[at : at + size]
        if not picture.startswith((b"\x89PNG", b"\xff\xd8\xff")):
            raise BadRequest("The slide pictures must be PNG or JPEG.")
        pictures.append(picture)
        at += size
    return options, pictures


def build(document, format_id, *, options, pictures=(), client_dir=None, slides=None):
    """`(bytes, media type, file name)`. `options` may hold name, password, notes and hidden."""
    if format_id not in FORMATS:
        raise BadRequest("Choose a format to share.")
    _, ending, drawn, _ = FORMATS[format_id]
    name = file_name(options.get("name") or document.title, ending)
    if drawn and not pictures:
        raise BadRequest("There are no slides to export.")
    if format_id == "spt":
        return document.dumps(), MIME_TYPE, name
    if format_id == "pdf":
        raw = _pdf(pictures, document.compile_slide(document.query_slides(limit=1)[0]["id"], authored=True)["canvas"],
                   str(options.get("password") or ""), document.title)
        return raw, "application/pdf", name
    if format_id == "png":
        if len(pictures) == 1:
            return pictures[0], "image/png", name
        out = io.BytesIO()
        with zipfile.ZipFile(out, "w", zipfile.ZIP_STORED) as archive:
            for number, picture in enumerate(pictures, 1):
                archive.writestr(f"{name[:-len(ending)]} {number:02d}.png", picture)
        return out.getvalue(), "application/zip", name[: -len(ending)] + ".zip"
    if format_id == "pptx":
        raw, _ = document.to_pptx() if options.get("notes", True) else _without_notes(document).to_pptx()
        return raw, PPTX_TYPE, name
    if format_id == "web":
        return _web_page(document, Path(client_dir)), "text/html; charset=utf-8", name
    return _outline(document, bool(options.get("notes"))), "text/markdown; charset=utf-8", name


def _without_notes(document):
    copy = type(document).from_bytes(document.dumps())
    clear = [
        {"op": "update_slide", "slide_id": s["id"], "updates": {"notes": []}}
        for s in copy.query_slides(limit=None)
    ]
    copy.apply(clear)
    return copy


def _pdf(pictures, canvas, password, title):
    try:
        from reportlab.lib.pdfencrypt import StandardEncryption
        from reportlab.lib.utils import ImageReader
        from reportlab.pdfgen.canvas import Canvas
    except ImportError as exc:
        raise DependencyMissing("PDF needs the Python package reportlab.") from exc
    if len(password) > 127:
        raise BadRequest("Use a password of at most 127 characters.")
    # PDF pages top out at 200 inches.
    scale = min(1.0, 14400 / max(canvas["width"], canvas["height"]))
    size = (canvas["width"] * scale, canvas["height"] * scale)
    out = io.BytesIO()
    protect = StandardEncryption(password, strength=128) if password else None
    page = Canvas(out, pagesize=size, encrypt=protect)
    page.setTitle(title)
    for picture in pictures:
        page.drawImage(ImageReader(io.BytesIO(picture)), 0, 0, *size)
        page.showPage()
    page.save()
    return out.getvalue()


def _outline(document, with_notes):
    lines = [f"# {document.title}", ""]
    for number, ref in enumerate(document.query_slides(limit=None), 1):
        slide = document.slide_details(ref["id"])
        lines += [f"## {number}. {slide['title']}" + (" (hidden)" if slide["hidden"] else ""), ""]
        for item in slide["elements"]:
            if "paragraphs" in item["payload"]:
                for paragraph in item["payload"]["paragraphs"]:
                    text = "".join(run["text"] for run in paragraph["runs"]).strip()
                    if text:
                        lines += [text, ""]
            elif item["accessibility"].get("alt_text"):
                lines += [f"*{item['accessibility']['alt_text']}*", ""]
        notes = [n if isinstance(n, str) else n.get("text", "") for n in slide["notes"]]
        if with_notes and any(notes):
            lines += ["**Notes**", "", *notes, ""]
    return "\n".join(lines).encode("utf-8")


# ------------------------------------------------------------------------------------------------- the web page
def frame_parts(scene):
    return [
        {k: c[k] for k in ("id", "bounds", "transform", "style", "reveal", "geometry") if k in c}
        for c in scene["commands"]
    ]


def _segments(document, slide_id, timeline, budget=None):
    """What happens on arrival and after each click, sampled so the page needs no timeline engine of its own."""
    if budget is None:
        budget = [120000, 32 * 1024 * 1024]
    cues = sum(t.get("trigger") == "on-click" for t in timeline["tracks"])
    clicks, segments, start = [], [], 0.0
    for number in range(cues + 1):
        if number:
            clicks.append({"kind": "click", "time": start})
        end = max(start, active_until(timeline, start, clicks, False))
        count = min(SEGMENT_FRAMES, int((end - start) / STEP) + 2)
        step = max(STEP,(end-start)/(count-1))
        frames, last = [], None
        for index in range(count):
            when = end if index == count - 1 else min(end, start + index * step)
            parts = frame_parts(document.compile_slide(slide_id, time_seconds=when, event_history=clicks))
            budget[0] -= max(1, len(parts))
            if parts != last:
                budget[1] -= len(json.dumps(parts, separators=(",", ":")))
            if min(budget) < 0:
                raise BadRequest("Animated web copy is too large. Export fewer slides or shorten the animation.")
            frames.append(None if parts == last else parts)  # null: nothing moved
            last = parts
        sounds = [
            {"asset": sound["asset_id"], "volume": sound["volume"], "at": round(at - start, 3)}
            for _, sound, at in sound_cues(timeline, end, clicks, False)
            if at >= start - 1e-9 and (number == 0 or at >= clicks[-1]["time"] - 1e-9)
        ]
        segments.append({"frames": frames, "sounds": sounds, "step": step})
        start = end + STEP
    return segments


def show_data(document):
    slides, images, sounds = [], set(), set()
    budget = [120000, 32 * 1024 * 1024]
    order = [s["id"] for s in document.query_slides(limit=None)]
    music = document.music
    if music:
        sounds.add(music["asset_id"])
    for slide_id in order:
        slide = document.slide_details(slide_id, include_elements=False)
        scene = document.compile_slide(slide_id, authored=True)
        segments = _segments(document, slide_id, slide["timeline"], budget)
        for command in scene["commands"]:
            asset = command["payload"].get("asset_id")
            if command["kind"] in {"image", "sdrw"} and asset:
                images.add(asset)
            command.pop("name", None)
        arrive = slide["transition"].get("sound")
        sounds.update(s["asset"] for segment in segments for s in segment["sounds"])
        if arrive:
            sounds.add(arrive["asset_id"])
        slides.append(
            {
                "id": slide_id,
                "hidden": slide["hidden"],
                "transition": slide["transition"],
                "scene": scene,
                "segments": segments,
            }
        )
    assets = {}
    for asset in sorted(images):
        mime, raw = document.visual_asset(asset)
        assets[asset] = f"data:{mime};base64,{b64encode(raw).decode('ascii')}"
    for asset in sorted(sounds):
        mime, raw = document.audio_asset(asset)
        assets[asset] = f"data:{mime};base64,{b64encode(raw).decode('ascii')}"
    return {"title": document.title, "step": STEP, "slides": slides, "assets": assets, "music": music}


def _module(client_dir, path):
    """A compiled editor module, with its imports renamed to the names the page's import map knows."""
    try:
        source = (client_dir / "js" / path).read_text(encoding="utf-8")
    except OSError as exc:
        raise DependencyMissing("The web page needs SPT's built client (dist). Run: npm run build") from exc
    names = {"./kit.js": "spt:dom", "./scene.js": "spt:scene", "./transitions.js": "spt:transitions"}
    for old, new in names.items():
        source = source.replace(f'from "{old}"', f'from "{new}"')
    return "data:text/javascript;base64," + b64encode(source.encode("utf-8")).decode("ascii")


def _web_page(document, client_dir):
    """One file that plays the deck in a browser: the editor's own drawing code, the slides and their sounds."""
    data = json.dumps(show_data(document), separators=(",", ":"), ensure_ascii=False)
    # Inside a script element only "</" can end it early; both forms mean the same to JSON.
    data = data.replace("<", "\\u003c").replace("\u2028", "\\u2028").replace("\u2029", "\\u2029")
    imports = json.dumps({"imports": {name: _module(client_dir, path) for name, path in _MODULES}})
    title = document.title.replace("&", "&amp;").replace("<", "&lt;")
    return f"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{title}</title>
<style>
html, body {{ margin: 0; height: 100%; background: #000; color: #eee; font: 15px system-ui, sans-serif; overflow: hidden; }}
#screen {{ position: fixed; inset: 0; width: 100%; height: 100%; }}
.show-link {{ cursor: pointer; }}
#start {{ position: fixed; inset: 0; margin: auto; width: 14rem; height: 3.2rem; border: 0; border-radius: 2rem;
  background: #b79a00; color: #000; font: 700 1.05rem system-ui, sans-serif; cursor: pointer; }}
#bar {{ position: fixed; right: .6rem; bottom: .6rem; display: flex; gap: .4rem; align-items: center; opacity: .5; }}
#bar:hover, #bar:focus-within {{ opacity: 1; }}
#bar button {{ background: #222; color: #eee; border: 1px solid #555; border-radius: 6px; padding: .35rem .7rem; cursor: pointer; }}
</style>
</head>
<body>
<svg id="screen" role="group" aria-label="Current slide" tabindex="0"></svg>
<button id="start" type="button">Start presentation</button>
<div id="bar">
<button type="button" id="back" aria-label="Back">&#8592;</button><span id="where" role="status"></span>
<button type="button" id="next" aria-label="Next">&#8594;</button>
<button type="button" id="sound" aria-pressed="true">Sound</button>
<button type="button" id="full">Full screen</button>
</div>
<script type="application/json" id="show">{data}</script>
<script type="importmap">{imports}</script>
<script type="module">import "spt:player";</script>
</body>
</html>
""".encode("utf-8")
