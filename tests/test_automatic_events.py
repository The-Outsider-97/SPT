"""Native-to-HTML authored contract and lifecycle integration for the demonstration."""
import pytest

from src.utils.presentation_formats.spt_container import FEATURES
from applications.spt.examples.make_automatic_events import automatic_deck
from applications.spt.share import show_data

pytestmark = pytest.mark.skipif("automatic-interactions-v1" not in FEATURES,
                                reason="requires paired native automatic event feature")


def test_export_contains_rules_and_exact_cue_duration_without_running_them():
    doc = automatic_deck()
    raw = doc.dumps()
    data = show_data(doc)
    first, second = data["slides"]
    assert [r["trigger"] for r in first["automatic"]] == [
        "slide_enter", "variable_change", "slide_leave", "cue_complete"]
    assert second["automatic"] == []
    assert first["segments"][1]["duration"] == pytest.approx(.4)
    assert first["segments"][1]["reduced_duration"] == pytest.approx(0)
    assert data["variables"][0]["default"] == 0
    assert doc.dumps() == raw


def test_native_example_lifecycle():
    doc = automatic_deck()
    now = [0.]
    show = doc.start_show(clock=lambda: now[0], reduced_motion=False)
    count = doc.session_variables[0]["id"]
    assert show.frame()["feedback"] == "Count changed."
    assert show.frame(presenter=True)["session_values"][count] == 1
    show.control("next")
    now[0] = 1.
    assert show.frame()["feedback"] == "Cue settled."
    show.control("next")
    assert show.frame()["feedback"] == "Departed."
    show.control("back")
    assert show.frame(presenter=True)["session_values"][count] == 2
    assert show.frame()["feedback"] == "Count changed."
