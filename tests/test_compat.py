"""The pairing contract between SPT and the SLAI engine: it holds now, and it says what to do when it does not."""
import re
import time
from pathlib import Path
from types import SimpleNamespace

from applications.spt.app import compat
from applications.spt.app.cli import findings
from src.utils import spt as engine

APP = Path(__file__).resolve().parents[1]


def sent_by_this_spt():
    """Operation names found in the client and in the Python that builds requests, by reading the sources."""
    names = set()
    for ts in (APP / "src" / "client").glob("*.ts"):
        names |= set(re.findall(r'\bop: ?"([a-z_]+)"', ts.read_text(encoding="utf-8")))
    for py in list(APP.rglob("*.py")):
        if "tests" in py.parts or "node_modules" in py.parts:
            continue
        names |= set(re.findall(r"""["']op["']: ?["']([a-z_]+)["']""", py.read_text(encoding="utf-8")))
    return names - compat.NOT_ENGINE_OPERATIONS


def test_the_contract_lists_every_operation_the_client_and_server_send():
    sent = sent_by_this_spt()
    assert sent <= compat.OPERATIONS, f"add to compat.OPERATIONS: {sorted(sent - compat.OPERATIONS)}"
    assert compat.OPERATIONS <= sent | {"add_element"}, f"no longer sent, remove from compat.OPERATIONS: {sorted(compat.OPERATIONS - sent)}"


def test_this_pair_satisfies_the_contract_and_the_check_is_quick():
    started = time.perf_counter()
    found = compat.check_pair()
    assert [f.status for f in found] == ["ok", "ok", "ok"], [(f.name, f.detail) for f in found]
    assert time.perf_counter() - started < 3
    assert any(f.name == "Engine operations" and str(len(compat.OPERATIONS)) in f.detail for f in found)


def test_an_engine_that_does_not_know_an_operation_blocks_start_with_the_fix():
    class Older:
        FORMAT_VERSION = engine.FORMAT_VERSION
        capabilities = staticmethod(engine.capabilities)

        class SPTDocument:
            @staticmethod
            def new():
                doc = engine.SPTDocument.new()
                real = doc.apply

                def apply(ops, **kw):
                    if ops[0]["op"] in {"set_object_action", "set_session_variables"}:
                        raise engine.ValidationError("unsupported presentation operation: " + ops[0]["op"])
                    return real(ops, **kw)
                return SimpleNamespace(apply=apply)

    found = {f.name: f for f in compat.check_pair(engine=Older)}
    bad = found["Engine operations"]
    assert bad.status == "error" and "2 of" in bad.detail and "set_object_action" in bad.detail
    assert "Update SLAI and SPT together" in bad.fix


def test_a_missing_engine_is_one_clear_error():
    import builtins
    real_import = builtins.__import__

    def refuse(name, *a, **k):
        if name == "src.utils" or name.startswith("src.utils.spt"):
            raise ImportError("No module named 'src.utils.presentation_formats'")
        return real_import(name, *a, **k)
    builtins.__import__ = refuse
    try:
        (finding,) = compat.check_pair()
    finally:
        builtins.__import__ = real_import
    assert finding.status == "error" and finding.name == "SLAI engine"
    assert "presentation_formats" in finding.detail and "restore" in finding.fix


def test_format_versions_outside_the_supported_range_and_missing_capabilities_are_refused():
    for version, status in (("0.9.0", "error"), ("1.4.2", "ok"), ("2.0.0", "error")):
        fake = SimpleNamespace(FORMAT_VERSION=version, SPTDocument=engine.SPTDocument, capabilities=engine.capabilities)
        assert compat.check_pair(engine=fake)[0].status == status, version
    caps = engine.capabilities()
    caps["playback"] = {**caps["playback"], "declarative_interactions": False}
    found = compat.check_pair(capabilities=lambda: caps)[-1]
    assert found.status == "error" and "playback.declarative_interactions" in found.detail


def test_start_up_findings_include_the_pair_check():
    names = [f.name for f in findings(APP / "dist", None)]
    assert {"Format version", "Engine operations", "Engine capabilities"} <= set(names)


def test_the_launcher_names_a_missing_engine_without_a_traceback(tmp_path):
    """A SLAI folder without the engine (what a reverted branch leaves) is one message and exit 1."""
    import shutil
    import subprocess
    import sys

    root = tmp_path / "slai"
    (root / "src" / "utils").mkdir(parents=True)
    (root / "src" / "__init__.py").write_text("")
    (root / "src" / "utils" / "__init__.py").write_text("")
    shutil.copytree(APP.parent / "tools", root / "applications" / "tools", ignore=shutil.ignore_patterns("node_modules", "__pycache__"))
    (root / "applications" / "__init__.py").write_text("")
    shutil.copytree(APP, root / "applications" / "spt", ignore=shutil.ignore_patterns("node_modules", "__pycache__", ".git", "dist", "tests"))
    done = subprocess.run([sys.executable, "-m", "applications.spt", "--no-browser"], cwd=root, capture_output=True, text=True, timeout=60)
    assert done.returncode == 1 and "Traceback" not in done.stderr + done.stdout
    assert "SLAI engine" in done.stdout and "restore them" in done.stdout
    import importlib

    assert importlib.import_module("applications.spt.__main__").FIX_ENGINE == compat.FIX_ENGINE
