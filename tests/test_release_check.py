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
    for name in ("gate_pair", "gate_tree", "gate_tracked"):
        monkeypatch.setattr(release_check, name, lambda: ("passed", "ok"))
    assert release_check.main(["--quick"]) == 1
    out = capsys.readouterr().out
    assert "NOT READY: types failed" in out and "Browser suites were left out" in out
    monkeypatch.setattr(release_check, "gate_types", lambda: ("passed", "ok"))
    assert release_check.main(["--quick"]) == 1
    assert "node, agents incomplete" in capsys.readouterr().out


def test_skipped_python_or_node_tests_are_not_release_passes(monkeypatch):
    monkeypatch.setattr(release_check, "run", lambda *a, **k: (0, "SKIPPED [1] missing browser\n20 passed, 1 skipped in 2s", 2))
    assert release_check.gate_python(False)[0] == "incomplete"
    monkeypatch.setattr(release_check, "run", lambda *a, **k: (0, "SKIPPED native section coverage: missing feature\nBrowser checks passed", 2))
    assert release_check.gate_node()[0] == "incomplete"


def test_full_release_requires_all_gates(monkeypatch, tmp_path):
    import json
    monkeypatch.setattr(release_check, "environment", lambda: {})
    for name in ("gate_types", "gate_build", "gate_node", "gate_pair", "gate_tree", "gate_tracked", "gate_agents"):
        monkeypatch.setattr(release_check, name, lambda: ("passed", "ok"))
    monkeypatch.setattr(release_check, "gate_python", lambda quick: ("passed", "20 passed"))
    path = tmp_path / "report.json"
    assert release_check.main(["--json", str(path)]) == 0
    assert json.loads(path.read_text())["ready"] is True
    monkeypatch.setattr(release_check, "gate_types", lambda: ("skipped", "compiler missing"))
    assert release_check.main(["--json", str(path)]) == 1
    assert json.loads(path.read_text())["ready"] is False


def passing(monkeypatch):
    monkeypatch.setattr(release_check, "environment", lambda: {})
    for name in ("gate_types", "gate_build", "gate_node", "gate_pair", "gate_tree", "gate_tracked", "gate_agents"):
        monkeypatch.setattr(release_check, name, lambda: ("passed", "ok"))
    monkeypatch.setattr(release_check, "gate_python", lambda quick: ("passed", "20 passed"))


def test_quick_mode_never_certifies_a_release_even_when_everything_it_ran_passes(monkeypatch, tmp_path):
    import json
    passing(monkeypatch)
    path = tmp_path / "quick.json"
    assert release_check.main(["--quick", "--json", str(path)]) == 1
    report = json.loads(path.read_text())
    assert report["decision"] == "incomplete" and report["ready"] is False and report["certifies_release"] is False and report["mode"] == "quick"


def test_the_decision_is_ready_not_ready_or_incomplete_and_skipped_gates_are_never_ready():
    gate = lambda status: {"gate": "x", "status": status}
    assert release_check.decide([gate("passed")], False)[0] == "ready"
    assert release_check.decide([gate("passed"), gate("failed")], False)[0] == "not_ready"
    for status in ("skipped", "incomplete", "anything else"):
        assert release_check.decide([gate("passed"), gate(status)], False)[0] == "incomplete"
    assert release_check.decide([gate("passed")], True)[0] == "incomplete"


def test_a_timed_out_or_missing_tool_gate_is_recorded_not_swallowed(monkeypatch, tmp_path):
    import json
    import subprocess
    passing(monkeypatch)

    def slow():
        raise subprocess.TimeoutExpired(["pytest"], 5)
    monkeypatch.setattr(release_check, "gate_node", slow)
    path = tmp_path / "r.json"
    assert release_check.main(["--json", str(path)]) == 1
    report = json.loads(path.read_text())
    node = next(g for g in report["gates"] if g["gate"] == "node")
    assert node["status"] == "failed" and "timed out" in node["detail"] and node["data"]["failure_class"] == "timeout"
    assert report["decision"] == "not_ready"


def test_the_report_names_revisions_counts_skips_dependencies_and_a_digest_of_the_client(tmp_path):
    xml = tmp_path / "j.xml"
    xml.write_text('<testsuites><testsuite><testcase classname="a" name="ok"/><testcase classname="a" name="s"><skipped message="no chrome"/></testcase>'
                   '<testcase classname="a" name="f"><failure message="x"/></testcase></testsuite></testsuites>')
    counts = release_check.junit_counts(xml)
    assert counts["tests"] == 3 and counts["passed"] == 1 and counts["failed"] == 1 and counts["skipped"] == 1
    assert counts["skips"] == [{"test": "a::s", "reason": "no chrome"}]
    assert release_check.junit_counts(tmp_path / "missing.xml") is None
    digests = release_check.artifact_digests()
    assert digests["files"] > 10 and len(digests["dist_sha256"]) == 64 and "dist/build.json" in digests["digests"]
    env = release_check.environment()
    assert len(env["git_head"]) in (40, 64) and len(env["spt_git_head"]) in (40, 64)
    assert release_check.dependencies()["pytest"]
    text = release_check.human({"decision": "incomplete", "mode": "quick", "certifies_release": False, "environment": env, "artifacts": digests,
                                "dependencies": release_check.dependencies(),
                                "gates": [{"gate": "python", "status": "incomplete", "detail": "x", "data": {"counts": counts, "command": ["-m", "pytest"]}}]})
    assert "INCOMPLETE" in text and "skipped a::s: no chrome" in text and env["git_head"] in text and "certifies nothing" in text


def test_dist_files_must_all_be_tracked_by_git(monkeypatch):
    status, detail = release_check.gate_tracked()
    assert status == "passed", detail
    monkeypatch.setattr(release_check, "git_lines", lambda root, *a: ["dist/index.html"])
    status, detail = release_check.gate_tracked()
    assert status == "failed" and "not tracked by git: dist/js" in detail


def test_the_pair_gate_passes_here_and_fails_when_the_contract_does_not_hold(monkeypatch):
    assert release_check.gate_pair()[0] == "passed"
    from applications.spt.app import compat
    monkeypatch.setattr(compat, "OPERATIONS", frozenset({"definitely_not_an_operation"}))
    status, detail = release_check.gate_pair()
    assert status == "failed" and "definitely_not_an_operation" in detail


def test_a_node_total_of_zero_skips_is_not_a_skip_but_a_real_skip_still_is():
    assert release_check.node_skips("20 stages passed\n# tests 20\n# skipped 0\n# fail 0") == []
    assert release_check.node_skips("# skipped 2") == ["# skipped 2"]
    assert release_check.node_skips("SKIPPED native section coverage: missing feature") != []
    assert release_check.node_skips("skip: no Chromium here") != []
