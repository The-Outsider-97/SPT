"""The contract between SPT (this application) and the SLAI engine it edits with, checked when SPT starts.

SPT and SLAI are separate repositories that are always used together. A copy of SPT run against an engine that is older, newer or
partly missing fails in confusing ways (an edit that is refused, a button that does nothing, an import error half way through a
session). This module turns that into one finding with the command that fixes it.

What is checked is *observed*, not read from a version string: the engine is imported, each operation SPT sends is offered to a
scratch document and must not come back "unsupported", and the capability flags the client relies on are read from the engine.

``CONTRACT`` is the list of what this SPT needs. ``tests/test_compat.py`` fails when the client or server starts sending an operation
that is not listed here, so the list cannot quietly fall behind the code.
"""
from __future__ import annotations

import re
from typing import Callable

from applications.tools.startup import Finding

CONTRACT_VERSION = 1
#: Format versions this SPT reads and writes: (minimum, exclusive maximum major).
FORMAT_MIN = (1, 0, 0)
FORMAT_MAX_MAJOR = 2

#: Every operation the client or the server of this SPT sends to the engine.
OPERATIONS = frozenset("""
add_animation add_effect add_element add_placeholder add_section add_slide apply_motion_preset arrange_elements bind_dataset
convert_shape_to_outline duplicate_section duplicate_slide edit_keys edit_table fill_placeholders find_replace group_elements
insert_chart insert_connector insert_diagram insert_object insert_shape insert_table paint_animation paste_keys place_elements
put_dataset remove_dataset remove_element remove_section remove_slide rename_presentation reorder_slides resize_canvas
restore_placeholder rotate_elements set_animation_sequence set_chart set_connector set_diagram set_effect_sound set_guides
set_layout set_margins set_motion_path set_music set_object_action set_parent set_rich_text set_session_binding
set_session_variables set_shape_params set_slide_link set_superimposed_layer set_text set_theme set_transition ungroup_elements
update_element update_section update_slide update_tracks use_placeholder
""".split())

#: Words the client puts in an ``op`` field that are not engine operations (actions of declarative interactions).
NOT_ENGINE_OPERATIONS = frozenset({"feedback", "navigate", "return", "set"})

#: Capability flags the client switches features on, from ``capabilities()`` of the engine: (path, why SPT needs it).
CAPABILITIES = (
    (("native", "editable"), "editing .spt files"),
    (("editor", "arrange"), "arranging objects"),
    (("editor", "undo_redo"), "undo and redo"),
    (("playback", "slide_links"), "links between slides"),
    (("playback", "history_return"), "returning to the previous visit"),
    (("playback", "declarative_interactions"), "interactive presentations"),
    (("playback", "presenter_notes"), "speaker notes"),
)

FIX_ENGINE = ("Use a SLAI checkout that contains src/utils/presentation_formats (and src/utils/spt.py). Check `git status` and `git log` in the SLAI "
              "folder: if the engine files are missing, a branch was reset or a revert was merged; restore them from a revision that has them, then start SPT again.")
FIX_SAME_PAIR = "Update SLAI and SPT together: pull the SLAI branch SPT was released with, then this repository, and rebuild with `npm run build` in applications/spt."


def _tuple(text: str) -> tuple[int, ...]:
    return tuple(int(n) for n in re.findall(r"\d+", str(text))[:3])


def engine_modules():
    """The engine's facade and the things SPT asks of it. Raises ``ImportError`` when the engine is not there."""
    from src.utils import spt as engine
    return engine


def probe_operations(names, engine=None) -> list[str]:
    """The names the engine does not recognise. Each is offered, empty, to its own scratch document: an engine that knows the operation
    refuses the empty request for another reason (or applies it to the scratch document); one that does not know it says so."""
    engine = engine or engine_modules()
    missing = []
    for name in sorted(names):
        try:
            engine.SPTDocument.new().apply([{"op": name}])
        except Exception as exc:                                                  # any other refusal means the operation exists
            if "unsupported presentation operation" in str(exc):
                missing.append(name)
    return missing


def check_pair(*, engine=None, operations=None, capabilities: Callable[[], dict] | None = None) -> list[Finding]:
    """Findings about the SLAI engine SPT would run on. Errors block start-up; the fix says what to do."""
    operations = OPERATIONS if operations is None else operations
    try:
        engine = engine or engine_modules()
    except ImportError as exc:
        return [Finding("SLAI engine", "error", f"cannot be imported ({type(exc).__name__}: {exc})", FIX_ENGINE)]
    found: list[Finding] = []
    version = getattr(engine, "FORMAT_VERSION", None)
    if version is None:
        found.append(Finding("Format version", "error", "the engine does not report a format version", FIX_SAME_PAIR))
    else:
        have = _tuple(version)
        if have < FORMAT_MIN:
            found.append(Finding("Format version", "error", f"the engine writes {version}, older than the {'.'.join(map(str, FORMAT_MIN))} this SPT needs", FIX_SAME_PAIR))
        elif have[0] >= FORMAT_MAX_MAJOR:
            found.append(Finding("Format version", "error", f"the engine writes {version}; this SPT was built for format {FORMAT_MIN[0]}.x", FIX_SAME_PAIR))
        else:
            found.append(Finding("Format version", "ok", f"{version}"))
    missing = probe_operations(operations, engine)
    if missing:
        shown = ", ".join(missing[:6]) + (f" and {len(missing) - 6} more" if len(missing) > 6 else "")
        found.append(Finding("Engine operations", "error", f"{len(missing)} of {len(operations)} operations SPT sends are not known to the engine: {shown}", FIX_SAME_PAIR))
    else:
        found.append(Finding("Engine operations", "ok", f"all {len(operations)} operations SPT sends are known"))
    try:
        offered = (capabilities or engine.capabilities)()
    except Exception as exc:
        found.append(Finding("Engine capabilities", "error", f"cannot be read ({type(exc).__name__}: {exc})", FIX_SAME_PAIR))
        return found
    lacking = []
    for path, why in CAPABILITIES:
        node = offered
        for key in path:
            node = node.get(key) if isinstance(node, dict) else None
        if node is not True:
            lacking.append(f"{'.'.join(path)} ({why})")
    if lacking:
        found.append(Finding("Engine capabilities", "error", "the engine does not offer: " + "; ".join(lacking), FIX_SAME_PAIR))
    else:
        found.append(Finding("Engine capabilities", "ok", f"{len(CAPABILITIES)} required capabilities offered"))
    return found
