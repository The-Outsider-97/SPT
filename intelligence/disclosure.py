"""Text that leaves with a shared deck but is not on a slide: link addresses, dataset cells and file names."""
from __future__ import annotations

from applications.tools.errors import BadRequest

MAX_EXTRA = 20_000


def _links(value):
    if isinstance(value, dict):
        for key, item in value.items():
            if key in ("href", "url", "link") and isinstance(item, str):
                yield item
            elif isinstance(item, (dict, list)):
                yield from _links(item)
    elif isinstance(value, list):
        for item in value:
            yield from _links(item)


def extra_texts(doc, scope):
    """Blocks for the Privacy Agent beyond ``review.deck_texts``. ``scope`` is a review.Scope."""
    out = []

    def add(where, text, slide, element=None):
        if isinstance(text, str) and text.strip():
            if len(out) >= MAX_EXTRA:
                raise BadRequest("Too much linked data for one check. Try a slide or a selection.")
            out.append({"slide_id": slide["id"], "slide_number": slide["number"], "where": where,
                        "element_id": element, "entry": 0, "line": 0, "text": text, "offset": 0, "locked": False, "hidden": False})

    numbered = list(scope.slides(doc))
    for number, slide in numbered:
        place = {"id": slide["id"], "number": number}
        for element in slide["elements"]:
            for link in _links(element["payload"]):
                add("link", link, place, element["id"])
    if scope.kind == "deck" and numbered:
        first = {"id": numbered[0][1]["id"], "number": numbered[0][0]}
        for summary in doc.datasets:
            add("dataset", summary["name"], first)
            source = summary.get("source") or {}
            add("dataset", source.get("name"), first)
            dataset = doc.dataset(summary["id"])
            for column in dataset["columns"]:
                add("dataset", column["name"], first)
            for row in dataset["rows"]:
                for cell, column in zip(row, dataset["columns"]):
                    if column["type"] == "text":
                        add("dataset", cell, first)
    return out
