"""Build the three Smart tools examples. Each deck has something real for the tools to find.

Run from the SLAI root:  python -m applications.spt.examples.make_smart_examples
"""
from pathlib import Path
from uuid import NAMESPACE_URL, uuid5

from src.utils.spt import SPTDocument

HERE = Path(__file__).resolve().parent


def box(x, y, w, h):
    return {"x": x, "y": y, "width": w, "height": h}


def heading(doc, slide, text):
    eid = doc.add_text(slide, text, box(60, 40, 840, 64), style={"font_size": 34})
    element = next(e for e in doc.slide_details(slide)["elements"] if e["id"] == eid)
    doc.apply([{"op": "update_element", "element_id": eid, "updates": {"accessibility": {**element["accessibility"], "role": "title"}}},
               {"op": "update_slide", "slide_id": slide, "updates": {"title": text}}])


def business():
    """A chart and a table fed by one dataset, a truncated axis, and figures that disagree between two slides."""
    doc = SPTDocument.new("Quarterly review")
    first = doc.query_slides()[0]["id"]
    heading(doc, first, "Revenue by region")
    chart = doc.add_chart(first, [{"name": "x", "values": [1]}], box(60, 130, 520, 340), categories=["x"], alt_text="Revenue by region")
    table = doc.add_table(first, [["x"]], box(610, 160, 290, 190))
    key = str(uuid5(NAMESPACE_URL, "spt-example-sales"))
    doc.apply([
        {"op": "put_dataset", "dataset": {"id": key, "name": "Regional revenue (illustrative)", "columns": [
            {"key": "region", "name": "Region", "type": "text"}, {"key": "revenue", "name": "Revenue", "type": "number", "unit": "k EUR"}],
            "rows": [["North", 420], ["South", 385], ["East", 447], ["West", 402]]}},
        {"op": "bind_dataset", "element_id": chart, "binding": {"dataset": key, "category": "region", "series": ["revenue"]}},
        {"op": "bind_dataset", "element_id": table, "binding": {"dataset": key, "columns": ["region", "revenue"]}},
    ])
    element = next(e for e in doc.slide_details(first)["elements"] if e["id"] == chart)
    doc.apply([{"op": "update_element", "element_id": chart, "updates": {"payload": {**element["payload"], "axes": {"y_min": 370}}}}])
    for title, figure in (("Retention", "91%"), ("Outlook", "87%")):
        slide = doc.add_slide(title=title)
        heading(doc, slide, title)
        doc.add_text(slide, f"Customer retention for the year was {figure} across all regions.", box(64, 150, 780, 70))
    end = doc.add_slide(title="Next steps")
    heading(doc, end, "Next steps")
    doc.add_text(end, "Agree one retention figure before the board meeting.", box(64, 150, 780, 70))
    return doc


def technical():
    """A connected pipeline to animate as a process, and edges that nearly line up."""
    doc = SPTDocument.new("Release pipeline")
    slide = doc.query_slides()[0]["id"]
    heading(doc, slide, "How a change reaches production")
    ids = []
    for n, label in enumerate(("Review", "Test", "Stage", "Release")):
        ids.append(doc.add_shape(slide, box(70 + n * 222, 250 + (0, 5, -4, 6)[n], 164, 96), text=label, style={"fill": "#e4ece8"}))
    doc.apply([{"op": "insert_connector", "slide_id": slide, "start": {"element_id": a, "anchor": "right"}, "end": {"element_id": b, "anchor": "left"}}
               for a, b in zip(ids, ids[1:])])
    detail = doc.add_slide(title="Rollback")
    heading(doc, detail, "Rollback")
    doc.add_text(detail, "\n".join(f"Step {n}: check signal {n} before continuing" for n in range(1, 13)), box(64, 130, 800, 370), style={"font_size": 20})
    return doc


def educational():
    """Faint text, a paragraph better said than read, overlapping boxes, and a summary that is not last."""
    doc = SPTDocument.new("Photosynthesis")
    first = doc.query_slides()[0]["id"]
    heading(doc, first, "What a leaf does with light")
    doc.add_text(first, "Light, water and carbon dioxide become sugar and oxygen.", box(64, 150, 760, 70), style={"color": "#c9c9c9", "font_size": 20})
    summary = doc.add_slide(title="Summary")
    heading(doc, summary, "Summary")
    doc.add_text(summary, "Plants store the energy of sunlight as chemical energy.", box(64, 150, 780, 70))
    long = doc.add_slide(title="Inside the chloroplast")
    heading(doc, long, "Inside the chloroplast")
    doc.add_text(long, "The light reactions happen in the thylakoid membranes. " + " ".join([
        "Chlorophyll absorbs red and blue light and passes the energy to a reaction centre.",
        "Water is split there, which releases the oxygen we breathe.",
        "Electrons then move along a chain of proteins and pump protons across the membrane.",
        "The gradient drives ATP synthase, and the last carrier loads NADPH for the Calvin cycle.",
        "Both molecules are spent in the stroma to fix carbon dioxide into sugar."]), box(64, 130, 800, 370), style={"font_size": 22})
    compare = doc.add_slide(title="Two stages")
    heading(doc, compare, "Two stages")
    doc.add_text(compare, "Light reactions: make ATP and NADPH", box(90, 190, 390, 130), style={"font_size": 24})
    doc.add_text(compare, "Calvin cycle: uses them to make sugar", box(330, 250, 390, 130), style={"font_size": 24})
    return doc


DECKS = {"smart-business.spt": business, "smart-technical.spt": technical, "smart-educational.spt": educational}


if __name__ == "__main__":
    for name, build in DECKS.items():
        build().save(HERE / name, overwrite=True)
        print(HERE / name)
