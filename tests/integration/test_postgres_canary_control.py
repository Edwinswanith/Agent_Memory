from __future__ import annotations

import os
from concurrent.futures import ThreadPoolExecutor

import pytest

from agent_context_engine.operations import PostgresCanaryKillSwitch

POSTGRES_DSN = os.environ.get("ACE_TEST_POSTGRES_DSN")

pytestmark = pytest.mark.skipif(
    not POSTGRES_DSN,
    reason="ACE_TEST_POSTGRES_DSN is required for the PostgreSQL integration test",
)


def test_postgres_kill_switch_is_shared_and_first_writer_wins() -> None:
    assert POSTGRES_DSN is not None
    scope = "integration-shared-first-writer"
    first = PostgresCanaryKillSwitch(POSTGRES_DSN, scope=scope)
    second = PostgresCanaryKillSwitch(POSTGRES_DSN, scope=scope)

    with ThreadPoolExecutor(max_workers=2) as executor:
        futures = [
            executor.submit(first.activate, "FIRST_CANDIDATE"),
            executor.submit(second.activate, "SECOND_CANDIDATE"),
        ]
        for future in futures:
            future.result()

    assert first.active is True
    assert second.active is True
    assert first.reason == second.reason
    assert first.reason in {"FIRST_CANDIDATE", "SECOND_CANDIDATE"}


def test_postgres_control_scopes_are_isolated() -> None:
    assert POSTGRES_DSN is not None
    active = PostgresCanaryKillSwitch(POSTGRES_DSN, scope="integration-active")
    inactive = PostgresCanaryKillSwitch(POSTGRES_DSN, scope="integration-inactive")

    active.activate("DRILL")

    assert active.active is True
    assert inactive.active is False
    assert inactive.reason is None
