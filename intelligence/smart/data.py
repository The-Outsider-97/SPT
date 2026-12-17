"""Smart Data: chart and table checks, chart-type advice, and proposals that link existing views to a shared dataset."""
from __future__ import annotations

import re
from uuid import NAMESPACE_URL, uuid5

from src.utils.presentation_formats import spt_charts, spt_datasets as D

from ..context import thaw
from ..proposals import Change, Draft, Finding

TIME_LIKE = re.compile(r"^(?:(?:19|20)\d{2}|Q[1-4](?:\s*(?:19|20)?\d{2})?|jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)", re.I)
NUMBER = re.compile(r"-?(?:0|[1-9]\d*)(?:\.\d+)?\Z")


def describe(payload):
    """A deterministic description of what a chart shows, with the method stated."""
    kind = payload.get("chart_type", "column")
    base = spt_charts.summary({k: v for k, v in payload.items() if k != "alt_summary"})
    if kind == "scatter":
        return base
    parts = [base]
    cats = payload.get("categories", [])
    for item in payload["series"][:4]:
        values = item.get("values", [])
        if len(values) < 2 or len(cats) < len(values):
            continue
        low, high = min(range(len(values)), key=values.__getitem__), max(range(len(values)), key=values.__getitem__)
        unit = f" {item['unit']}" if item.get("unit") else ""
        parts.append(f"{item.get('name') or 'Values'}: highest {D.display(values[high])}{unit} ({cats[high]}), lowest {D.display(values[low])}{unit} ({cats[low]}).")
    return " ".join(parts)[:1000]


def _recommend(payload):
    cats = payload.get("categories", [])
    series = payload["series"]
    kind = payload.get("chart_type", "column")
    ordered = len(cats) >= 4 and all(TIME_LIKE.match(c.strip()) for c in cats)
    values = series[0].get("values", [])
    if ordered and kind in ("pie", "donut", "radar"):
        return "line", "The categories are points in time. A line shows the order and the trend; this chart type hides both."
    if kind in ("pie", "donut") and len(values) > 6:
        return "bar", f"There are {len(values)} slices. Lengths on a common baseline are easier to compare than {len(values)} angles."
    if kind == "column" and (len(cats) > 10 or any(len(c) > 18 for c in cats)):
        return "bar", "The category labels are long or numerous. Horizontal bars give them room."
    return None


def _slug(name, taken):
    base = re.sub(r"[^A-Za-z0-9_]+", "_", name).strip("_").lower() or "column"
    if base[0].isdigit():
        base = "c_" + base
    key, n = base[:56], 2
    while key in taken:
        key, n = f"{base[:56]}_{n}", n + 1
    taken.add(key)
    return key


def _chart_dataset(element, document_id):
    p = element["payload"]
    cats, series = p.get("categories", []), p["series"]
    if p.get("chart_type") == "scatter" or not cats or any(len(s.get("values", [])) != len(cats) or not s.get("name") or "points" in s for s in series):
        return None
    taken = set()
    columns = [{"key": _slug("category", taken), "name": "Category", "type": "text"}]
    for s in series:
        columns.append({"key": _slug(s["name"], taken), "name": s["name"], "type": "number", **({"unit": s["unit"]} if s.get("unit") else {})})
    rows = [[c, *[s["values"][i] for s in series]] for i, c in enumerate(cats)]
    key = str(uuid5(NAMESPACE_URL, f"spt-dataset:{document_id}:{element['id']}"))
    return ({"id": key, "name": (p.get("title") or element["name"] or "Chart data")[:200], "columns": columns, "rows": rows},
            {"dataset": key, "category": columns[0]["key"], "series": [c["key"] for c in columns[1:]]})


def _table_dataset(element, document_id):
    rows = element["payload"]["rows"]
    if len(rows) < 2 or any(not isinstance(c, str) for r in rows for c in r):
        return None
    head, body = rows[0], rows[1:]
    taken, columns = set(), []
    values = [[] for _ in body]
    for i, title in enumerate(head):
        cells = [r[i] for r in body]
        numeric = all(c == "" or NUMBER.match(c) for c in cells) and any(c for c in cells)
        columns.append({"key": _slug(title, taken), "name": title, "type": "number" if numeric else "text"})
        for out, c in zip(values, cells):
            out.append((None if c == "" else float(c) if "." in c else int(c)) if numeric else c)
    key = str(uuid5(NAMESPACE_URL, f"spt-dataset:{document_id}:{element['id']}"))
    return ({"id": key, "name": (element["name"] or "Table data")[:200], "columns": columns, "rows": values},
            {"dataset": key, "columns": [c["key"] for c in columns]})


def _link_change(element, made, number, sid):
    if made is None:
        return None
    dataset, binding = made
    try:
        clean = D.validate_dataset(dataset)
        rebuilt = D.materialise(element, binding, clean)
    except Exception:                 # noqa: BLE001 - this view cannot be represented as a dataset; no offer is made
        return None
    before = element["payload"]
    same = (rebuilt["rows"] == before["rows"]) if element["kind"] == "table" else (
        rebuilt["categories"] == before.get("categories") and rebuilt["series"] == before["series"])
    if not same:
        return None                   # linking must not change a single number or label
    return Change(f"Slide {number}: keep the data of {element['name'] or element['kind']} as a shared dataset",
                  [{"op": "put_dataset", "dataset": dataset}, {"op": "bind_dataset", "element_id": element["id"], "binding": binding}],
                  f"{len(dataset['rows'])} rows, {len(dataset['columns'])} columns. Nothing on the slide changes; later edits to the dataset update this object.", slide_id=sid)


def analyze(doc, ctx, params):
    draft = Draft(limitations=["Summaries describe the plotted numbers. They do not establish causes."])
    linked = {u["element_id"]: (d, u) for d in (doc.datasets if hasattr(doc, "datasets") else []) for u in d["users"]}
    deck_scope = ctx.scope.kind == "deck"
    for slide in ctx.slides:
        sid, number = slide["id"], slide["number"]
        for frozen in ctx.targets(slide):
            e = thaw(frozen)
            if e["kind"] not in ("chart", "table"):
                continue
            name = e["name"] or e["kind"]
            if e["id"] in linked:
                dataset, user = linked[e["id"]]
                if not user["current"]:
                    draft.findings.append(Finding("warning", "data.stale", f"{name} no longer matches its dataset “{dataset['name']}” (version {dataset['version']}).", "measured", sid, e["id"]))
            elif deck_scope:
                made = (_chart_dataset if e["kind"] == "chart" else _table_dataset)(e, ctx.document_id)
                change = _link_change(e, made, number, sid)
                if change:
                    draft.changes.append(change)
            if e["kind"] != "chart":
                continue
            p = e["payload"]
            kind = p.get("chart_type", "column")
            units = sorted({s["unit"] for s in p["series"] if s.get("unit")})
            if len(units) > 1:
                draft.findings.append(Finding("warning", "data.mixed-units", f"{name} plots {', '.join(units)} on one scale.", "rule", sid, e["id"]))
            axes = p.get("axes", {})
            if kind in ("column", "bar", "area") and axes.get("y_min", 0) > 0:
                message = f"{name} starts its value axis at {axes['y_min']:g}. On a {kind} chart the lengths then exaggerate the differences."
                draft.findings.append(Finding("warning", "data.truncated-axis", message, "rule", sid, e["id"]))
                if not e["locked"]:
                    fixed = {**p, "axes": {k: v for k, v in axes.items() if k != "y_min"}}
                    draft.changes.append(Change(f"Slide {number}: start the axis of {name} at zero", [{"op": "update_element", "element_id": e["id"], "updates": {"payload": fixed}}], message, slide_id=sid))
            if kind in ("pie", "donut") and len(p["series"]) > 1:
                draft.findings.append(Finding("warning", "data.pie-series", f"{name} has {len(p['series'])} series, but a {kind} chart draws only the first.", "rule", sid, e["id"]))
            colors = [s["color"].lower() for s in p["series"] if s.get("color")]
            if len(colors) != len(set(colors)):
                draft.findings.append(Finding("warning", "data.same-color", f"Two series in {name} have the same colour.", "measured", sid, e["id"]))
            advice = _recommend(p)
            if advice:
                target, why = advice
                draft.findings.append(Finding("suggestion", "data.chart-type", f"{name}: {why}", "rule", sid, e["id"]))
                if not e["locked"]:
                    candidate = {k: v for k, v in p.items() if not (k == "hole" and target not in ("pie", "donut"))}
                    candidate["chart_type"] = target
                    try:
                        spt_charts.validate(candidate)
                    except Exception:     # noqa: BLE001
                        pass
                    else:
                        draft.changes.append(Change(f"Slide {number}: show {name} as a {target} chart", [{"op": "update_element", "element_id": e["id"], "updates": {"payload": candidate}}], why + " The numbers are unchanged.", slide_id=sid))
            alt = (e["accessibility"].get("alt_text") or "").strip()
            if len(alt) < 8 and e["id"] not in linked:
                text = describe(p)
                draft.findings.append(Finding("warning", "data.no-description", f"{name} has no useful description for people who cannot see it.", "rule", sid, e["id"]))
                if not e["locked"]:
                    draft.changes.append(Change(f"Slide {number}: describe {name}", [{"op": "update_element", "element_id": e["id"], "updates": {"accessibility": {**e["accessibility"], "alt_text": text}}}], text, slide_id=sid))
    return draft
