"""Security qualification for the SPT server and its outputs: every route, the static files, private notes, hostile content.

These tests run against the real server on a loopback port with the real route table; nothing is stubbed.
"""
import json
import random
import re
import time
from contextlib import contextmanager
from threading import Thread
from urllib.parse import quote
from uuid import uuid4

import pytest
import requests

from applications.spt import share
from applications.spt.api import ROUTES
from applications.spt.server import make_server
from src.utils.presentation_formats import spt_expressions as ex
from src.utils.presentation_formats.utils.spt_errors import SPTError
from src.utils.spt import SPTDocument

TOKEN = "spt-security-token"
SECRET = "PRIVATE-NOTE-7f3a91-do-not-share"


@contextmanager
def running(doc=None, tmp_path=None):
    server = make_server(doc or SPTDocument.new("Security"), token=TOKEN, data_dir=tmp_path)
    thread = Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield server
    finally:
        server.shutdown()
        server.server_close()
        thread.join()


def signed_in(server):
    client = requests.Session()
    client.get(server.base_url + "/?token=" + TOKEN).raise_for_status()
    client.headers.update({"X-SLAI-Spt": "1"})
    return client


def concrete(pattern):
    """A request path that matches the route's pattern, with every named part filled with a plausible identifier."""
    path = re.sub(r"\(\?P<\w+>[^)]*\)", "abc", pattern.lstrip("^").rstrip("$"))
    return path.replace("\\", "")


# ------------------------------------------------------------------------------------------------ every route
def test_every_route_refuses_requests_without_the_token_cookie_marker_or_a_local_origin(tmp_path):
    with running(tmp_path=tmp_path) as server:
        stranger = requests.Session()
        signed = signed_in(server)
        checked = 0
        for method, regex, handler in ROUTES.routes:
            path = concrete(regex.pattern)
            assert regex.match(path), f"{handler.__name__}: could not build a path for {regex.pattern}"
            url = server.base_url + path
            body = {"json": {}} if method == "POST" else {}
            # 1. no cookie at all
            assert stranger.request(method, url, headers={"X-SLAI-Spt": "1"}, **body).status_code == 401, f"{method} {path} answered a stranger"
            # 2. a wrong cookie
            assert stranger.request(method, url, headers={"X-SLAI-Spt": "1", "Cookie": "slai_session=nope"}, **body).status_code == 401, f"{method} {path} accepted a wrong cookie"
            # 3. a foreign Host header (DNS rebinding)
            assert signed.request(method, url, headers={"Host": "evil.example"}, **body).status_code == 401, f"{method} {path} accepted a foreign Host"
            if method == "POST":
                # 4. the cookie alone, without the marker header (a cross-site form post)
                bare = requests.Session()
                bare.cookies.update(signed.cookies)
                assert bare.post(url, json={}).status_code == 401, f"POST {path} accepted a request without the marker"
                # 5. cookie and marker but a foreign Origin
                assert signed.post(url, json={}, headers={"Origin": "https://evil.example"}).status_code == 401, f"POST {path} accepted a foreign Origin"
            checked += 1
        assert checked == len(ROUTES.routes) >= 150


def test_a_wrong_method_is_refused_and_options_is_never_approved(tmp_path):
    with running(tmp_path=tmp_path) as server:
        client = signed_in(server)
        assert client.options(server.base_url + "/api/config").status_code == 405
        assert client.delete(server.base_url + "/api/config").status_code in (404, 405)
        assert client.put(server.base_url + "/api/config", json={}).status_code in (404, 405)


# ------------------------------------------------------------------------------------------------ files outside the client folder
@pytest.mark.parametrize("path", [
    "/../server.py", "/..%2fserver.py", "/%2e%2e/server.py", "/%2e%2e%2fserver.py", "/js/../../server.py", "/js/%2e%2e/%2e%2e/server.py",
    "/..\\server.py", "/%5c..%5cserver.py", "//etc/passwd", "/%00", "/index.html%00.png", "/js/..%252f..%252fserver.py", "/./../README.md",
    "/....//....//server.py", "/%c0%ae%c0%ae/server.py",
])
def test_the_static_files_never_reach_outside_the_client_folder(tmp_path, path):
    with running(tmp_path=tmp_path) as server:
        client = signed_in(server)
        answer = client.get(server.base_url + path, allow_redirects=False)
        assert answer.status_code in (301, 302, 308, 400, 403, 404, 405), (path, answer.status_code)
        assert b"def make_server" not in answer.content and b"class StudioServer" not in answer.content and b"root:x:" not in answer.content


def test_api_paths_with_odd_identifiers_are_refused_not_crashed(tmp_path):
    with running(tmp_path=tmp_path) as server:
        client = signed_in(server)
        for sid in ("../../etc/passwd", "a" * 5000, "%00", "x;y", "<script>", "{{7*7}}"):
            answer = client.get(server.base_url + "/api/docs/" + quote(sid, safe="") + "/config")
            assert answer.status_code in (400, 404, 409), (sid[:20], answer.status_code)
            assert "Traceback" not in answer.text and "File \"" not in answer.text


# ------------------------------------------------------------------------------------------------ private notes
def deck_with_notes():
    doc = SPTDocument.new("Notes")
    first = doc.query_slides()[0]["id"]
    doc.add_text(first, "Public words", {"x": 40, "y": 40, "width": 300, "height": 60})
    second = doc.add_slide("Second")
    doc.apply([{"op": "update_slide", "slide_id": first, "updates": {"notes": [SECRET]}},
               {"op": "update_slide", "slide_id": second, "updates": {"notes": [SECRET + " second"]}}])
    return doc


def test_private_notes_are_not_in_the_audience_view_and_not_in_exports_unless_asked_for(tmp_path):
    doc = deck_with_notes()
    audience = json.dumps(doc.start_show().frame(presenter=False), default=str)
    presenter = json.dumps(doc.start_show().frame(presenter=True), default=str)
    assert SECRET not in audience and SECRET in presenter, "the audience frame must not carry notes; the presenter's must"
    from applications.spt.app.settings import ROOT
    web, _, _ = share.build(doc, "web", options={}, client_dir=ROOT / "dist")
    assert SECRET.encode() not in web, "the web page that plays the show carries the speaker notes"
    png = b"\x89PNG\r\n\x1a\n" + b"\0" * 32
    for key in ("png", "pdf"):
        try:
            raw, _, _ = share.build(doc, key, options={}, pictures=[png])
        except Exception:
            continue                                                            # a renderer that is not installed is not a leak
        assert SECRET.encode() not in raw
    # PPTX and the outline carry notes only when the person chose to include them, and an options record that says nothing means no.
    import io
    import zipfile
    for options, expected in (({"notes": False}, False), ({}, False), ({"notes": True}, True)):
        raw, _, _ = share.build(doc, "pptx", options=options)
        with zipfile.ZipFile(io.BytesIO(raw)) as z:
            found = any(SECRET.encode() in z.read(n) for n in z.namelist())
        assert found is expected, f"pptx {options}: notes present={found}"
        text, _, _ = share.build(doc, "md", options=options)
        assert (SECRET in text.decode()) is expected, f"md {options}"


def test_exported_web_pages_escape_hostile_text_everywhere_it_can_appear(tmp_path):
    hostile = '</script><script>window.__pwned=1</script><img src=x onerror="window.__pwned=2"><!--'
    doc = SPTDocument.new(hostile)
    slide = doc.query_slides()[0]["id"]
    doc.add_text(slide, hostile, {"x": 10, "y": 10, "width": 400, "height": 80}, alt_text=hostile)
    doc.apply([{"op": "update_slide", "slide_id": slide, "updates": {"title": hostile, "notes": [hostile]}}])
    from applications.spt.app.settings import ROOT
    page, _, name = share.build(doc, "web", options={"name": hostile}, client_dir=ROOT / "dist")
    text = page.decode("utf-8")
    scripts = re.findall(r"<script\b[^>]*>", text)
    assert text.count("</script>") == len(scripts), "hostile text closed a script block early"
    assert '<img src=x' not in text and "<script>window.__pwned" not in text
    assert "<" not in name and ">" not in name and '"' not in name


# ------------------------------------------------------------------------------------------------ hostile expressions
def random_ast(rng, depth=0):
    if depth > 14 or rng.random() < 0.25:
        return rng.choice([{"literal": rng.choice([0, 1, -1, 1e9, 1e308, float("inf"), True, "s", "x" * 2000, None, [], {}])},
                           {"var": rng.choice(["a", "b", "../../x", "__import__('os')", 7, None])}])
    op = rng.choice(["add", "subtract", "multiply", "divide", "lt", "ge", "eq", "ne", "and", "or", "not", "pow", "exec", "__class__", 5])
    return {"op": op, "args": [random_ast(rng, depth + 1) for _ in range(rng.choice([0, 1, 2, 2, 2, 3]))]}


def test_hostile_expressions_are_refused_or_evaluated_within_bounds():
    rng = random.Random(0xE4)
    started = time.perf_counter()
    accepted = refused = 0
    for _ in range(4000):
        tree = random_ast(rng)
        try:
            ex.infer(tree, {"a": "number", "b": "number"})
        except SPTError:
            refused += 1
            continue
        accepted += 1
        try:
            value = ex.evaluate(tree, {"a": 2.0, "b": 3.0})
        except SPTError:
            continue
        assert value is None or isinstance(value, (bool, int, float, str))
        assert not isinstance(value, float) or abs(value) <= ex.MAX_NUMBER
    assert time.perf_counter() - started < 20
    assert accepted > 20 and refused > 1000, (accepted, refused)


@pytest.mark.parametrize("tree", [
    {"op": "multiply", "args": [{"literal": 1e9}, {"op": "multiply", "args": [{"literal": 1e9}, {"literal": 1e9}]}]},
    {"op": "divide", "args": [{"literal": 1}, {"literal": 0}]},
    {"op": "add", "args": [{"literal": 1}]},
    {"op": "__import__", "args": [{"literal": 1}, {"literal": 2}]},
    {"var": "__import__('os').system('true')"},
    {"literal": "x" * 5000},
])
def test_known_hostile_expressions_are_refused_with_an_spt_error(tree):
    with pytest.raises(SPTError):
        ex.evaluate(tree, {}) if "var" not in tree and tree.get("op") in {"divide", "multiply"} else ex.infer(tree, {})
