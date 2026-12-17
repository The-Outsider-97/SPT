"""Compose the local SLAI server and SPT studio; preserve recovery on shutdown."""

from pathlib import Path
from threading import Lock

from applications.tools.server import Identity, LocalServer, ServerOptions
from applications.tools.slai import shared_assets_dir
from applications.tools.storage import Prefs

from ..api import ROUTES
from .settings import APPEARANCE, ROOT, TITLE, TOOLS_WEB, WRITER_ASSETS
from .studio import Studio


class StudioServer(LocalServer):
    def __init__(self, *args, **kwargs):
        self._close_lock = Lock()
        self._closed = False
        super().__init__(*args, **kwargs)

    def server_close(self):
        with self._close_lock:
            if self._closed:
                return
            self._closed = True
            # TCPServer calls server_close even on a failed bind, before Studio exists.
            app = self.app
            if app is None:
                super().server_close()
                return
            with app.guard:
                app.closing = True
                decks = list(app.sessions.values())
            app.tasks.close()
            super().server_close()
            try:
                for deck in decks:
                    with deck.lock:
                        saver = deck.autosave
                        if saver.timer:
                            saver.timer.cancel()
                        generation = deck.generation
                    # AutoSave acquires writer before deck lock.
                    saver.flush(generation)
            finally:
                with app.guard:
                    app.persist()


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
    # Bind first: a busy port must not restore sessions, write preferences or
    # create a second workspace before SLAI's listen() tries a fallback port.
    server = StudioServer(None, Identity("spt", TITLE), ROUTES, options)
    try:
        prefs = Prefs(Path(data_dir) / "preferences.json", APPEARANCE) if data_dir else None
        server.app = Studio(document, prefs, assistant, options.client_dir, data_dir, write_file)
    except OSError as exc:
        server.server_close()
        # Shared listen() retries OSError as a port failure, not a storage failure.
        raise RuntimeError("Could not initialize the SPT workspace.") from exc
    except BaseException:
        server.server_close()
        raise
    return server
