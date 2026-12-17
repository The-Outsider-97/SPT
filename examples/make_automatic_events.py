"""Editable demonstration of native lifecycle and watched-variable rules."""
from pathlib import Path

from src.utils.spt import SPTDocument
from .make_interaction_examples import uid, lit, var, expr, text, button, bind, feedback


def automatic_deck():
    doc = SPTDocument.new("Automatic event demonstration")
    first = doc.query_slides()[0]["id"]
    second = doc.add_slide("Completion")
    count = uid()
    text(doc, first, "Automatic events", 55, 30, 850, 65, 38)
    text(doc, first, "Count (entry or button):", 55, 110, 340)
    label = text(doc, first, "0", 420, 110, 120)
    entry = text(doc, first, "Entry increments count", 55, 170, 390)
    watch = text(doc, first, "Count change sends feedback", 55, 220, 650)
    leave = text(doc, first, "Departure sends feedback", 55, 270, 650)
    cue = text(doc, first, "Cue complete", 55, 330, 650)
    manual = button(doc, first, "Increment count", 55, 405, 300)
    text(doc, second, "Departed first slide", 55, 40, 850, 70, 38)
    label2 = text(doc, second, "0", 55, 150, 140)
    def rule(owner, trigger, steps, **extra):
        return dict(op="set_object_action", element_id=owner,
                    action=dict(kind="sequence", trigger=trigger, steps=steps, **extra))
    increment = dict(op="set", variable=count, value=expr("add", var(count), lit(1)))
    doc.apply([
        dict(op="set_session_variables", variables=[dict(id=count,name="Count",type="number",default=0,min=0,max=100)]),
        bind(label,text=var(count)), bind(label2,text=var(count)),
        rule(entry,"slide_enter",[increment]),
        rule(watch,"variable_change",[feedback("Count changed.")],watch=count),
        rule(leave,"slide_leave",[feedback("Departed.")]),
        rule(cue,"cue_complete",[feedback("Cue settled.")]),
        rule(manual,"activate",[increment]),
        dict(op="add_animation",slide_id=first,track={"target_id":cue,"property":"opacity",
            "trigger":"on-click","duration":0.4,"keyframes":[{"offset":0,"value":0},{"offset":1,"value":1}]}),
    ])
    return doc


if __name__ == "__main__":
    path = Path(__file__).with_name("automatic-events.spt")
    path.write_bytes(automatic_deck().dumps())
    print(path)
