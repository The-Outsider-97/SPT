"""Measure what the presenter window asks of the server (``show.ts`` polls every 350 ms when idle, every 16 ms while something moves).

Run: ``PYTHONPATH=<repo> python -m applications.spt.tests.benchmark_show_polling [--seconds 8] [--json FILE]``

It opens the presenter view in a real browser against a local server and counts the ``/show/frame`` requests, their bytes and the
time the server spent answering them, while the show sits still and while a slide transition is running. It measures; it asserts nothing.
Numbers are for one machine (see the host line) and say how the polling scales, not what a presenter's laptop will do.
"""
from __future__ import annotations

import argparse, json, platform, shutil, statistics, sys, threading, time
from contextlib import contextmanager

from applications.spt import design_review
from applications.spt.server import make_server


@contextmanager
def app(doc):
    server = make_server(doc, token="spt-editor-test")
    thread = threading.Thread(target=server.serve_forever, daemon=True); thread.start()
    try: yield server.base_url
    finally: server.shutdown(); server.server_close(); thread.join()


def sample(page, seconds):
    log = []
    def done(response):
        if "/show/frame" in response.url:
            try: body = response.body()
            except Exception: body = b""
            log.append((time.perf_counter(), len(body)))
    page.on("response", done)
    start = time.perf_counter(); page.wait_for_timeout(int(seconds * 1000)); page.remove_listener("response", done)
    span = time.perf_counter() - start
    gaps = [b[0] - a[0] for a, b in zip(log, log[1:])]
    return {"seconds": round(span, 2), "requests": len(log), "per_second": round(len(log) / span, 1),
            "bytes_per_request": round(statistics.mean(b for _, b in log)) if log else 0,
            "median_gap_ms": round(statistics.median(gaps) * 1000, 1) if gaps else None}


def main(argv=None):
    parser = argparse.ArgumentParser(); parser.add_argument("--seconds", type=float, default=8); parser.add_argument("--json")
    args = parser.parse_args(argv)
    from playwright.sync_api import sync_playwright
    out = {"host": {"platform": platform.platform(), "python": platform.python_version(), "cpus": __import__("os").cpu_count()}}
    with sync_playwright() as driver, app(design_review()) as url:
        browser = driver.chromium.launch(executable_path=shutil.which("chromium") or shutil.which("google-chrome"), headless=True, args=["--no-sandbox"])
        page = browser.new_context(reduced_motion="no-preference").new_page()
        page.goto(url + "/?token=spt-editor-test"); page.wait_for_selector("#status:has-text('Ready')")
        if page.locator("#home").is_visible(): page.locator("#homeBtn").click()
        page.locator("#present").click(); page.wait_for_selector("#showTitle:has-text('Courtyard')")
        page.wait_for_timeout(500)
        out["idle"] = sample(page, args.seconds)
        # Advance and sample straight away: a transition (or an animation cue) sets "moving", which polls at 16 ms.
        page.keyboard.press("ArrowRight"); moving = sample(page, 1.5)
        out["after_advance_1_5s"] = moving
        browser.close()
    print(json.dumps(out, indent=2))
    if args.json: open(args.json, "w").write(json.dumps(out, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
