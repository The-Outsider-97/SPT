"""Compatibility entry point: python -m applications.spt [deck.spt]."""

from .app.cli import DEFAULT_PORT, JSONSCHEMA, PILLOW, ROOT, TITLE, findings, main, run

if __name__ == "__main__":
    raise SystemExit(run())
