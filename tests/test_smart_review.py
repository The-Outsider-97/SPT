"""Smart authoring checks: native document integration plus deterministic edge cases."""
from uuid import NAMESPACE_URL, uuid5
from copy import deepcopy

import pytest

from applications.spt.outline import slides_from_text
from applications.spt.review import Scope, slide_checks
from applications.spt.smart_review import animation_findings, chart_findings, contrast_ratio, frame, scene_findings
from src.utils.spt import SPTDocument
from src.utils.presentation_formats.spt_timeline import validate_timeline


def box(x, y, w=100, h=60):
    return dict(x=x, y=y, width=w, height=h)


def test_rotated_frame_and_contrast_known_values():
    command = {"bounds": box(100, 50, 20, 10),
               "transform": dict(rotation=90, scale_x=2, scale_y=1, skew_x=0, skew_y=0)}
    assert frame(command) == pytest.approx((90, 50, 100, 90))
    assert contrast_ratio("#ffffff", "#000000") == pytest.approx(21)
    assert contrast_ratio("#777777", "#ffffff") == pytest.approx(4.478, abs=.001)
    assert contrast_ratio("#ff000080", "#ffffff") is None


def test_native_scoped_layout_review_is_read_only_and_uses_unselected_neighbours():
    doc = SPTDocument.new()
    sid = doc.query_slides()[0]["id"]
    target = doc.add_text(sid, "Target", box(-15, 20))
    neighbour = doc.add_text(sid, "Neighbour", box(20, 20))
    doc.apply([dict(op="update_element", element_id=target, updates={"locked": True})])
    before = doc.dumps()
    report = slide_checks(doc, Scope("selection", sid, frozenset({target})))
    assert not report["truncated"]
    layout = [f for f in report["findings"] if f["message"].startswith("Layout:")]
    assert len(layout) == 2
    assert all(f["element_id"] == target and f["locked"] for f in layout)
    assert any("outside" in f["message"] for f in layout)
    assert any("overlap" in f["message"] for f in layout)
    assert all(f["element_id"] != neighbour for f in report["findings"])
    assert doc.dumps() == before


def test_native_design_review_uses_resolved_solid_colors_but_not_covered_text():
    doc = SPTDocument.new()
    sid = doc.query_slides()[0]["id"]
    target = doc.add_text(sid, "Faint", box(50, 50), style={"color": "#aaaaaa"})
    report = slide_checks(doc, Scope("selection", sid, frozenset({target})))
    assert any(f["message"].startswith("Design:") for f in report["findings"])
    doc.add_shape(sid, box(45, 45, 110, 70), style={"fill": "#000000"})
    report = slide_checks(doc, Scope("selection", sid, frozenset({target})))
    assert not any(f["message"].startswith("Design:") for f in report["findings"])


def test_animated_off_canvas_origin_is_not_reported_as_unintentional():
    doc = SPTDocument.new()
    sid = doc.query_slides()[0]["id"]
    eid = doc.add_text(sid, "Entrance", box(-40, 30))
    slide = doc.slide_details(sid)
    scene = doc.compile_slide(sid, authored=True)
    # Scope/geometry test: the native authored scene is real. Only the
    # track metadata used by the exception is supplied here.
    slide["timeline"]["tracks"] = [{"target_id": eid}]
    assert not any("outside" in message for _, message in scene_findings(scene, slide))


def test_chart_findings_do_not_rewrite_values_or_units():
    payload = dict(chart_type="column", categories=["A", "A"],
                   series=[dict(name="Distance", unit="m", values=[3, 5]),
                           dict(name="Mass", unit="kg", values=[2])],
                   axes={"y_min": 1})
    original = deepcopy(payload)
    messages = list(chart_findings(payload))
    assert len(messages) == 4
    assert payload == original
    assert not list(chart_findings(dict(chart_type="line", categories=["A"],
                                       series=[dict(name="Rate", values=[2])])))


def test_animation_conflict_uses_real_native_preview_schedule():
    # A shorter with-previous track ends before the first track; a later
    # replacement starts after that shorter track, overlapping the first.
    obj = str(uuid5(NAMESPACE_URL, "obj"))

    def track(key, prop, order, trigger, duration):
        return dict(id=str(uuid5(NAMESPACE_URL, key)), target_id=obj, property=prop, order=order,
                    trigger=trigger, duration=duration, keyframes=[
                        dict(offset=0, value=0), dict(offset=1, value=1)])
    timeline = validate_timeline({"tracks": [
        track("first", "opacity", 0, "absolute", 4),
        track("short", "x", 1, "with-previous", 1),
        track("last", "opacity", 2, "after-previous", 2),
    ], "events": []}, object_ids={obj})
    findings = list(animation_findings({"timeline": timeline}))
    assert len(findings) == 1 and findings[0][0] == obj and "opacity" in findings[0][1]
    assert not list(animation_findings({"timeline": timeline}, {"other"}))


def test_outline_retains_link_destinations_tables_and_code_without_inventing_pages():
    code = "~~~python\n# not a slide heading\n    result = 5\n~~~"
    title = "# [Study](https://example.test/study)"
    row = "| Mass | 5 kg |"
    separator = "| --- | ---: |"
    source = "\n".join([title, row, separator, code])
    slides, truncated = slides_from_text(source, ".md", "File")
    assert not truncated and len(slides) == 1
    assert slides[0]["title"] == "Study"
    assert slides[0]["notes"] == [title, row, separator, code]
    assert "Mass – 5 kg" in slides[0]["lines"]
    assert not any("not a slide heading" in s["title"] for s in slides)


def test_long_continuation_titles_remain_within_the_existing_limit():
    title = "A" * 280
    pages, truncated = slides_from_text("# " + title + "\n" + "\n".join("- Item " + str(i) for i in range(20)), ".md", "File")
    assert not truncated and len(pages) > 1
    assert all(len(p["title"]) <= 240 for p in pages)
    assert pages[0]["notes"][0] == title


def test_scene_budget_is_explicit(monkeypatch):
    from applications.spt import review
    monkeypatch.setattr(review, "MAX_SCENE_OBJECTS", 0)
    doc = SPTDocument.new()
    sid = doc.query_slides()[0]["id"]
    doc.add_text(sid, "Content", box(20, 20))
    before = doc.dumps()
    assert slide_checks(doc, Scope("slide", sid))["truncated"]
    assert doc.dumps() == before
