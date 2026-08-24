from __future__ import annotations

from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[2]
WORKFLOW = PROJECT_ROOT / ".github" / "workflows" / "ci.yml"
UV_WHEEL_SHA256 = "3e195ccf1ed60c8bb24a6447ce306441a4181d54b602407e09bc56e963911c15"


def test_uv_bootstrap_is_checksum_verified_before_install() -> None:
    workflow = WORKFLOW.read_text()

    assert f'UV_WHEEL_SHA256: "{UV_WHEEL_SHA256}"' in workflow
    assert 'UV_VERSION: "0.12.5"' in workflow
    assert 'UV_WHEEL_FILENAME: "uv-0.12.5-py3-none-manylinux_' in workflow
    assert 'sha256sum "$uv_wheel"' in workflow
    assert '[[ "$actual_sha256" == "$UV_WHEEL_SHA256" ]]' in workflow
    assert 'pip install --no-index --no-deps "$uv_wheel"' in workflow


def test_uv_bootstrap_digests_are_recorded_in_artifact_manifest() -> None:
    workflow = WORKFLOW.read_text()

    assert '"bootstrap_wheel_filename": os.environ["UV_WHEEL_FILENAME"]' in workflow
    assert '"bootstrap_wheel_sha256": os.environ["UV_BOOTSTRAP_WHEEL_SHA256"]' in workflow
    assert '"installed_binary_sha256": os.environ["UV_BINARY_SHA256"]' in workflow
