"""Compatibility entry point: python -m applications.spt [deck.spt]."""

import sys


FIX_ENGINE = ("Use a SLAI checkout that contains src/utils/presentation_formats (and src/utils/spt.py). Check `git status` and `git log` in the SLAI "
              "folder: if the engine files are missing, a branch was reset or a revert was merged; restore them from a revision that has them, then start SPT again.")


def _engine_missing(exc):
    """A SLAI checkout without the presentation engine is reported in a sentence, with the way out, not as a traceback."""
    # Written out here because importing the application's own modules needs the engine that is missing; a test keeps it equal to compat.FIX_ENGINE.
    print(f"  [ERROR] SLAI engine: cannot be imported ({type(exc).__name__}: {exc})\n          -> {FIX_ENGINE}\n"
          "Cannot start: 1 blocking problem(s), 0 warning(s).")
    return 1


if __name__ == "__main__":
    try:
        import src.utils.spt  # noqa: F401  the engine SPT edits with
    except ImportError as exc:
        raise SystemExit(_engine_missing(exc))
    from .app.cli import run

    raise SystemExit(run())
else:
    from .app.cli import DEFAULT_PORT, JSONSCHEMA, PILLOW, ROOT, TITLE, findings, main, run  # noqa: F401
