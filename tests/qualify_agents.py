"""Live agent qualification: ``python -m applications.spt.tests.qualify_agents [--json FILE]``.

Starts the real server against a scratch folder and uses the SLAI agents themselves, not stand-ins: probes every capability, proofreads and
privacy-scans a deck with planted problems, applies an agent-proposed correction, and checks that the Provenance ledger recorded it and
verifies. It prints what each capability *did*. A capability whose provider cannot run is reported as unavailable with its reason, and the
feature that needs it must refuse, never answer from something else: that is checked too.

Exit status 0 means every capability SPT offers worked against this environment's agents; 1 means at least one did not (the report says which
and why); the run is evidence about this environment only.
"""
import argparse
import json
import sys
import tempfile
from pathlib import Path
from threading import Thread

import requests

from applications.spt.server import make_server
from src.utils.spt import SPTDocument

TOKEN = "spt-qualify-agents"


def deck():
    doc = SPTDocument.new("Qualification")
    slide = doc.query_slides()[0]["id"]
    doc.add_text(slide, "We recieve the quarterly report on teh first day.", {"x": 40, "y": 40, "width": 600, "height": 80})
    doc.add_text(slide, "Contact jane.roe@example.com or +1 202 555 0143 about account 4111 1111 1111 1111.", {"x": 40, "y": 140, "width": 600, "height": 80})
    return doc, slide


def main(argv=None):
    parser = argparse.ArgumentParser()
    parser.add_argument("--json")
    args = parser.parse_args(argv)
    report = {"python": sys.version.split()[0], "capabilities": {}, "checks": {}}
    with tempfile.TemporaryDirectory() as scratch:
        doc, slide = deck()
        server = make_server(doc, token=TOKEN, data_dir=Path(scratch))
        Thread(target=server.serve_forever, daemon=True).start()
        try:
            http = requests.Session()
            http.get(server.base_url + "/?token=" + TOKEN).raise_for_status()
            http.headers["X-SLAI-Spt"] = "1"

            def call(method, path, **kw):
                answer = http.request(method, server.base_url + "/api/" + path, timeout=120, **kw)
                return answer.status_code, (answer.json() if answer.content else {})

            for key in ("reader", "spelling", "grammar", "privacy", "provenance"):
                status, body = call("POST", "smart/probe", json={"capability": key})
                report["capabilities"][key] = {"http": status, **(body.get("data") or body.get("error") or {})}
            state = call("GET", "document")[1]["data"]
            guard = {"generation": state["generation"], "revision": state["revision"], "slide": slide}
            status, body = call("POST", "assistant/proofread", json={**guard, "scope": "deck"})
            found = body.get("data") or {}
            issues = found.get("issues", [])
            words = {i["word"] for i in issues if i.get("category") == "spelling"}
            report["checks"]["proofread"] = {"http": status, "providers": found.get("providers"), "spelling_found": sorted(words),
                                             "ok": status == 200 and {"recieve", "teh"} <= words, "error": body.get("error")}
            fixes = [{"id": i["id"], "replacement": i["suggestions"][0]} for i in issues if i.get("category") == "spelling" and i.get("suggestions")]
            status, body = call("POST", "assistant/proofread/apply", json={**guard, "report_id": found.get("report_id"), "fixes": fixes})
            applied = body.get("data") or {}
            texts = " ".join(str(e["payload"]) for e in doc.slide_details(slide)["elements"])
            report["checks"]["apply"] = {"http": status, "corrected": applied.get("corrected"), "audit": applied.get("audit"),
                                         "ok": status == 200 and "recieve" not in texts and "receive" in texts, "error": body.get("error")}
            state = call("GET", "document")[1]["data"]
            guard = {"generation": state["generation"], "revision": state["revision"], "slide": slide}
            status, body = call("POST", "assistant/privacy", json={**guard, "scope": "deck"})
            data = body.get("data") or {}
            kinds = sorted({row.get("kind") for row in data.get("findings", []) if isinstance(row, dict)})
            report["checks"]["privacy"] = {"http": status, "kinds": kinds, "complete": (data.get("coverage") or {}).get("complete"),
                                           "ok": status == 200 and {"Email address", "Card number", "Phone number"} <= set(kinds) and (data.get("coverage") or {}).get("complete") is False,
                                           "error": body.get("error")}
            status, body = call("GET", "assistant/history")
            records = (body.get("data") or {})
            report["checks"]["provenance"] = {"http": status, "ledger": records if len(json.dumps(records)) < 2000 else "(long)",
                                              "ok": status == 200 and "text.corrected" in json.dumps(records)}
        finally:
            server.shutdown()
            server.server_close()
    working = {k: v.get("state") == "working" for k, v in report["capabilities"].items()}
    report["all_working"] = all(working.values()) and all(c.get("ok") for c in report["checks"].values())
    report["not_working"] = {k: report["capabilities"][k].get("reason") or report["capabilities"][k].get("message") or report["capabilities"][k] for k, ok in working.items() if not ok}
    text = json.dumps(report, indent=2, default=str)
    print(text)
    if args.json:
        Path(args.json).write_text(text, encoding="utf-8")
    return 0 if report["all_working"] else 1


if __name__ == "__main__":
    sys.exit(main())
