"""Shared SPT application paths and runtime settings."""

from pathlib import Path

from applications.tools.storage import Pref


ROOT = Path(__file__).parent.parent
TOOLS_WEB = ROOT.parent / "tools" / "web"
# SLAI Writer's design pictures are served from Writer's own folder when it is installed, never copied here.
WRITER_ASSETS = ROOT.parent / "slai_writer" / "assets"
APPEARANCE = {
    "theme": Pref(str, allowed=("system", "light", "dark", "contrast")),
    "scale": Pref(float, low=0.85, high=1.4),
    "motion": Pref(str, allowed=("system", "reduce")),
}
UPLOAD_LIMIT = 64 * 1024 * 1024
MOTION_FRAMES = 1800  # longer previews use fewer samples per second
MOTION_LAYER = frozenset({"shift_x", "shift_y", "zoom", "spin", "path_x", "path_y", "path_turn"})

TITLE = "SLAI Presentation"
DEFAULT_PORT = 8772
