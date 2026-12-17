"""Export qualification: every format produces a well-formed file for real decks, and what a format drops is what it says it drops.

The pictures a PDF or PNG export needs are drawn by the editor in a browser; here they are plain generated PNGs, so these tests cover the
container (well-formed, page count, encryption, names) and the loss reporting, not how the slides look. Opening the files in PowerPoint,
Keynote or a PDF viewer has not been tested. SPT has no SVG export; the loss reporting says nothing about one.
"""
from __future__ import annotations

import io
import re
import zipfile
from html.parser import HTMLParser
from pathlib import Path
from xml.etree import ElementTree

import pytest

from applications.spt import design_review, share
from src.utils.spt import SPTDocument

HERE = Path(__file__).resolve().parent.parent
EXAMPLES = sorted((HERE / "examples").glob("*.spt"))
PPTX_SOURCE = (Path(__file__).resolve().parents[3] / "src/utils/presentation_formats/spt_pptx.py").read_text(encoding="utf-8")
# What the PowerPoint writer calls a thing it leaves out -> the words the format's loss list uses for it.
DECLARED = {
    "animation": "Object effects", "sound": "Sound effects", "music": "background music", "morph": "Morph", "transition": "Flip and Spin",
    "history-return": "visit-history", "declarative-interaction": "Conditional actions", "automatic-interaction": "Automatic events",
    "blend": "Blend modes", "hyperlink": "Web links",
}


def lossy(key):
    return " | ".join(next(f for f in share.formats() if f["id"] == key)["lossy"])


def png(n=0):
    from PIL import Image
    out = io.BytesIO()
    Image.new("RGB", (160, 90), (n * 40 % 255, 90, 160)).save(out, "PNG")
    return out.getvalue()


def load(path):
    return SPTDocument.from_bytes(Path(path).read_bytes())


def test_everything_the_powerpoint_writer_leaves_out_is_in_the_loss_list():
    omitted = set(re.findall(r'note\([^,]+,\s*"([\w-]+)",\s*"omitted"', PPTX_SOURCE)) | {"hyperlink"}
    assert omitted <= set(DECLARED), f"the writer drops {sorted(omitted - set(DECLARED))} and this test does not know what the loss list should say"
    text = lossy("pptx")
    for feature in sorted(omitted):
        assert DECLARED[feature] in text, f"PowerPoint drops {feature} but the list of what is not kept never says so"


@pytest.mark.parametrize("path", EXAMPLES, ids=lambda p: p.name)
def test_powerpoint_export_is_well_formed_and_every_omission_was_declared(path):
    document = load(path)
    raw, report = document.to_pptx()
    with zipfile.ZipFile(io.BytesIO(raw)) as archive:
        assert archive.testzip() is None
        names = archive.namelist()
        assert "[Content_Types].xml" in names and "ppt/presentation.xml" in names
        for name in names:
            if name.endswith((".xml", ".rels")):
                ElementTree.fromstring(archive.read(name))                                  # raises when a part is not XML
        slides = [n for n in names if re.fullmatch(r"ppt/slides/slide\d+\.xml", n)]
    shown = [s for s in document._data["slides"] if not s.get("hidden")]
    assert len(slides) >= len(shown) > 0
    text = lossy("pptx")
    for finding in report.findings:
        if finding.mapping == "omitted":
            assert DECLARED[finding.feature] in text, f"{path.name}: {finding.feature} was left out and the loss list does not say so"


def test_a_deck_without_effects_reports_no_omissions():
    for name in ("smart-educational.spt", "styling-and-layers.spt"):
        _, report = load(HERE / "examples" / name).to_pptx()
        assert [f for f in report.findings if f.mapping == "omitted"] == [], name


def test_private_notes_stay_out_of_every_export_unless_asked():
    document = design_review()
    slide = document._data["slides"][0]["id"]
    document.apply([{"op": "update_slide", "slide_id": slide, "updates": {"notes": ["PRIVATE-NOTE-MARKER"]}}])
    assert "PRIVATE-NOTE-MARKER" in repr(document._data)
    for key in ("pptx", "md", "web"):
        raw = share.build(document, key, options={}, client_dir=HERE / "dist")[0]
        blob = b"".join(zipfile.ZipFile(io.BytesIO(raw)).read(n) for n in zipfile.ZipFile(io.BytesIO(raw)).namelist()) if key == "pptx" else raw
        assert b"PRIVATE-NOTE-MARKER" not in blob, f"{key} leaked a private note by default"
    asked = share.build(document, "md", options={"notes": True})[0]
    assert b"PRIVATE-NOTE-MARKER" in asked, "asking for notes must include them (otherwise the check above proves nothing)"


class Outline(HTMLParser):
    def __init__(self):
        super().__init__(); self.tags = []; self.errors = []
    def handle_starttag(self, tag, attrs): self.tags.append(tag)


@pytest.mark.parametrize("path", EXAMPLES, ids=lambda p: p.name)
def test_web_page_and_outline_are_whole_documents(path):
    document = load(path)
    page = share.build(document, "web", options={}, client_dir=HERE / "dist")[0].decode("utf-8")
    parser = Outline(); parser.feed(page); parser.close()
    assert page.lstrip().lower().startswith("<!doctype html") and {"html", "head", "body", "script"} <= set(parser.tags)
    assert not re.search(r"src=[\"']https?://", page), "the exported page must not load anything from the network"
    outline = share.build(document, "md", options={})[0].decode("utf-8")
    assert outline.strip() and document.title.split()[0] in outline


def test_pdf_has_one_page_per_picture_and_can_be_locked():
    pytest.importorskip("reportlab"); pypdf = pytest.importorskip("pypdf")
    document = design_review()
    pictures = [png(n) for n in range(3)]
    raw, media, name = share.build(document, "pdf", options={}, pictures=pictures)
    assert media == "application/pdf" and name.endswith(".pdf") and raw.startswith(b"%PDF-")
    reader = pypdf.PdfReader(io.BytesIO(raw)); assert len(reader.pages) == 3 and not reader.is_encrypted
    locked = pypdf.PdfReader(io.BytesIO(share.build(document, "pdf", options={"password": "open-sesame"}, pictures=pictures)[0]))
    assert locked.is_encrypted
    assert locked.decrypt("wrong") == 0 and locked.decrypt("open-sesame") != 0 and len(locked.pages) == 3


def test_png_export_is_one_picture_or_a_zip_with_one_per_slide_and_needs_pictures():
    document = design_review()
    one = share.build(document, "png", options={}, pictures=[png()])
    assert one[1] == "image/png" and one[0].startswith(b"\x89PNG")
    raw, media, name = share.build(document, "png", options={"name": "Review"}, pictures=[png(n) for n in range(4)])
    assert media == "application/zip" and name == "Review.zip"
    with zipfile.ZipFile(io.BytesIO(raw)) as archive:
        assert archive.namelist() == [f"Review {n:02d}.png" for n in range(1, 5)] and all(archive.read(n).startswith(b"\x89PNG") for n in archive.namelist())
    for key in ("pdf", "png"):
        with pytest.raises(Exception):
            share.build(document, key, options={})                                          # drawn formats cannot be made from nothing


def test_every_format_that_loses_something_says_so_and_names_are_safe_on_windows():
    for entry in share.formats():
        if entry["id"] != "spt":
            assert entry["lossy"], f"{entry['id']} lists nothing it does not keep"
    assert share.formats()[0]["lossy"] == []                                                # the SPT file itself is lossless
    for hostile in ('a<b>:"c"/d\\e|f?g*', "CON", "x" * 400, "", "..", "name.pdf", "tab\there"):
        made = share.file_name(hostile, ".pdf")
        assert made.endswith(".pdf") and not re.search(r'[\x00-\x1f<>:"/\\|?*]', made) and len(made) <= 100 and not made.startswith(".")
