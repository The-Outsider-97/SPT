"""Run with python -m applications.spt.tests.browser. Requires Node Playwright and Chrome."""
from contextlib import contextmanager
import os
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


def run():
    with TemporaryDirectory() as tmp:
        root = Path(tmp)
        drawing = SDRWDocument.new("Facade",unit="mm")
        drawing.add_polyline([(0,0),(60,110),(145,0)],closed=True)
        (root/"roof.sdrw").write_bytes(drawing.dumps())
        Image.new("RGB",(200,100),"#009a74").save(root/"garden.png")
        app = Path(__file__).parents[1]
        example = SPTDocument.open(app/"examples"/"authoring-motion.spt")
        html,_,_ = share.build(example,"web",options={},client_dir=app/"dist")
        (root/"courtyard.html").write_bytes(html)
        show = SPTDocument.from_bytes(example.dumps())
        show.apply([dict(op="update_slide",slide_id=show.query_slides()[0]["id"],
                         updates={"notes":["Presenter-only notes"]})])
        for stage in ("show","author","restart","web"):
            with serve(root, show if stage == "show" else None) as url:
                subprocess.run(["node", str(Path(__file__).with_suffix(".cjs")), url, str(root), stage],
                               check=True, timeout=100, env=os.environ.copy())


if __name__=="__main__":
    run()
