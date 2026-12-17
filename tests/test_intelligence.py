"""SPT 01/02: scoped proposals and the deterministic smart tools, against real native documents."""
from types import SimpleNamespace
from uuid import uuid4

import pytest

from applications.spt.intelligence import capabilities as C, context as X, proposals as P
from applications.spt.intelligence.policy import Policy
from applications.spt.intelligence.smart import layout as L, narrative as N
from applications.tools.errors import BadRequest, Conflict, DependencyMissing
from src.utils.spt import SPTDocument


def box(x, y, w=200, h=80):
    return {"x": x, "y": y, "width": w, "height": h}


def fresh():
    doc = SPTDocument.new("Deck")
    return doc, doc.query_slides()[0]["id"]


def run(doc, capability, scope=None, **params):
    scope = X.Scope.parse(scope or {"kind": "deck"})
    cap = C.get(capability, scope)
    ctx = X.project(doc, scope, notes=True)
    return cap, ctx, cap.analyze(doc, ctx, params)


def accept(doc, change):
    doc.apply(change.operations, expected_revision=doc.revision)


def codes(draft):
    return {f.code for f in draft.findings}


def element(doc, sid, eid):
    return next(e for e in doc.slide_details(sid)["elements"] if e["id"] == eid)


def lock(doc, eid):
    doc.apply([{"op": "update_element", "element_id": eid, "updates": {"locked": True}}])


# ------------------------------------------------------------------------------------------------------------ layout
def test_alignment_is_offered_and_fixes_a_near_miss():
    doc, sid = fresh()
    a = doc.add_text(sid, "One", box(100, 100))
    b = doc.add_text(sid, "Two", box(105, 300))
    _, _, draft = run(doc, "layout.arrange")
    assert "layout.near-miss" in codes(draft)
    change = next(c for c in draft.changes if "Line up" in c.title)
    accept(doc, change)
    assert element(doc, sid, a)["bounds"]["x"] == element(doc, sid, b)["bounds"]["x"]


def test_overlap_alternative_removes_the_overlap():
    doc, sid = fresh()
    a = doc.add_text(sid, "One", box(100, 100, 300, 120))
    b = doc.add_text(sid, "Two", box(250, 150, 300, 120))
    _, _, draft = run(doc, "layout.arrange")
    change = next(c for c in draft.changes if "Separate" in c.title)
    accept(doc, change)
    one, two = (L.Box.of(element(doc, sid, e)["bounds"]) for e in (a, b))
    assert one.cut(two) <= 4


def test_a_locked_object_is_never_moved():
    doc, sid = fresh()
    a = doc.add_text(sid, "Pinned", box(100, 100, 300, 120))
    doc.add_text(sid, "Free", box(250, 150, 300, 120))
    lock(doc, a)
    _, _, draft = run(doc, "layout.arrange")
    assert draft.changes
    for change in draft.changes:
        assert all(op["element_id"] != a for op in change.operations)


def test_objects_outside_the_selection_stay():
    doc, sid = fresh()
    a = doc.add_text(sid, "One", box(100, 100, 300, 120))
    b = doc.add_text(sid, "Two", box(250, 150, 300, 120))
    _, _, draft = run(doc, "layout.arrange", {"kind": "selection", "slide_ids": [sid], "element_ids": [b]})
    assert draft.changes
    assert {op["element_id"] for c in draft.changes for op in c.operations} == {b}


def test_absolute_position_animation_pins_an_object():
    doc, sid = fresh()
    doc.add_text(sid, "One", box(100, 100, 300, 120))
    b = doc.add_text(sid, "Two", box(250, 150, 300, 120))
    doc.apply([{"op": "add_animation", "slide_id": sid, "track": {
        "id": str(uuid4()), "target_id": b, "property": "x", "trigger": "on-click", "delay": 0, "duration": 1, "repeat": 1, "order": 0,
        "keyframes": [{"offset": 0, "value": 250, "easing": "linear"}, {"offset": 1, "value": 500, "easing": "linear"}]}}])
    _, _, draft = run(doc, "layout.arrange")
    assert all(op["element_id"] != b for c in draft.changes for op in c.operations)


def test_text_overflow_is_reported_with_its_basis():
    doc, sid = fresh()
    doc.add_text(sid, "A fairly long sentence that cannot possibly fit. " * 12, box(100, 100, 180, 40))
    _, _, draft = run(doc, "layout.arrange")
    finding = next(f for f in draft.findings if f.code == "layout.text-overflow")
    assert finding.basis in ("font metrics", "heuristic") and finding.data["needed"] > 40


def test_infeasible_margins_are_reported_without_relaxing_anything():
    doc, sid = fresh()
    wide = X.project(doc, X.Scope.parse({"kind": "deck"})).canvas["width"]
    doc.add_text(sid, "Edge to edge", box(2, 100, wide - 4, 100))
    _, _, draft = run(doc, "layout.arrange")
    assert "layout.infeasible" in codes(draft)
    assert not draft.changes


def test_alternatives_for_one_slide_share_a_group_and_are_deterministic():
    doc, sid = fresh()
    for x, y in ((100, 100), (106, 160), (300, 130), (333, 340)):
        doc.add_text(sid, "Item", box(x, y, 260, 110))
    first = run(doc, "layout.arrange")[2]
    second = run(doc, "layout.arrange")[2]
    assert [(c.title, c.operations) for c in first.changes] == [(c.title, c.operations) for c in second.changes]
    assert len(first.changes) >= 2 and len({c.group for c in first.changes}) == 1


def test_title_positions_are_compared_within_a_layout():
    doc, sid = fresh()
    ids = [sid] + [doc.add_slide(title=f"S{n}") for n in range(3)]
    titles = []
    for n, s in enumerate(ids):
        eid = doc.add_text(s, f"Title {n}", box(60, 40 if n else 90, 600, 60))
        e = element(doc, s, eid)
        doc.apply([{"op": "update_element", "element_id": eid, "updates": {"accessibility": {**e["accessibility"], "role": "title"}}}])
        titles.append(eid)
    _, _, draft = run(doc, "layout.titles")
    assert len(draft.changes) == 1
    accept(doc, draft.changes[0])
    assert element(doc, sid, titles[0])["bounds"]["y"] == 40


# ------------------------------------------------------------------------------------------------------------ design
def styled(doc, sid, text, **style):
    eid = doc.add_text(sid, text, box(100, 100, 400, 100))
    doc.apply([{"op": "update_element", "element_id": eid, "updates": {"style": style}}])
    return eid


def test_low_contrast_is_measured_and_the_fix_passes():
    doc, sid = fresh()
    eid = styled(doc, sid, "Faint", color="#dddddd", font_size=14)
    doc.apply([{"op": "update_slide", "slide_id": sid, "updates": {"background": {"fill": "#ffffff"}}}])
    _, _, draft = run(doc, "design.review")
    finding = next(f for f in draft.findings if f.code == "design.contrast")
    assert finding.data["ratio"] < 4.5
    accept(doc, next(c for c in draft.changes if "contrast" in c.title))
    assert "design.contrast" not in codes(run(doc, "design.review")[2])


def test_contrast_over_another_object_is_left_for_manual_review():
    doc, sid = fresh()
    doc.add_shape(sid, box(50, 50, 600, 400), shape="ellipse")
    styled(doc, sid, "Over a shape", color="#dddddd")
    _, _, draft = run(doc, "design.review")
    assert "design.contrast-unknown" in codes(draft) and "design.contrast" not in codes(draft)


def test_linking_a_hand_typed_theme_colour_changes_nothing_visible():
    doc, sid = fresh()
    accent = doc.theme["colors"]["accent1"]
    eid = styled(doc, sid, "Accent", color=accent)
    before = doc.compile_slide(sid, authored=True)["commands"][0]["style"]["color"]
    _, _, draft = run(doc, "design.review")
    accept(doc, next(c for c in draft.changes if "link" in c.title))
    assert element(doc, sid, eid)["style"]["color"] == "@accent1"
    assert doc.compile_slide(sid, authored=True)["commands"][0]["style"]["color"].lower() == before.lower()


def test_brand_rules_round_trip_and_drive_findings():
    doc, sid = fresh()
    styled(doc, sid, "Off brand", color="#ff00ff", font_family="Comic Sans MS")
    _, _, draft = run(doc, "design.brand", colors=["#112233", "#ffffff"], fonts=["Inter"])
    accept(doc, draft.changes[0])
    assert doc.theme["brand"]["fonts"] == ["Inter"]
    assert {"design.brand-color", "design.font"} <= codes(run(doc, "design.review")[2])


def test_palette_variants_touch_only_theme_colours():
    doc, sid = fresh()
    doc.add_text(sid, "Body", box(100, 100))
    _, _, draft = run(doc, "design.variants")
    assert draft.changes and {c.group for c in draft.changes} == {"theme-variant"}
    for change in draft.changes:
        with doc.snapshot() as copy:
            copy.apply(change.operations)
            assert copy.slide_details(sid) == doc.slide_details(sid)
            assert {k: v for k, v in copy.theme.items() if k != "colors"} == {k: v for k, v in doc.theme.items() if k != "colors"}


# --------------------------------------------------------------------------------------------------------- animation
def test_click_reveal_uses_native_effects_in_reading_order():
    doc, sid = fresh()
    ids = [doc.add_text(sid, t, box(100, 100 + 120 * n)) for n, t in enumerate(("One", "Two", "Three"))]
    _, _, draft = run(doc, "animation.review")
    accept(doc, next(c for c in draft.changes if "one click at a time" in c.title))
    tracks = sorted(doc.slide_details(sid)["timeline"]["tracks"], key=lambda t: t["order"])
    assert [t["target_id"] for t in tracks] == ids
    assert {t["trigger"] for t in tracks} == {"on-click"}


def test_stagger_has_one_click_and_increasing_delays():
    doc, sid = fresh()
    for n in range(3):
        doc.add_text(sid, "Item", box(100, 100 + 120 * n))
    _, _, draft = run(doc, "animation.review")
    accept(doc, next(c for c in draft.changes if "staggered" in c.title))
    tracks = sorted(doc.slide_details(sid)["timeline"]["tracks"], key=lambda t: t["order"])
    assert [t["trigger"] for t in tracks] == ["on-click", "with-previous", "with-previous"]
    assert [t["delay"] for t in tracks] == [0, 0.15, 0.3]


def test_connected_shapes_are_offered_as_a_process_in_flow_order():
    doc, sid = fresh()
    a = doc.add_shape(sid, box(600, 200, 140, 80), alt_text="second step")
    b = doc.add_shape(sid, box(100, 200, 140, 80), alt_text="first step")
    doc.apply([{"op": "insert_connector", "slide_id": sid, "start": {"element_id": b, "anchor": "right"}, "end": {"element_id": a, "anchor": "left"}}])
    edge = next(e["id"] for e in doc.slide_details(sid)["elements"] if e["kind"] == "connector")
    _, _, draft = run(doc, "animation.review")
    change = next(c for c in draft.changes if "process" in c.title)
    assert [op["element_id"] for op in change.operations] == [b, edge, a]


def test_locked_objects_get_no_effects():
    doc, sid = fresh()
    a = doc.add_text(sid, "One", box(100, 100))
    doc.add_text(sid, "Two", box(100, 250))
    doc.add_text(sid, "Three", box(100, 400))
    lock(doc, a)
    _, _, draft = run(doc, "animation.review")
    assert draft.changes and all(op["element_id"] != a for c in draft.changes for op in c.operations)


def test_competing_effects_are_reported():
    doc, sid = fresh()
    a = doc.add_text(sid, "One", box(100, 100))
    def track(prop, order, trigger, duration, low, high):
        return {"id": str(uuid4()), "target_id": a, "property": prop, "order": order, "trigger": trigger, "delay": 0, "duration": duration, "repeat": 1,
                "keyframes": [{"offset": 0, "value": low, "easing": "linear"}, {"offset": 1, "value": high, "easing": "linear"}]}
    doc.apply([{"op": "set_animation_sequence", "slide_id": sid, "tracks": [
        track("opacity", 0, "absolute", 4, 0, 1), track("x", 1, "with-previous", 1, 100, 300), track("opacity", 2, "after-previous", 2, 1, 0)]}])
    assert "animation.conflict" in codes(run(doc, "animation.review")[2])


def test_duration_normalisation_keeps_order_triggers_and_targets():
    doc, sid = fresh()
    ids = [doc.add_text(sid, "Item", box(100, 100 + 120 * n)) for n in range(3)]
    doc.apply([{"op": "add_effect", "slide_id": sid, "element_id": e, "effect": "fade-in", "trigger": "on-click", "duration": d}
               for e, d in zip(ids, (0.3, 0.6, 2.0))])
    before = doc.slide_details(sid)["timeline"]["tracks"]
    _, _, draft = run(doc, "animation.review")
    accept(doc, next(c for c in draft.changes if "one duration" in c.title))
    after = doc.slide_details(sid)["timeline"]["tracks"]
    assert {t["duration"] for t in after} == {0.6}
    strip = lambda ts: [{k: v for k, v in t.items() if k != "duration"} for t in ts]
    assert strip(after) == strip(before)


# --------------------------------------------------------------------------------------------------------- narrative
SOURCE = """# Quarterly review
Revenue grew 12.5% to 4.2 million in 2026.

## Costs
Hosting cost 310 EUR a month. See [the invoice](https://example.com/i).

## Next steps
- Renegotiate the contract before 31 March.
"""


def test_outline_maps_each_slide_to_its_source_and_keeps_every_number():
    slides, truncated = N.outline(SOURCE, ".md", "review", N.brief_of({"duration_minutes": 6}))
    assert not truncated
    by_title = {s["title"]: s for s in slides}
    assert by_title["Costs"]["source"]["extracted_line"] == 4
    assert by_title["Next steps"]["role"] == "conclusion"
    assert abs(sum(s["seconds"] for s in slides) - 360) <= len(slides)
    assert N.fidelity(SOURCE, slides)["missing_count"] == 0


def test_fidelity_reports_a_number_that_did_not_survive():
    slides, _ = N.outline(SOURCE, ".md", "review", N.brief_of({}))
    for slide in slides:
        slide["lines"] = [l.replace("12.5%", "about an eighth") for l in slide["lines"]]
        slide["notes"] = []
    assert "12.5%" in N.fidelity(SOURCE, slides)["numbers_missing"]


@pytest.mark.parametrize("source,proposed,clean", [
    ("It costs 12.5% more.", "The price is 12.5% higher.", True), ("It costs 12.5% more.", "It costs 15% more.", False),
    ("Run for 10 km.", "Run for 10 m.", False), ('She said "ship it on Friday".', "She asked to ship it at the end of the week.", False),
    ("Geen cijfers hier.", "Hier geen cijfers.", True)])
def test_protected_values_in_a_rewording(source, proposed, clean):
    assert (not N.protected_differences(source, proposed)) is clean


def test_loss_report_names_what_text_extraction_cannot_carry():
    text = "| a | b |\n|---|---|\n| 1 | 2 |\n\n![chart](c.png)\n\n$$E=mc^2$$\n"
    kinds = {r["kind"] for r in N.loss_report(text, ".md", partial=True)}
    assert {"table", "image", "equation", "partial"} <= kinds


def test_conflicting_figures_across_slides_are_flagged_for_review():
    doc, sid = fresh()
    doc.add_text(sid, "Customer retention for the year was 91% across regions.", box(80, 100, 700, 80))
    other = doc.add_slide(title="Again")
    doc.add_text(other, "Customer retention for the year was 87% across regions.", box(80, 100, 700, 80))
    assert "narrative.conflicting-numbers" in codes(run(doc, "narrative.review")[2])


def test_long_paragraph_moves_to_notes_word_for_word():
    doc, sid = fresh()
    long = "This opening sentence stays on the slide. " + "Then a great deal more explanation follows here. " * 10
    eid = doc.add_text(sid, long.strip(), box(80, 100, 700, 300))
    _, _, draft = run(doc, "narrative.review")
    accept(doc, next(c for c in draft.changes if "speaker notes" in c.title))
    detail = doc.slide_details(sid)
    assert long.strip() in detail["notes"]
    shown = element(doc, sid, eid)["payload"]["paragraphs"]
    assert "".join(r["text"] for r in shown[0]["runs"]) == "This opening sentence stays on the slide."


def test_split_keeps_every_line_exactly_once():
    doc, sid = fresh()
    lines = [f"Point number {n} of the list" for n in range(12)]
    doc.add_text(sid, "\n".join(lines), box(80, 100, 700, 400))
    _, _, draft = run(doc, "narrative.review")
    accept(doc, next(c for c in draft.changes if "split" in c.title))
    got = []
    for row in doc.query_slides(limit=None):
        for e in doc.slide_details(row["id"])["elements"]:
            got += ["".join(r["text"] for r in p["runs"]) for p in e["payload"]["paragraphs"]]
    assert got == lines


def test_conclusion_in_the_wrong_place_can_be_moved_last():
    doc, sid = fresh()
    end = doc.add_slide(title="Conclusion")
    for n in range(3):
        doc.add_slide(title=f"Detail {n}")
    _, _, draft = run(doc, "narrative.review")
    accept(doc, next(c for c in draft.changes if "to the end" in c.title))
    assert doc.query_slides(limit=None)[-1]["id"] == end


# -------------------------------------------------------------------------------------------------------------- data
def chart(doc, sid, **options):
    return doc.add_chart(sid, [{"name": "Revenue", "values": [3, 5, 4], "unit": "EUR"}], box(100, 100, 500, 300),
                         categories=["North", "South", "East"], **options)


def test_an_existing_chart_can_become_a_shared_dataset_without_changing():
    doc, sid = fresh()
    eid = chart(doc, sid, alt_text="Revenue by region")
    before = element(doc, sid, eid)["payload"]
    _, _, draft = run(doc, "data.review")
    accept(doc, next(c for c in draft.changes if "shared dataset" in c.title))
    assert element(doc, sid, eid)["payload"] == before
    assert doc.datasets[0]["users"][0]["element_id"] == eid


def test_a_table_is_linked_only_if_every_cell_survives_exactly():
    doc, sid = fresh()
    doc.add_table(sid, [["Item", "Price"], ["Pen", "1.50"], ["Ink", "2"]], box(100, 100, 500, 200))
    assert not [c for c in run(doc, "data.review")[2].changes if "shared dataset" in c.title]
    doc2, sid2 = fresh()
    doc2.add_table(sid2, [["Item", "Count"], ["Pen", "15"], ["Ink", "2"]], box(100, 100, 500, 200))
    assert [c for c in run(doc2, "data.review")[2].changes if "shared dataset" in c.title]


def test_truncated_axis_is_flagged_and_fixed():
    doc, sid = fresh()
    eid = chart(doc, sid, alt_text="Revenue by region")
    payload = element(doc, sid, eid)["payload"]
    doc.apply([{"op": "update_element", "element_id": eid, "updates": {"payload": {**payload, "axes": {"y_min": 2.5}}}}])
    _, _, draft = run(doc, "data.review")
    accept(doc, next(c for c in draft.changes if "at zero" in c.title))
    assert "y_min" not in element(doc, sid, eid)["payload"].get("axes", {})


def test_a_description_states_the_extremes():
    doc, sid = fresh()
    eid = chart(doc, sid, alt_text="placeholder description")
    doc.apply([{"op": "update_element", "element_id": eid, "updates": {"accessibility": {"role": "chart", "alt_text": "x"}}}])
    _, _, draft = run(doc, "data.review")
    change = next(c for c in draft.changes if "describe" in c.title)
    assert "highest 5 EUR (South)" in change.detail and "lowest 3 EUR (North)" in change.detail


# ------------------------------------------------------------------------------- proposals: scope, approval, commit
class Deck:
    """The parts of the app's deck session the proposal lifecycle needs."""

    def __init__(self, doc):
        self.document, self.generation, self.stored, self.applied = doc, "g1", {}, []

    def check(self, data):
        if data.get("generation") != self.generation or data.get("revision") != self.document.revision:
            raise Conflict("stale")

    def remember(self, version, kind, value):
        self.stored[value["id"]] = {**value, "digest": X.digest(value)}

    def proposal(self, data, kind, key):
        found = self.stored.get(data.get(key))
        if found is None:
            raise Conflict("gone")
        self.check(data)
        return found

    def apply_assistant(self, proposal, operations, kind, actor, provenance=None):
        self.document.apply(operations, expected_revision=self.document.revision)
        self.stored.clear()
        self.applied.append((kind, actor, provenance))
        return "event", "applied"


@pytest.fixture
def published():
    doc, sid = fresh()
    for n, t in enumerate(("One", "Two", "Three")):
        doc.add_text(sid, t, box(100, 100 + 120 * n))
    deck = Deck(doc)
    version = {"generation": "g1", "revision": doc.revision}
    cap, ctx, draft = run(doc, "animation.review")
    public = P.publish(deck, version, cap, ctx.scope, draft, policy=Policy())
    data = {**version, "proposal_id": public["id"], "changes": [public["changes"][0]["id"]]}
    return deck, public, data


def test_preview_changes_nothing(published):
    deck, _, data = published
    before, revision = deck.document.slide_details(deck.document.query_slides()[0]["id"]), deck.document.revision
    result = P.preview(deck, data, Policy())
    assert len(result["diff"]["timeline"]) == 3 and result["scenes"]
    assert deck.document.revision == revision and deck.document.slide_details(before["id"]) == before


def test_apply_needs_the_approval_of_that_exact_selection(published):
    deck, public, data = published
    approval = P.preview(deck, data, Policy())["approval"]
    other = {**data, "changes": [public["changes"][1]["id"]], "approval": approval}
    with pytest.raises(Conflict, match="does not match"):
        P.apply(deck, other, Policy())
    with pytest.raises(Conflict, match="does not match"):
        P.apply(deck, {**data, "approval": "0" * 64}, Policy())
    revision = deck.document.revision
    P.apply(deck, {**data, "approval": approval}, Policy())
    assert deck.document.revision == revision + 1
    deck.document.undo()
    assert not deck.document.slide_details(deck.document.query_slides()[0]["id"])["timeline"]["tracks"]


def test_alternatives_cannot_be_combined(published):
    deck, public, data = published
    both = [c["id"] for c in public["changes"] if c["group"]][:2]
    with pytest.raises(BadRequest, match="alternatives"):
        P.preview(deck, {**data, "changes": both}, Policy())


def test_a_replay_is_refused(published):
    deck, _, data = published
    approval = P.preview(deck, data, Policy())["approval"]
    P.apply(deck, {**data, "approval": approval}, Policy())
    with pytest.raises(Conflict):
        P.apply(deck, {**data, "approval": approval}, Policy())


def test_an_edit_after_the_preview_invalidates_it(published):
    deck, _, data = published
    approval = P.preview(deck, data, Policy())["approval"]
    deck.document.apply([{"op": "rename_presentation", "title": "Edited meanwhile"}])
    with pytest.raises(Conflict):
        P.apply(deck, {**data, "approval": approval}, Policy())


@pytest.mark.parametrize("operation,message", [
    ({"op": "remove_element", "element_id": "x"}, "may not contain"),
    ({"op": "update_element", "element_id": "LOCKED", "updates": {}}, "locked"),
    ({"op": "update_element", "element_id": "FREE", "updates": {}, "unlock": True}, "unlock"),
    ({"op": "update_element", "element_id": "OTHER", "updates": {}}, "outside"),
    ({"op": "update_element", "element_id": str(uuid4()), "updates": {}}, "not in the presentation"),
    ({"op": "set_theme", "theme": {}}, "may not contain")])
def test_publish_refuses_operations_outside_scope_locks_or_the_capability(operation, message):
    doc, sid = fresh()
    ids = {"FREE": doc.add_text(sid, "free", box(10, 10)), "LOCKED": doc.add_text(sid, "locked", box(10, 120))}
    second = doc.add_slide(title="Other")
    ids["OTHER"] = doc.add_text(second, "other", box(10, 10))
    lock(doc, ids["LOCKED"])
    operation = {**operation, **({"element_id": ids.get(operation["element_id"], operation["element_id"])} if "element_id" in operation else {})}
    scope = X.Scope.parse({"kind": "slide", "slide_ids": [sid]})
    cap = C.get("layout.arrange", scope)
    deck = Deck(doc)
    with pytest.raises(BadRequest, match=message):
        P.publish(deck, {"generation": "g1", "revision": doc.revision}, cap, scope, P.Draft(changes=[P.Change("x", [operation])]), policy=Policy())
    assert not deck.stored


def test_context_excludes_slides_outside_the_scope():
    doc, sid = fresh()
    doc.add_text(sid, "visible to the task", box(10, 10))
    other = doc.add_slide(title="Private")
    doc.add_text(other, "must not be projected", box(10, 10))
    ctx = X.project(doc, X.Scope.parse({"kind": "slide", "slide_ids": [sid]}))
    assert "must not be projected" not in repr(ctx) and "Private" not in repr(ctx)


# ------------------------------------------------------------------------------------------------------------ policy
def test_unknown_policy_value_is_not_the_permissive_one(monkeypatch):
    monkeypatch.setenv("SPT_AGENT_POLICY", "locla")
    assert Policy.from_environment().mode == "governed"


def test_governed_mode_fails_closed_without_a_runtime():
    with pytest.raises(DependencyMissing):
        Policy("governed").require_agents()


def test_agent_proposals_cannot_apply_when_governed_and_unenforced():
    doc, sid = fresh()
    doc.add_text(sid, "text", box(10, 10))
    deck = Deck(doc)
    version = {"generation": "g1", "revision": doc.revision}
    cap = SimpleNamespace(id="agent.test", version=1, operations=frozenset({"update_slide"}), agent=True)
    scope = X.Scope.parse({"kind": "deck"})
    public = P.publish(deck, version, cap, scope, P.Draft(changes=[P.Change("t", [{"op": "update_slide", "slide_id": sid, "updates": {"title": "A"}}])]), policy=Policy("governed"))
    data = {**version, "proposal_id": public["id"], "changes": [public["changes"][0]["id"]]}
    with pytest.raises(DependencyMissing):
        P.preview(deck, data, Policy("governed"))
    assert doc.revision == version["revision"]


# ---------------------------------------------------------------------------------------------------------- examples
@pytest.mark.parametrize("name,capability,expected", [
    ("smart-business.spt", "data.review", "data.truncated-axis"), ("smart-business.spt", "narrative.review", "narrative.conflicting-numbers"),
    ("smart-educational.spt", "design.review", "design.contrast"), ("smart-educational.spt", "narrative.review", "narrative.conclusion-position"),
    ("smart-educational.spt", "layout.arrange", "layout.overlap"), ("smart-technical.spt", "layout.arrange", "layout.near-miss")])
def test_shipped_examples_show_what_their_description_says(name, capability, expected):
    from pathlib import Path
    doc = SPTDocument.open(Path(__file__).resolve().parents[1] / "examples" / name)
    assert expected in codes(run(doc, capability)[2])


# ---------------------------------------------------------------------------------------------- Planning Agent record
def test_a_failed_optional_check_does_not_block_the_recorded_workflow():
    pytest.importorskip("src.agents.planning.revision_workflow")
    from applications.spt.intelligence.workflow import _Record
    record = _Record()
    if record.store is None:
        pytest.skip("the Planning Agent package is present but cannot run here")
    for step, error in (("read", None), ("outline", None), ("privacy", "DependencyMissing"), ("language", None), ("compose", None)):
        record.enter(step)
        record.leave(step, error=error)
    assert record.kind == "slai.planning.RevisionWorkflowStore"


def test_addresses_are_not_sent_to_the_proofreader():
    from applications.spt.intelligence.workflow import prose
    blocks = [{"text": "Write to mira.jansen@example.com for access."}, {"text": "See https://example.com/a?b=1 first."}, {"text": "www.example.com"}]
    assert [" ".join(b["text"].split()) for b in prose(blocks)] == ["Write to for access.", "See first."]
