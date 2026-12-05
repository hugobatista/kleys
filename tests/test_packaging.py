from __future__ import annotations

import tomllib
from pathlib import Path
from typing import Any

_PYPROJECT = Path(__file__).resolve().parents[1] / "pyproject.toml"


def _project() -> dict[str, Any]:
    return tomllib.loads(_PYPROJECT.read_text(encoding="utf-8"))["project"]


def test_headless_extra_declared() -> None:
    extras = _project()["optional-dependencies"]
    assert extras["headless"] == ["keyrings.alt>=5,<6"]


def test_headless_extra_is_not_a_core_dependency() -> None:
    dependencies = _project()["dependencies"]
    assert not any(dep.startswith("keyrings.alt") for dep in dependencies)
