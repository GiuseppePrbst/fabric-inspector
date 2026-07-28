"""Keep tests independent from the developer's Fabric configuration."""

import os
from pathlib import Path

import pytest


@pytest.fixture(autouse=True)
def isolate_runtime_environment(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    """Remove inherited Fabric settings before each synthetic test."""
    for name in tuple(os.environ):
        if name.startswith(("FABRIC_", "ONELAKE_")):
            monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
