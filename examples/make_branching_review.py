"""Generate an editable branching review using only native SPT objects and actions.

Run from the paired SLAI checkout:
    python -m applications.spt.examples.make_branching_review
"""
from pathlib import Path

from src.utils.spt import SPTDocument


def make_deck():
    doc = SPTDocument.new("Shared technical review")
    first = doc.query_slides()[0]["id"]
    second = doc.add_slide("Structural review")
    detail = doc.add_slide("Shared detail")
    decision = doc.add_slide("Decision")
    ops = [dict(op="update_slide", slide_id=first, updates={"title": "Design review"}),
           dict(op="update_slide", slide_id=detail, updates={"hidden": True})]
    for sid, heading, body in (
        (first, "Design review", "Check the shared technical detail before progressing."),
        (second, "Structural review", "Open the same detail from a different origin."),
        (detail, "Shared detail", "The return action restores the actual origin, not a fixed slide."),
        (decision, "Decision", "Both reviews use one shared source. Record the decision separately."),
    ):
        doc.add_text(sid, heading, dict(x=55, y=50, width=850, height=70),
                     style={"font_size": 38, "font_weight": 700, "color": "#174d5b"})
        doc.add_text(sid, body, dict(x=55, y=145, width=850, height=110), style={"font_size": 23})
        if sid in (first, second, detail):
            label = "Return to previous visit" if sid == detail else "Open shared detail"
            obj = doc.add_shape(sid, dict(x=55, y=315, width=310, height=70),
                                text=label, alt_text=label, style={"fill": "#174d5b", "color": "#ffffff", "font_size": 20})
            ops.append(dict(op="set_object_action", element_id=obj, action={"kind": "return"})
                       if sid == detail else dict(op="set_slide_link", element_id=obj, target_slide_id=detail))
    for sid in (first, detail):
        obj = doc.add_text(sid, "Review cue", dict(x=55, y=425, width=500, height=50),
                           style={"font_size": 22, "color": "#174d5b"})
        ops.append(dict(op="add_animation", slide_id=sid, track={
            "target_id": obj, "property": "opacity", "trigger": "on-click",
            "duration": 0.4, "keyframes": [{"offset": 0, "value": 0}, {"offset": 1, "value": 1}],
        }))
    doc.apply(ops)
    return doc


if __name__ == "__main__":
    path = Path(__file__).with_name("branching-review-return.spt")
    path.write_bytes(make_deck().dumps())
    print(path)
