"""Offline examples for the recommended runtime and independent implementations."""

import os
from pathlib import Path


def default_adapter():
    """Cargo's default release location. Explicit paths also support the C++ peer."""
    target = Path(
        os.environ.get("CARGO_TARGET_DIR") or Path(__file__).resolve().parents[1] / "target"
    )
    name = "weftlark-replay.exe" if os.name == "nt" else "weftlark-replay"
    return target / "release" / name
