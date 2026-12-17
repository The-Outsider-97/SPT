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
    assert len(entries) == 140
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
         "assert len(ROUTES.routes) == 140"],
        cwd=settings.ROOT.parent.parent, capture_output=True, text=True, timeout=30,
    )
    assert result.returncode == 0, result.stderr
