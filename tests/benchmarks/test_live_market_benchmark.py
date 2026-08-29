from __future__ import annotations

from pathlib import Path

import pytest
from benchmarks.market.live import LiveBenchmarkError, read_gemini_api_key

VALID_KEY = "AIza" + "A" * 35


def test_environment_key_takes_precedence_without_reading_dotenv(tmp_path: Path) -> None:
    missing = tmp_path / "missing.env"

    assert read_gemini_api_key(missing, {"GEMINI_API_KEY": VALID_KEY}) == VALID_KEY


def test_dotenv_is_parsed_as_data_not_shell(tmp_path: Path) -> None:
    dotenv = tmp_path / ".env"
    dotenv.write_text(f"# local only\nGEMINI_API_KEY={VALID_KEY}\n", encoding="utf-8")

    assert read_gemini_api_key(dotenv, {}) == VALID_KEY


@pytest.mark.parametrize(
    "content",
    [
        "",
        "OTHER=value\n",
        "GEMINI_API_KEY=$(touch /tmp/should-not-run)\n",
        f"GEMINI_API_KEY={VALID_KEY}\nGEMINI_API_KEY={VALID_KEY}\n",
    ],
)
def test_missing_malformed_or_duplicate_key_is_rejected(tmp_path: Path, content: str) -> None:
    dotenv = tmp_path / ".env"
    dotenv.write_text(content, encoding="utf-8")

    with pytest.raises(LiveBenchmarkError):
        read_gemini_api_key(dotenv, {})
