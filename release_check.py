"""One command for the release gates: ``python -m applications.spt.release_check`` (``--quick`` leaves out the browser suites).

It runs what the documentation says a release needs and reports what actually happened, including skipped tests, and exits
with 1 unless every required gate passes. Quick mode is diagnostic, never a release pass. Nothing here is a substitute for running the suites on the platforms that matter: the report says
which platform and which zlib built it, so a green result from one machine is not read as a green result for every machine.

Gates, in order:
  1. environment: full revisions, platform, Python, zlib, Node, TypeScript, dependency versions (recorded, not judged)
  2. pair: the installed SLAI engine satisfies what this SPT needs (operations, capabilities, format version)
  3. tree: both repositories are committed, so the revisions in the report are what was tested
  4. types: ``tsc --noEmit`` for SPT
  5. build: the committed ``dist/`` equals a fresh compile of the sources (not just a matching source record)
  6. tracked: every file under ``dist/`` is tracked by git (an ignore rule once left new compiled modules out of the repository)
  7. python: format, application, shared-server and browser tests, with counts from the JUnit record and every skip listed
  8. node: the Node browser suite (unless --quick)
  9. agents: the live SLAI agents (Reader, Language, Privacy, Provenance) do their work through the running server (unless --quick);
     a provider that cannot run makes this gate incomplete, with the reason, and the feature that needs it refuses instead of substituting

Strict mode (the default) ends in one of three decisions: ``ready`` (every gate passed), ``not_ready`` (a gate failed) or ``incomplete``
(a gate was skipped, left out, or could not show it ran what it claims). Only ``ready`` exits 0. ``--quick`` never says ``ready``: it exists
to find problems fast and the report says it certifies nothing. The report records the commands, durations, test counts, skips, dependency
versions and a digest of everything under ``dist/``, as JSON (``--json``) and as text (``--report``).
"""
from __future__ import annotations

import argparse
import filecmp
import json
import os
import platform
import re
import shutil
import subprocess
import sys
import tempfile
import time
import xml.etree.ElementTree as ET
import zlib
import hashlib
import importlib.metadata
from pathlib import Path

APP = Path(__file__).resolve().parent
ROOT = APP.parent.parent
PYTEST = [
    "tests/presentation_formats", "applications/spt/tests", "applications/tools/tests/test_server.py",
]
IGNORED_NOISE = re.compile(r"accounts\.google\.com|agent-proxy|If a host that you know|Allowed domains are set|Use the Read tool")


def run(command, *, cwd=ROOT, env=None, timeout=1800):
    started = time.time()
    done = subprocess.run(command, cwd=cwd, env={**os.environ, **(env or {})}, capture_output=True, text=True, timeout=timeout)
    text = "\n".join(line for line in (done.stdout + done.stderr).splitlines() if not IGNORED_NOISE.search(line))
    return done.returncode, text, round(time.time() - started, 1)


def tool(*names):
    return next((found for found in (shutil.which(n) for n in names) if found), None)


def environment():
    def version(command):
        try:
            return subprocess.run(command, capture_output=True, text=True, timeout=30).stdout.strip() or None
        except (OSError, subprocess.SubprocessError):
            return None

    npx = tool("npx", "npx.cmd")
    return {
        "platform": platform.platform(), "python": platform.python_version(), "zlib": f"{zlib.ZLIB_VERSION} (runtime {zlib.ZLIB_RUNTIME_VERSION})",
        "node": version(["node", "--version"]), "typescript": version([npx, "tsc", "--version"]) if npx else None,
        "git_head": version(["git", "-C", str(ROOT), "rev-parse", "HEAD"]),
        "spt_git_head": version(["git", "-C", str(APP), "rev-parse", "HEAD"]),
        "spt_changed_files": len((version(["git", "-C", str(APP), "status", "--short"]) or "").splitlines()),
        "git_changed_files": len((version(["git", "-C", str(ROOT), "status", "--short"]) or "").splitlines()),
    }


DEPENDENCIES = ("pytest", "playwright", "jsonschema", "Pillow", "requests", "sldc")


def dependencies():
    found = {}
    for name in DEPENDENCIES:
        try:
            found[name] = importlib.metadata.version(name)
        except importlib.metadata.PackageNotFoundError:
            found[name] = None
    return found


def artifact_digests():
    """SHA-256 of every file under ``dist/`` and one digest over all of them, so a report names exactly the client it tested."""
    files = {p.relative_to(APP).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest() for p in sorted((APP / "dist").rglob("*")) if p.is_file()}
    overall = hashlib.sha256("\n".join(f"{k} {v}" for k, v in files.items()).encode()).hexdigest()
    return {"dist_sha256": overall, "files": len(files), "digests": files}


def git_lines(root, *args):
    done = subprocess.run(["git", "-C", str(root), *args], capture_output=True, text=True, timeout=60)
    return done.stdout.splitlines() if done.returncode == 0 else None


def gate_pair():
    sys.path.insert(0, str(ROOT))
    from applications.spt.app.compat import check_pair
    found = check_pair()
    bad = [f for f in found if f.status == "error"]
    text = "\n".join(f"{f.status:5} {f.name}: {f.detail}" + (f"\n      -> {f.fix}" if f.fix and f.status != "ok" else "") for f in found)
    return ("failed" if bad else "passed"), text


def gate_tree():
    """A report is evidence about a commit only if the commit is what was tested."""
    dirty = {}
    for label, root in (("SLAI", ROOT), ("SPT", APP)):
        # SPT is its own repository; a copy of it that SLAI also tracks is not what was tested here, so it does not count as SLAI's change.
        lines = git_lines(root, "status", "--short", "--untracked-files=no", *(["--", ".", ":(exclude)applications/spt"] if root == ROOT else []))
        if lines is None:
            return "incomplete", f"{label} is not a git checkout, so the revision cannot be named"
        if lines:
            dirty[label] = lines
    if dirty:
        return "incomplete", "uncommitted changes, so the revisions below are not what was tested:\n" + "\n".join(
            f"{k}: {len(v)} file(s), for example {v[0]}" for k, v in dirty.items())
    vendored = git_lines(ROOT, "ls-files", "--", "applications/spt")
    note = f"\nNote: SLAI also tracks {len(vendored)} files under applications/spt; this run tested the SPT repository's copy, not those." if vendored else ""
    return "passed", "both repositories are committed" + note


def gate_tracked():
    on_disk = {p.relative_to(APP).as_posix() for p in (APP / "dist").rglob("*") if p.is_file()}
    tracked = git_lines(APP, "ls-files", "--", "dist")
    if tracked is None:
        return "incomplete", "SPT is not a git checkout"
    left_out = sorted(on_disk - set(tracked))
    gone = sorted(set(tracked) - on_disk)
    problems = [f"not tracked by git: {p}" for p in left_out[:15]] + [f"tracked but missing: {p}" for p in gone[:15]]
    return ("failed" if problems else "passed"), "\n".join(problems) or f"all {len(on_disk)} files under dist/ are tracked"


def gate_types():
    npx = tool("npx", "npx.cmd")
    if not npx:
        return "skipped", "npx is not installed"
    code, text, seconds = run([npx, "tsc", "-p", "tsconfig.json", "--noEmit"], cwd=APP)
    return ("passed" if code == 0 else "failed"), text.strip() or f"no type errors ({seconds} s)"


def gate_build():
    """The compiled client in dist/ must be exactly what the sources compile to now."""
    npx = tool("npx", "npx.cmd")
    if not npx:
        return "skipped", "npx is not installed"
    with tempfile.TemporaryDirectory() as out:
        code, text, _ = run([npx, "tsc", "-p", "tsconfig.build.json", "--outDir", out], cwd=APP)
        if code:
            return "failed", text.strip()
        stale = []
        compiled = sorted(Path(out).rglob("*.js"))
        if not compiled:
            return "failed", "TypeScript produced no client modules."
        for built in compiled:
            shipped = APP / "dist" / "js" / built.relative_to(out)
            if not shipped.is_file():
                stale.append(f"missing {shipped.relative_to(APP).as_posix()}")
            elif not filecmp.cmp(built, shipped, shallow=False) and built.read_bytes().replace(b"\r\n", b"\n") != shipped.read_bytes().replace(b"\r\n", b"\n"):
                stale.append(f"differs {shipped.relative_to(APP).as_posix()}")
        extra = [p.relative_to(APP).as_posix() for p in (APP / "dist" / "js").rglob("*.js") if not (Path(out) / p.relative_to(APP / "dist" / "js")).is_file()]
        stale += [f"not produced by the sources: {p}" for p in extra]
    sys.path.insert(0, str(ROOT))
    from applications.tools import startup
    changed = startup.client_changes(APP, APP / "dist")
    problems = stale + ([f"source changed since the build record: {c}" for c in changed] if changed else (["dist/build.json is missing"] if changed is None else []))
    for name in ("index.html", "present.html", "styles.css"):
        if (APP / "src" / "client" / name).read_bytes().replace(b"\r\n", b"\n") != (APP / "dist" / name).read_bytes().replace(b"\r\n", b"\n"):
            problems.append(f"differs dist/{name}")
    return ("failed" if problems else "passed"), "\n".join(problems[:20]) or "dist/ matches a fresh compile of the sources"


def junit_counts(path):
    """Counts and skip reasons from a JUnit file; ``None`` when the run left no usable record."""
    try:
        root = ET.parse(path).getroot()
    except (OSError, ET.ParseError):
        return None
    cases = list(root.iter("testcase"))
    skipped = [(c.get("classname", "") + "::" + c.get("name", ""), (c.find("skipped").get("message") or "").strip()) for c in cases if c.find("skipped") is not None]
    failed = [c for c in cases if c.find("failure") is not None]
    errored = [c for c in cases if c.find("error") is not None]
    return {"tests": len(cases), "passed": len(cases) - len(skipped) - len(failed) - len(errored), "failed": len(failed), "errors": len(errored),
            "skipped": len(skipped), "skips": [{"test": t, "reason": r} for t, r in skipped]}


def gate_python(quick):
    with tempfile.TemporaryDirectory() as scratch:
        record = Path(scratch) / "junit.xml"
        args = [sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider", "-c", os.devnull, "--rootdir=tests/presentation_formats",
                "--confcutdir=tests/presentation_formats", "-rsfE", f"--junitxml={record}", *PYTEST]
        if quick:
            args += ["-k", "not browser and not Browser"]
        code, text, seconds = run(args, env={"PYTHONPATH": os.pathsep.join([str(ROOT), str(ROOT / "tests" / "presentation_formats")])})
        counts = junit_counts(record)
    summary = next((line for line in reversed(text.splitlines()) if re.search(r"\d+ (passed|failed)", line)), "no summary line")
    skips = [line for line in text.splitlines() if line.startswith("SKIPPED")]
    detail = f"{summary} ({seconds} s)" + ("\n" + "\n".join(skips) if skips else "")
    failures = [line for line in text.splitlines() if line.startswith("FAILED") or line.startswith("ERROR")]
    deselected = bool(re.search(r"\d+ deselected", summary))
    incomplete = bool(skips or re.search(r"\d+ (?:skipped|xfailed|xpassed|deselected)", summary))
    if counts is None and not quick:
        incomplete, detail = True, detail + "\nNo JUnit record was written, so the test counts cannot be stated."
    status = "failed" if code else "incomplete" if incomplete or summary == "no summary line" else "passed"
    return status, detail + ("\n" + "\n".join(failures) if failures else ""), {"command": args[1:], "counts": counts, "deselected_by_filter": deselected}


def node_skips(text):
    """Lines of the Node suite's output that report a skipped stage. The suite prints a total (``# skipped 0``); a zero is not a skip."""
    return [line for line in text.splitlines()
            if re.search(r"\bSKIPPED\b", line) or re.search(r"#\s*skipped\s+[1-9]\d*", line, re.I) or re.search(r"^\s*(?:skip|skipping)\b", line, re.I)]


def gate_node():
    command = [sys.executable, "applications/spt/tests/browser.py"]
    code, text, seconds = run(command, env={"PYTHONPATH": str(ROOT)})
    skips = node_skips(text)
    stages = [line for line in text.splitlines() if line.rstrip().endswith("passed")]
    status = "failed" if code else "incomplete" if skips or not stages else "passed"
    detail = "\n".join(text.splitlines()[-6:] + skips) + f"\n({seconds} s, {len(stages)} stage summaries ending in passed)"
    return status, detail, {"command": command[1:], "stages_reported_passed": len(stages), "skips": skips}


def gate_agents():
    command = [sys.executable, "-m", "applications.spt.tests.qualify_agents"]
    code, text, seconds = run(command, env={"PYTHONPATH": str(ROOT)}, timeout=900)
    try:
        found = json.loads(text[text.index("{"):text.rindex("}") + 1])
    except ValueError:
        return "failed", f"the qualification did not report ({seconds} s):\n" + "\n".join(text.splitlines()[-8:]), {"command": command[1:]}
    broken = [k for k, c in found["checks"].items() if not c.get("ok")]
    absent = found["not_working"]
    status = "failed" if broken else "incomplete" if absent else "passed"
    detail = f"{len(found['capabilities']) - len(absent)} of {len(found['capabilities'])} capabilities working, checks failing: {broken or 'none'} ({seconds} s)"
    detail += "".join(f"\n  unavailable {k}: {v}" for k, v in absent.items())
    return status, detail, {"command": command[1:], "report": found}


def human(report):
    """The same facts as the JSON, for a person reading the evidence."""
    env = report["environment"]
    lines = [f"# SPT release check: {report['decision'].upper().replace('_', ' ')}", "",
             f"Mode: {report['mode']}" + ("" if report["certifies_release"] else " (certifies nothing; run without --quick for a release decision)"),
             f"Platform: {env.get('platform')}; Python {env.get('python')}; zlib {env.get('zlib')}; Node {env.get('node')}; TypeScript {env.get('typescript')}",
             f"SLAI revision: {env.get('git_head')}", f"SPT revision: {env.get('spt_git_head')}",
             f"Client digest (dist/): {report['artifacts'].get('dist_sha256')} ({report['artifacts'].get('files')} files)",
             "Dependencies: " + ", ".join(f"{k} {v}" for k, v in report["dependencies"].items() if v), "", "| Gate | Status | Seconds |", "| --- | --- | --- |"]
    lines += [f"| {g['gate']} | {g['status']} | {g.get('duration_s', '')} |" for g in report["gates"]]
    for g in report["gates"]:
        counts = (g.get("data") or {}).get("counts")
        lines += ["", f"## {g['gate']}: {g['status']}"] + ([f"Command: `{' '.join(g['data']['command'])}`"] if (g.get("data") or {}).get("command") else [])
        if counts:
            lines.append(f"Tests {counts['tests']}: passed {counts['passed']}, failed {counts['failed']}, errors {counts['errors']}, skipped {counts['skipped']}")
            lines += [f"- skipped {s['test']}: {s['reason']}" for s in counts["skips"]]
        lines += ["", "```", g["detail"].strip(), "```"]
    lines += ["", "Nothing here is evidence for platforms, assistive technology or office programs this run did not use."]
    return "\n".join(lines) + "\n"


def decide(gates, quick):
    failed = [g["gate"] for g in gates if g["status"] == "failed"]
    incomplete = [g["gate"] for g in gates if g["status"] not in {"passed", "failed"}]
    if failed:
        return "not_ready", failed, incomplete
    if incomplete or quick:
        return "incomplete", failed, incomplete + (["quick mode"] if quick and not incomplete else [])
    return "ready", failed, incomplete


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--quick", action="store_true", help="leave out the browser suites (never a release decision)")
    parser.add_argument("--json", metavar="FILE", help="also write the report as JSON")
    parser.add_argument("--report", metavar="FILE", help="also write the report as text for a person to read")
    args = parser.parse_args(argv)
    report = {"schema": 1, "mode": "quick" if args.quick else "strict", "certifies_release": not args.quick, "started": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
              "environment": environment(), "dependencies": dependencies(), "gates": []}
    gates = [("pair", gate_pair), ("tree", gate_tree), ("types", gate_types), ("build", gate_build), ("tracked", gate_tracked),
             ("python", lambda: gate_python(args.quick))]
    gates.append(("node", (lambda: ("incomplete", "Browser suites were left out (--quick).")) if args.quick else gate_node))
    gates.append(("agents", (lambda: ("incomplete", "Live agent qualification was left out (--quick).")) if args.quick else gate_agents))
    print(json.dumps(report["environment"], indent=2))
    for name, gate in gates:
        began = time.time()
        try:
            result = gate()
            status, detail, data = (*result, None)[:3] if len(result) == 2 else result
        except subprocess.TimeoutExpired as exc:
            status, detail, data = "failed", f"timed out after {exc.timeout} s: {exc.cmd}", {"failure_class": "timeout"}
        except (OSError, subprocess.SubprocessError, ImportError) as exc:
            status, detail, data = "failed", f"{type(exc).__name__}: {exc}", {"failure_class": "environment"}
        report["gates"].append({"gate": name, "status": status, "detail": detail, "duration_s": round(time.time() - began, 1), "data": data})
        print(f"\n[{status.upper():7}] {name}\n{detail}")
    report["artifacts"] = artifact_digests()
    report["finished"] = time.strftime("%Y-%m-%dT%H:%M:%S%z")
    report["decision"], failed, incomplete = decide(report["gates"], args.quick)
    report["ready"] = report["decision"] == "ready"
    reasons = ([f"{', '.join(failed)} failed"] if failed else []) + ([f"{', '.join(incomplete)} incomplete"] if incomplete else [])
    print("\n" + ("RELEASE GATES PASSED on this environment." if report["ready"] else f"{report['decision'].upper().replace('_', ' ')}: " + "; ".join(reasons) + "."))
    if args.json:
        Path(args.json).write_text(json.dumps(report, indent=2), encoding="utf-8")
    if args.report:
        Path(args.report).write_text(human(report), encoding="utf-8")
    return 0 if report["ready"] else 1


if __name__ == "__main__":
    sys.exit(main())
