"""The release gates themselves: the shipped client must be a fresh compile of the TypeScript, and the report must be honest."""
import shutil

import pytest

from applications.spt import release_check


@pytest.mark.skipif(not shutil.which("npx") and not shutil.which("npx.cmd"), reason="TypeScript is not installed here")
def test_dist_is_a_fresh_compile_of_the_sources():
    status, detail = release_check.gate_build()
    assert status == "passed", detail


def test_the_environment_record_names_the_runtime_that_decides_compressed_bytes():
    record = release_check.environment()
    assert record["zlib"] and record["python"] and record["platform"]


def test_a_failed_gate_makes_the_command_fail(monkeypatch, capsys):
    monkeypatch.setattr(release_check, "gate_types", lambda: ("failed", "boom"))
    monkeypatch.setattr(release_check, "gate_build", lambda: ("passed", "ok"))
    monkeypatch.setattr(release_check, "gate_python", lambda quick: ("passed", "1 passed"))
    assert release_check.main(["--quick"]) == 1
    out = capsys.readouterr().out
    assert "NOT READY: types failed" in out and "Browser suites were left out" in out
    monkeypatch.setattr(release_check, "gate_types", lambda: ("passed", "ok"))
    assert release_check.main(["--quick"]) == 1
    assert "node incomplete" in capsys.readouterr().out


def test_skipped_python_or_node_tests_are_not_release_passes(monkeypatch):
    monkeypatch.setattr(release_check, "run", lambda *a, **k: (0, "SKIPPED [1] missing browser\n20 passed, 1 skipped in 2s", 2))
    assert release_check.gate_python(False)[0] == "incomplete"
    monkeypatch.setattr(release_check, "run", lambda *a, **k: (0, "SKIPPED native section coverage: missing feature\nBrowser checks passed", 2))
    assert release_check.gate_node()[0] == "incomplete"


def test_full_release_requires_all_gates(monkeypatch, tmp_path):
    import json
    monkeypatch.setattr(release_check, "environment", lambda: {})
    for name in ("gate_types", "gate_build", "gate_node"):
        monkeypatch.setattr(release_check, name, lambda: ("passed", "ok"))
    monkeypatch.setattr(release_check, "gate_python", lambda quick: ("passed", "20 passed"))
    path = tmp_path / "report.json"
    assert release_check.main(["--json", str(path)]) == 0
    assert json.loads(path.read_text())["ready"] is True
    monkeypatch.setattr(release_check, "gate_types", lambda: ("skipped", "compiler missing"))
    assert release_check.main(["--json", str(path)]) == 1
    assert json.loads(path.read_text())["ready"] is False
