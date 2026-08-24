from __future__ import annotations

from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any

import pytest

from agent_context_engine import SQLiteEventLedger

LedgerFactory = Callable[..., SQLiteEventLedger]


@pytest.fixture
def ledger_factory() -> Iterator[LedgerFactory]:
    """Create ledgers that are deterministically closed after each test."""

    opened: list[SQLiteEventLedger] = []

    def create(path: str | Path, **kwargs: Any) -> SQLiteEventLedger:
        ledger = SQLiteEventLedger(path, **kwargs)
        opened.append(ledger)
        return ledger

    yield create

    for ledger in reversed(opened):
        ledger.close()
