"""Generate editable SPT quiz and weighted decision examples from native objects."""
from pathlib import Path
from uuid import uuid4

from src.utils.spt import SPTDocument


def uid():
    return str(uuid4())


def lit(value):
    return {"literal": value}


def var(key):
    return {"var": key}


def expr(op, *args):
    return {"op": op, "args": list(args)}


def sequence(steps, **extra):
    return dict(kind="sequence", trigger="activate", steps=steps, **extra)


def text(doc, slide, label, x, y, w, h=45, size=22):
    return doc.add_text(slide, label, dict(x=x, y=y, width=w, height=h),
                        style={"font_size": size, "color": "#174d5b"})


def button(doc, slide, label, x, y, w=230):
    return doc.add_shape(slide, dict(x=x, y=y, width=w, height=60), text=label,
                         alt_text=label, style={"fill": "#174d5b", "color": "#ffffff", "font_size": 20})


def action(obj, steps, **extra):
    return dict(op="set_object_action", element_id=obj, action=sequence(steps, **extra))


def bind(obj, **binding):
    return dict(op="set_session_binding", element_id=obj, binding=binding)


def feedback(message):
    return dict(op="feedback", value=lit(message))


def quiz_deck():
    doc = SPTDocument.new("Interactive quiz")
    q = doc.query_slides()[0]["id"]
    details = doc.add_slide("Explanation")
    score, answered = uid(), uid()
    text(doc, q, "Knowledge check", 55, 35, 850, 65, 38)
    text(doc, q, "Which input is read-only during a presentation?", 55, 115, 850)
    wrong = button(doc, q, "Mutable default", 55, 185, 350)
    correct = button(doc, q, "Dataset snapshot", 425, 185, 350)
    text(doc, q, "Score (out of 1):", 55, 275, 300)
    result = text(doc, q, "0", 365, 275, 120)
    done = text(doc, q, "Answer recorded.", 55, 335, 350)
    more = button(doc, q, "See explanation", 55, 405, 350)
    text(doc, details, "Why a snapshot?", 55, 40, 850, 70, 38)
    text(doc, details, "A session receives a read-only value from the authored dataset.", 55, 130, 850, 80)
    text(doc, details, "Mutable session variables can change without rewriting that source.", 55, 240, 850, 80)
    back = button(doc, details, "Return to question", 55, 405, 350)
    doc.apply([
        dict(op="update_slide", slide_id=q, updates={"title":"Question"}),
        dict(op="update_slide", slide_id=details, updates={"hidden":True}),
        dict(op="set_session_variables", variables=[
            dict(id=score, name="Score", type="number", default=0, min=0, max=1),
            dict(id=answered, name="Answered", type="boolean", default=False)]),
        action(wrong, [feedback("Try again.")], condition=expr("not",var(answered)),
               else_steps=[feedback("Already answered.")]),
        action(correct, [dict(op="set",variable=score,value=lit(1)),
                         dict(op="set",variable=answered,value=lit(True)),feedback("Correct!")],
               condition=expr("not",var(answered)),else_steps=[feedback("Already answered.")]),
        bind(result,text=var(score)), bind(done,visible=var(answered)),
        action(more,[dict(op="dismiss_feedback"),dict(op="navigate",slide_id=details)],
               condition=var(answered),else_steps=[feedback("Answer first.")]),
        action(back,[dict(op="return")]),
    ])
    return doc


def scenario_deck():
    doc = SPTDocument.new("Weighted scenario comparison")
    slide = doc.query_slides()[0]["id"]
    ds, weight, aq, ae, bq, be, sa, sb = [uid() for _ in range(8)]
    def source(key, name, column, row):
        return dict(id=key,name=name,type="number",source=dict(dataset=ds,column=column,row=row))
    def weighted(q,e):
        return expr("add",expr("multiply",var(weight),var(q)),
                    expr("multiply",expr("subtract",lit(1),var(weight)),var(e)))
    dataset = dict(id=ds,name="Illustrative normalized criteria",
                   columns=[dict(key="quality",name="Quality",type="number"),
                            dict(key="economy",name="Economy",type="number")],
                   rows=[[90,40],[60,80]])
    records = [dict(id=weight,name="Quality weight",type="number",default=0.5,min=0,max=1),
               source(aq,"A quality","quality",0),source(ae,"A economy","economy",0),
               source(bq,"B quality","quality",1),source(be,"B economy","economy",1),
               dict(id=sa,name="Score A",type="number",derived=weighted(aq,ae)),
               dict(id=sb,name="Score B",type="number",derived=weighted(bq,be))]
    ops = [dict(op="put_dataset",dataset=dataset),dict(op="set_session_variables",variables=records)]
    text(doc,slide,"Compare options",55,25,850,65,38)
    text(doc,slide,"Illustrative scores /100: A (quality 90, economy 40); B (60, 80).",55,95,850,42,19)
    text(doc,slide,"Quality weight:",55,155,230)
    ops.append(bind(text(doc,slide,"0.5",290,155,120),text=var(weight)))
    for i,w in enumerate((0,.25,.5,.75,1)):
        obj=button(doc,slide,f"{w:.0%}",55+i*170,215,145)
        ops.append(action(obj,[dict(op="set",variable=weight,value=lit(w))]))
    for y,key,label,default,color in ((310,sa,"Option A",65,"#174d5b"),(395,sb,"Option B",70,"#966332")):
        text(doc,slide,label,55,y,140)
        ops.append(bind(text(doc,slide,str(default),770,y,120),text=var(key)))
        for segment in range(1,11):
            obj=doc.add_shape(slide,dict(x=200+(segment-1)*55,y=y+5,width=48,height=34),
                              style={"fill":color})
            ops.append(bind(obj,visible=expr("ge",var(key),lit(segment*10))))
    text(doc,slide,"Weighted sum; economy weight = 1 − quality weight. Bars use 10-point steps.",55,475,850,40,17)
    doc.apply(ops)
    return doc


if __name__ == "__main__":
    for name, builder in (("interaction-quiz.spt",quiz_deck),("interaction-scenario.spt",scenario_deck)):
        path = Path(__file__).with_name(name)
        path.write_bytes(builder().dumps())
        print(path)
