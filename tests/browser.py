"""Run with python -m applications.spt.tests.browser. Requires Node Playwright and Chrome."""
from contextlib import contextmanager
import argparse
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory
from threading import Thread

from PIL import Image
from applications.spt.server import make_server
from applications.spt import share
from src.utils.sdrw import SDRWDocument
from src.utils.spt import SPTDocument


@contextmanager
def serve(root, doc=None):
    server = make_server(doc or SPTDocument.new(), token="spt-browser-test", data_dir=root)
    thread = Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield server.base_url+"/?token=spt-browser-test"
    finally:
        server.shutdown()
        server.server_close()
        thread.join()


def review_deck():
    doc = SPTDocument.new("Review")
    first = doc.query_slides()[0]["id"]
    doc.add_shape(first, dict(x=90, y=80, width=410, height=200), text="This is an examplle.")
    second = doc.add_slide("Conclusion")
    doc.apply([dict(op="update_slide", slide_id=second, updates={"notes": ["Contact test@example.com"]})])
    return doc


def authoring_deck():
    doc = SPTDocument.new("Authoring qualification")
    first = doc.query_slides()[0]["id"]
    doc.add_shape(first, dict(x=90, y=100, width=240, height=150), text="Source", style={"fill": "#126754"})
    doc.add_shape(first, dict(x=390, y=100, width=240, height=150), text="Target", style={"fill": "#245abc"})
    doc.add_slide("Second")
    doc.add_slide("Third")
    return doc


def morph_deck():
    doc = SPTDocument.new("Morph workshop")
    first = doc.query_slides()[0]["id"]
    doc.add_shape(first, dict(x=90, y=140, width=200, height=180), style={"fill":"#126754"})
    doc.add_shape(first, dict(x=400, y=140, width=180, height=180), shape="ellipse", style={"fill":"#245abc"})
    doc.add_text(first, "O", dict(x=650, y=120, width=220, height=240), style={"font_size":170})
    second = doc.add_slide("After")
    doc.add_text(second, "A", dict(x=110, y=100, width=230, height=255), style={"font_size":180})
    doc.add_shape(second, dict(x=520, y=130, width=240, height=200), shape="triangle")
    return doc


def layer_deck():
    doc = SPTDocument.new("Persistent layer test")
    first = doc.query_slides()[0]["id"]
    second = doc.add_slide("Second")
    third = doc.add_slide("Third")
    for sid, words in ((first, "First slide"), (second, "Second slide"), (third, "Third slide")):
        doc.add_text(sid, words, dict(x=55, y=30, width=500, height=70))
    panel = doc.add_shape(first, dict(x=50, y=150, width=200, height=100), text="Persistent panel")
    decoration = doc.add_shape(first, dict(x=300, y=150, width=200, height=100), text="Decoration")
    link = doc.add_shape(first, dict(x=550, y=150, width=200, height=100), text="Open detail")
    doc.apply([dict(op="set_object_action", element_id=link, action={"slide_id":third}),
               dict(op="set_superimposed_layer", element_id=panel, mode="direct"),
               dict(op="set_superimposed_layer", element_id=decoration, mode="click_through"),
               dict(op="set_superimposed_layer", element_id=link, mode="direct")])
    return doc


def dynamic_deck():
    from src.utils.sgeo import SGEODocument
    from src.utils.presentation_formats.spt_models import DEFAULT_VIEW
    doc = layer_deck()
    first = doc.query_slides()[0]["id"]
    model = SGEODocument.new("Demonstration assembly")
    model.add_box(width=2, depth=1, height=3, name="Main body")
    model.add_box(width=1, depth=1, height=1, center=(2,0,0), name="Side body")
    eid = doc.add_native_embed(first, "sgeo", model.dumps(),
        dict(x=550,y=280,width=300,height=240), alt_text="Two-component demonstration model",
        view={"dynamic3d": DEFAULT_VIEW})
    doc.apply([dict(op="set_superimposed_layer", element_id=eid, mode="direct")])
    return doc


def run(agents=False):
    with TemporaryDirectory() as tmp:
        root = Path(tmp)
        script = str(Path(__file__).with_suffix(".cjs"))
        if agents:
            with serve(root, review_deck()) as url:
                subprocess.run(["node", script, url, str(root), "agents"], check=True, timeout=300)
            return
        drawing = SDRWDocument.new("Facade",unit="mm")
        drawing.add_polyline([(0,0),(60,110),(145,0)],closed=True)
        (root/"roof.sdrw").write_bytes(drawing.dumps())
        Image.new("RGB",(200,100),"#009a74").save(root/"garden.png")
        app = Path(__file__).parents[1]
        subprocess.run(["node", "--test", str(app/"tests"/"authoring_plans.mjs")], check=True, timeout=30)
        example = SPTDocument.open(app/"examples"/"authoring-motion.spt")
        html,_,_ = share.build(example,"web",options={},client_dir=app/"dist")
        (root/"courtyard.html").write_bytes(html)
        show = SPTDocument.from_bytes(example.dumps())
        show.apply([dict(op="update_slide",slide_id=show.query_slides()[0]["id"],
                         updates={"notes":["Presenter-only notes"]})])
        morph = SPTDocument.open(app/"examples"/"morph-studio.spt")
        (root/"morph.html").write_bytes(share.build(morph,"web",options={},client_dir=app/"dist")[0])
        with serve(root/"morph", morph_deck()) as url:
            subprocess.run(["node", script, url, str(root), "morph"], check=True, timeout=100)
        from src.utils.presentation_formats.spt_container import FEATURES
        if "history-return-v1" in FEATURES:
            from applications.spt.examples.make_branching_review import make_deck
            branch = make_deck()
            (root/"history.html").write_bytes(share.build(branch, "web", options={}, client_dir=app/"dist")[0])
            with serve(root/"history", branch) as url:
                for stage in ("history-web", "history-live"):
                    subprocess.run(["node", script, url, str(root), stage], check=True, timeout=100)
        else:
            print("SKIPPED history-return browser tests: paired SLAI feature is unavailable")
        if "declarative-interactions-v1" in FEATURES:
            subprocess.run(["node", str(app/"tests"/"interaction_runtime.mjs")], check=True, timeout=30)
            from applications.spt.examples.make_interaction_examples import quiz_deck, scenario_deck
            for label, builder in (("quiz", quiz_deck), ("scenario", scenario_deck)):
                deck = builder()
                (root/(label+".html")).write_bytes(share.build(deck,"web",options={},client_dir=app/"dist")[0])
                with serve(root/label, deck) as url:
                    subprocess.run(["node", script, url, str(root), label+"-web"], check=True, timeout=100)
                    if label == "quiz":
                        subprocess.run(["node", script, url, str(root), "quiz-author"], check=True, timeout=100)
        if "automatic-interactions-v1" in FEATURES:
            from applications.spt.examples.make_automatic_events import automatic_deck
            deck = automatic_deck()
            (root/"automatic.html").write_bytes(share.build(deck,"web",options={},client_dir=app/"dist")[0])
            with serve(root/"automatic",deck) as url:
                for stage in ("automatic-web","automatic-live"):
                    subprocess.run(["node",script,url,str(root),stage],check=True,timeout=100)
        if "superimposed-layers-v1" in FEATURES:
            deck = layer_deck()
            (root/"layers.html").write_bytes(share.build(deck,"web",options={},client_dir=app/"dist")[0])
            with serve(root/"layers",deck) as url:
                for stage in ("layers-web","layers-live"):
                    subprocess.run(["node",script,url,str(root),stage],check=True,timeout=100)
        if {"superimposed-layers-v1", "dynamic-model-view-v1"} <= FEATURES:
            deck = dynamic_deck()
            (root/"dynamic.html").write_bytes(share.build(deck,"web",options={},client_dir=app/"dist")[0])
            with serve(root/"dynamic",deck) as url:
                for stage in ("dynamic-web","dynamic-live"):
                    subprocess.run(["node",script,url,str(root),stage],check=True,timeout=100)
        with serve(root / "commands", review_deck()) as url:
            subprocess.run(["node", script, url, str(root), "commands"], check=True, timeout=100)
        with serve(root / "professional-authoring", authoring_deck()) as url:
            subprocess.run(["node", script, url, str(root), "professional-authoring"], check=True, timeout=100)
        for stage in ("show", "author", "restart", "web", "review"):
            deck = show if stage == "show" else review_deck() if stage == "review" else None
            with serve(root / "checks" if stage == "review" else root, deck) as url:
                subprocess.run(["node", script, url, str(root), stage], check=True, timeout=100)


if __name__=="__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--agents", action="store_true", help="Exercise the real SLAI agents in a test checkout")
    run(parser.parse_args().agents)
