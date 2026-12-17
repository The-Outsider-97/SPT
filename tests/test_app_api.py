"""The application/API split preserves one router, native state and legacy entry points."""
import json
import subprocess
import sys
from io import BytesIO

import pytest

from applications.spt import __main__ as legacy_cli, server
from applications.spt.api import ROUTES, assistant, authoring, documents, playback, workspace
from applications.spt.app import Deck, Studio
from applications.spt.app import cli, runtime, settings
from applications.tools.errors import Conflict
from applications.tools.server import Request
from src.utils.spt import SPTDocument


def test_legacy_imports_reference_the_same_implementation():
    assert server.Studio is Studio and server.Deck is Deck
    assert server.make_server is runtime.make_server
    assert server.StudioServer is runtime.StudioServer
    assert server.ROUTES is ROUTES
    assert legacy_cli.main is cli.main and legacy_cli.findings is cli.findings
    assert legacy_cli.ROOT == settings.ROOT
    assert (settings.ROOT / "src" / "client").is_dir()
    assert server.edit is authoring.edit
    assert server.state is documents.state
    assert server.history is assistant.history
    assert server.home is workspace.home
    assert server.start_show is playback.start_show


def test_route_inventory_is_unique_and_keeps_legacy_and_scoped_aliases():
    entries = ROUTES.routes
    assert len(entries) == 170
    assert len({(method, regex.pattern) for method, regex, _ in entries}) == len(entries)
    for method, regex, handler in entries:
        assert getattr(server, handler.__name__) is handler
        path = regex.pattern
        if path.startswith("^/api/docs/"):
            # The shared router's parameter expression is unchanged. Every scoped
            # registration must have the same legacy handler and suffix.
            prefix = path.partition(")/")[2]
            assert any(m == method and r.pattern == "^/api/" + prefix and h is handler
                       for m, r, h in entries)
    assert ROUTES.match("GET", "/api/workspace")[0] is workspace.workspace
    assert ROUTES.match("POST", "/api/docs/deck-1/assistant/proofread")[0] is assistant.proofread
    assert ROUTES.match("GET", "/api/docs/deck-1/assistant/proofread") == "method"


def dispatch(app, method, path, body=None):
    handler, params = ROUTES.match(method, path)
    raw = json.dumps(body).encode("utf-8") if body is not None else b""
    return handler(app, Request(method, path, {}, {}, stream=BytesIO(raw), length=len(raw), params=params))


def test_scoped_http_dispatch_keeps_native_revision_and_session_boundary(tmp_path):
    desk = Studio(SPTDocument.new("One"), data_dir=tmp_path)
    one = desk.resolve()
    two = desk.create(SPTDocument.new("Two"))
    try:
        version = {"generation": one.generation, "revision": one.document.revision}
        body = {**version, "operations": [{"op": "add_slide", "title": "New"}]}
        with pytest.raises(Conflict):
            dispatch(desk, "POST", "/api/edit", body)
        with pytest.raises(Conflict):
            dispatch(desk, "POST", f"/api/docs/{two.generation}/edit", body)
        state = dispatch(desk, "POST", f"/api/docs/{one.generation}/edit", body)
        assert state["revision"] == version["revision"] + 1
        assert two.document.revision == 1
        with pytest.raises(Conflict):
            dispatch(desk, "POST", f"/api/docs/{one.generation}/edit", body)
        current = dispatch(desk, "GET", f"/api/docs/{one.generation}/document")
        assert current["generation"] == one.generation
    finally:
        for deck in list(desk.sessions.values()):
            if deck.autosave.timer:
                deck.autosave.timer.cancel()


def test_runtime_uses_shared_router_and_accepts_lazy_provider_injection(tmp_path):
    # A provider with no methods proves that ordinary startup does not invoke it.
    provider = object()
    service = runtime.make_server(SPTDocument.new(), token="test-local-token",
                                  data_dir=tmp_path, assistant=provider)
    try:
        assert service.router is ROUTES
        assert service.app.assistant is provider
        assert service.app.resolve().assistant is provider
        assert service.app.client_dir == settings.ROOT / "dist"
        assert service.options.tools_web_dir == settings.TOOLS_WEB
        assert service.base_url.startswith("http://127.0.0.1:")
    finally:
        service.server_close()


def test_application_state_can_import_without_registering_http_routes():
    result = subprocess.run(
        [sys.executable, "-c",
         "import sys; from applications.spt.app import Studio; "
         "assert 'applications.spt.api' not in sys.modules; "
         "from applications.spt.api import ROUTES; "
         "from applications.spt.app.runtime import make_server; "
         f"assert len(ROUTES.routes) == {len(ROUTES.routes)}"],
        cwd=settings.ROOT.parent.parent, capture_output=True, text=True, timeout=30,
    )
    assert result.returncode == 0, result.stderr


def test_scoped_route_refuses_replaced_deck_after_resolution(tmp_path, monkeypatch):
    from threading import Event
    from concurrent.futures import ThreadPoolExecutor
    desk = Studio(SPTDocument.new("Original"), data_dir=tmp_path)
    deck = desk.resolve()
    sid = deck.generation
    resolved = Event()
    original = desk.resolve

    def signal(key=None):
        value = original(key)
        resolved.set()
        return value

    monkeypatch.setattr(desk, "resolve", signal)
    with ThreadPoolExecutor(max_workers=1) as pool:
        with deck.lock:
            pending = pool.submit(dispatch, desk, "GET", f"/api/docs/{sid}/document")
            assert resolved.wait(5)
            deck.replace(SPTDocument.new("Replacement"))
        with pytest.raises(Conflict):
            pending.result(timeout=5)
    assert deck.document.title == "Replacement"


def test_invalid_layout_and_duplicate_close_leave_workspace_unchanged(tmp_path):
    from applications.tools.errors import BadRequest
    desk = Studio(SPTDocument.new("One"), data_dir=tmp_path)
    one = desk.resolve()
    two = desk.create(SPTDocument.new("Two"))
    before = list(desk.sessions)
    with pytest.raises(Conflict):
        desk.update_layout({"generation": one.generation, "order": before[::-1], "active": "missing"})
    assert list(desk.sessions) == before and desk.active == two.generation
    row = {"generation": one.generation, "revision": one.document.revision}
    with pytest.raises(BadRequest):
        desk.close_tabs([row, row])
    assert list(desk.sessions) == before


def test_busy_port_does_not_initialize_workspace(tmp_path, monkeypatch):
    import socket
    def forbidden(*args, **kwargs):
        pytest.fail("A failed bind must not create a workspace")
    monkeypatch.setattr(runtime, "Studio", forbidden)
    with socket.socket() as occupied:
        occupied.bind(("127.0.0.1", 0))
        occupied.listen()
        with pytest.raises(OSError):
            runtime.make_server(SPTDocument.new(), token="test-local-token",
                                port=occupied.getsockname()[1], data_dir=tmp_path / "not-created")
    assert not (tmp_path / "not-created").exists()


def test_shutdown_is_idempotent_and_refuses_new_work(tmp_path):
    service = runtime.make_server(SPTDocument.new(), token="test-local-token", data_dir=tmp_path)
    deck = service.app.resolve()
    version = {"generation": deck.generation, "revision": deck.document.revision}
    service.server_close()
    service.server_close()
    assert service.app.closing
    with pytest.raises(Conflict):
        dispatch(service.app, "GET", f"/api/docs/{deck.generation}/document")
    with pytest.raises(Conflict):
        deck.check(version)
    with pytest.raises(Conflict):
        service.app.create(SPTDocument.new())


def test_slow_history_cannot_return_previous_document_after_replacement(tmp_path):
    from concurrent.futures import ThreadPoolExecutor
    from threading import Event
    started, release = Event(), Event()

    class Provider:
        def history(self, document_id):
            started.set()
            assert release.wait(5)
            return {"intact": True, "records": [{"old_document": document_id}]}

    desk = Studio(SPTDocument.new("Original"), data_dir=tmp_path, assistant=Provider())
    deck = desk.resolve()
    sid = deck.generation
    with ThreadPoolExecutor(max_workers=1) as pool:
        future = pool.submit(dispatch, desk, "GET", f"/api/docs/{sid}/assistant/history")
        try:
            assert started.wait(5)
            with deck.lock:
                deck.replace(SPTDocument.new("Replacement"))
        finally:
            release.set()
        with pytest.raises(Conflict):
            future.result(timeout=5)


def test_normal_startup_reports_nonblocking_client_warning(monkeypatch, capsys, tmp_path):
    from applications.tools.startup import Finding
    monkeypatch.setattr(cli, "findings", lambda *_: [Finding("Web client", "warn", "stale build", "rebuild")])
    monkeypatch.setattr(cli, "refuse_remote_host", lambda *_: True)
    assert cli.main(["--data-dir", str(tmp_path)]) == 2
    assert "stale build" in capsys.readouterr().err


def test_replacement_during_shutdown_does_not_change_registered_generation(tmp_path):
    desk = Studio(SPTDocument.new("Original"), data_dir=tmp_path)
    deck = desk.resolve()
    sid = deck.generation
    with desk.guard:
        desk.closing = True
    with pytest.raises(Conflict):
        deck.replace(SPTDocument.new("Replacement"))
    assert desk.sessions == {sid: deck}
    assert desk.active == sid and deck.generation == sid and deck.document.title == "Original"
