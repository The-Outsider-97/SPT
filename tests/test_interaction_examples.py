"""Example decks exercise native runtime rather than app-specific implementations."""
import pytest

from src.utils.presentation_formats.spt_container import FEATURES
from applications.spt.examples.make_interaction_examples import quiz_deck, scenario_deck

pytestmark = pytest.mark.skipif("declarative-interactions-v1" not in FEATURES,
                                reason="requires paired native interaction feature")


def activate(doc, show, label):
    item = next(e for e in doc.slide_details(show.slide_id)["elements"]
                if e.get("action") and e["accessibility"]["alt_text"] == label)
    show.control("activate", target=item["id"])


def test_quiz():
    doc = quiz_deck()
    show = doc.start_show(reduced_motion=True)
    origin = show.slide_id
    before = doc.dumps()
    activate(doc,show,"See explanation")
    assert show.frame()["feedback"] == "Answer first."
    activate(doc,show,"Mutable default")
    assert show.frame()["feedback"] == "Try again."
    activate(doc,show,"Dataset snapshot")
    assert show.frame()["feedback"] == "Correct!"
    activate(doc,show,"Dataset snapshot")
    assert show.frame()["feedback"] == "Already answered."
    activate(doc,show,"See explanation")
    assert show.slide_id != origin
    activate(doc,show,"Return to question")
    assert show.slide_id == origin
    assert doc.dumps() == before


def test_scenario():
    doc = scenario_deck()
    show = doc.start_show(reduced_motion=True)
    before = doc.dumps()
    records = {v["name"]:v["id"] for v in doc.session_variables}
    for label, a, b in (("0%",40,80),("50%",65,70),("100%",90,60)):
        activate(doc,show,label)
        values=show.frame(presenter=True)["session_values"]
        assert values[records["Score A"]] == a
        assert values[records["Score B"]] == b
    assert doc.dumps() == before
