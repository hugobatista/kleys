from __future__ import annotations

import os
import shutil
import subprocess
from pathlib import Path

import pytest

pytestmark = [
    pytest.mark.unkernel,
    pytest.mark.skipif(
        os.environ.get("KLEYS_RUN_UNKERNEL") != "1",
        reason=(
            "set KLEYS_RUN_UNKERNEL=1 and install Node >= 24 to run the"
            " unkernel end-to-end test"
        ),
    ),
]

_REPO_ROOT = Path(__file__).resolve().parents[2]
_GUEST_SCRIPT = Path(__file__).resolve().parent / "guest_headless.sh"
_UNKERNEL_VERSION = os.environ.get("UNKERNEL_VERSION", "latest")
_NPX = shutil.which("npx")


def _node_major() -> int | None:
    node = shutil.which("node")
    if node is None:
        return None
    result = subprocess.run(
        [node, "--version"], capture_output=True, text=True, check=True
    )
    version = result.stdout.strip().lstrip("v")
    return int(version.split(".", 1)[0])


def _build_wheel(out_dir: Path) -> Path:
    subprocess.run(
        ["uv", "build", "--wheel", "--out-dir", str(out_dir)],
        cwd=_REPO_ROOT,
        check=True,
    )
    wheels = list(out_dir.glob("kleys-*.whl"))
    assert len(wheels) == 1, f"expected one wheel, found {wheels}"
    return wheels[0]


def _run_unkernel(wheel_dir: Path) -> subprocess.CompletedProcess[str]:
    guest_command = (
        "R=__KLEYS_E2E_;"
        " if sh /work/tests/e2e/guest_headless.sh;"
        ' then echo "${R}OK__";'
        ' else echo "${R}FAIL__"; fi'
    )
    input_spec = f"{{30}}{guest_command}\\n{{2}}poweroff\\n"
    command = [
        str(_NPX),
        "--yes",
        f"unkernel@{_UNKERNEL_VERSION}",
        "--distro",
        "debian",
        "--timeout",
        "420",
        "--mount",
        f"{_REPO_ROOT}:/work:ro",
        "--mount",
        f"{wheel_dir}:/wheels:ro",
        "--input",
        input_spec,
    ]
    env = dict(os.environ)
    env.setdefault("NO_COLOR", "1")
    return subprocess.run(
        command,
        capture_output=True,
        text=True,
        timeout=600,
        env=env,
        check=False,
    )


def test_headless_flow_in_unkernel(tmp_path: Path) -> None:
    if _NPX is None:
        pytest.skip("npx is required for the unkernel test")
    major = _node_major()
    if major is None:
        pytest.skip("node is required for the unkernel test")
    if major < 24:
        pytest.skip(f"unkernel requires Node >= 24, found {major}")

    wheel = _build_wheel(tmp_path / "wheels")
    assert wheel.exists()
    assert _GUEST_SCRIPT.exists()

    result = _run_unkernel(wheel.parent)

    output = f"{result.stdout}\n{result.stderr}"
    assert "__KLEYS_E2E_FAIL__" not in output, output
    assert "__KLEYS_E2E_OK__" in output, output
    assert "all headless checks passed" in output, output
