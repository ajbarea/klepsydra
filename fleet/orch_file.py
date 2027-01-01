"""Where the orchestrator keeps its state: lib.sh's orch_files, for the Python readers (klepsydra#451)."""

from __future__ import annotations

import os
from pathlib import Path


def state_files(state: Path) -> list[Path]:
    """ORCHESTRATOR.md in the STATE folder, or HEPH.md, its name before, until `fleet install` has
    moved it; both when they are two files, since none is chosen. FLEET_HEPH names another instead."""
    if other := os.environ.get("FLEET_HEPH"):
        return [Path(other)]
    new, old = state / "ORCHESTRATOR.md", state / "HEPH.md"
    if not new.is_file():
        return [old if old.is_file() else new]
    return [new] if not old.is_file() or old.samefile(new) else [new, old]
