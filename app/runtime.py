"""Compose the local SLAI server and SPT studio; preserve recovery on shutdown."""

from pathlib import Path

from applications.tools.server import Identity, LocalServer, ServerOptions
from applications.tools.slai import shared_assets_dir
from applications.tools.storage import Prefs

from ..api import ROUTES
from ..assistant import Assistant
from .settings import APPEARANCE, ROOT, TITLE, TOOLS_WEB, WRITER_ASSETS
from .studio import Studio


class StudioServer(LocalServer):
    def server_close(self):
        super().server_close()
        with self.app.guard:
            decks = list(self.app.sessions.values())
            self.app.persist()
        for deck in decks:
            saver = deck.autosave
            if saver.timer:
                saver.timer.cancel()
            saver.flush(deck.generation)


def make_server(document, *, token, port=0, data_dir=None, client_dir=None, assistant=None, write_file=False):
    """``data_dir`` keeps the appearance settings between runs; without it they last as long as the process."""
    options = ServerOptions(
        token=token,
        client_dir=Path(client_dir) if client_dir else ROOT / "dist",
        port=port,
        tools_web_dir=TOOLS_WEB,
        asset_dirs=(shared_assets_dir(), WRITER_ASSETS),
        max_body_bytes=8 * 1024 * 1024,
    )
    prefs = Prefs(Path(data_dir) / "preferences.json", APPEARANCE) if data_dir else None
    studio = Studio(document, prefs, assistant or Assistant(data_dir), options.client_dir, data_dir, write_file)
    return StudioServer(studio, Identity("spt", TITLE), ROUTES, options)
