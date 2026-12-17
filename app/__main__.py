"""Alternative entry point: python -m applications.spt.app."""

from .cli import run

if __name__ == "__main__":
    raise SystemExit(run())
