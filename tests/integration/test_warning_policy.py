from __future__ import annotations

import os
import subprocess
import sys
import textwrap
import tomllib
from pathlib import Path

import pytest

PROJECT_ROOT = Path(__file__).resolve().parents[2]


def test_unraisable_resource_warnings_are_errors() -> None:
    configuration = tomllib.loads((PROJECT_ROOT / "pyproject.toml").read_text())

    assert (
        "error::pytest.PytestUnraisableExceptionWarning"
        in configuration["tool"]["pytest"]["ini_options"]["filterwarnings"]
    )


@pytest.mark.skipif(
    sys.version_info < (3, 13),
    reason="sqlite3 connection destructors emit ResourceWarning on Python 3.13+",
)
def test_sqlite_destructor_leak_fails_pytest(tmp_path: Path) -> None:
    leak_test = tmp_path / "test_sqlite_leak.py"
    leak_test.write_text(
        textwrap.dedent(
            """
            import gc
            import sqlite3


            def test_leaked_connection():
                connection = sqlite3.connect(":memory:")
                del connection
                gc.collect()
            """
        )
    )

    subprocess_environment = {
        key: value
        for key, value in os.environ.items()
        if not key.startswith(("COVERAGE_", "COV_CORE_"))
    }
    result = subprocess.run(
        [
            sys.executable,
            "-m",
            "pytest",
            "-q",
            "-c",
            str(PROJECT_ROOT / "pyproject.toml"),
            "--override-ini=addopts=",
            str(leak_test),
        ],
        cwd=PROJECT_ROOT,
        capture_output=True,
        check=False,
        env=subprocess_environment,
        text=True,
    )

    assert result.returncode != 0
    assert "PytestUnraisableExceptionWarning" in result.stdout + result.stderr
