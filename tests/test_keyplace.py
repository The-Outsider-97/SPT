"""Where a new key goes on a track (keyplace.ts), run on the compiled client by Node."""
import shutil
import subprocess
from pathlib import Path

import pytest

APP = Path(__file__).resolve().parent.parent


@pytest.mark.skipif(not shutil.which("node"), reason="Node is needed to run the client's modules")
def test_key_placement_extends_holds_and_keeps_every_key_where_it_was_set():
    run = subprocess.run(["node", str(APP / "tests" / "keyplace.mjs")], capture_output=True, text=True, timeout=60)
    assert run.returncode == 0, run.stdout + run.stderr
    assert "keyplace ok" in run.stdout
