from __future__ import annotations

from datetime import UTC, datetime

import pytest

from agent_context_engine import (
    AppendContext,
    ClaimQuery,
    ClaimQueryMode,
    ClaimRecord,
    ClaimStatus,
    IdentityScope,
    MemoryTrust,
    SourceType,
)


def test_identity_scope_normalizes_and_append_context_keeps_trusted_identity() -> None:
    scope = IdentityScope("org:acme/project:cafe\u0301")
    context = AppendContext(
        scope=scope,
        actor_id="trusted-harness",
        source_type=SourceType.USER,
        trust=MemoryTrust.UNTRUSTED,
    )

    assert scope.namespace == "org:acme/project:caf\u00e9"
    assert context.scope is scope
    assert context.actor_id == "trusted-harness"


@pytest.mark.parametrize("value", ["", " ", 42, None])
def test_identity_scope_rejects_invalid_namespaces(value: object) -> None:
    with pytest.raises((TypeError, ValueError), match="namespace"):
        IdentityScope(value)  # type: ignore[arg-type]


def test_append_context_rejects_untyped_source_and_trust() -> None:
    scope = IdentityScope("org:acme")

    with pytest.raises(TypeError, match="source_type"):
        AppendContext(
            scope=scope,
            actor_id="actor",
            source_type="USER",  # type: ignore[arg-type]
            trust=MemoryTrust.TRUSTED,
        )
    with pytest.raises(TypeError, match="trust"):
        AppendContext(
            scope=scope,
            actor_id="actor",
            source_type=SourceType.USER,
            trust="trusted",  # type: ignore[arg-type]
        )


def test_claim_record_exposes_structured_bitemporal_provenance() -> None:
    timestamp = datetime(2026, 8, 26, tzinfo=UTC)
    claim = ClaimRecord(
        claim_id="claim-1",
        namespace="org:acme",
        subject_id="project:atlas",
        predicate="owner",
        value="Ada",
        value_type="string",
        valid_from=timestamp,
        valid_to=None,
        transaction_from=timestamp,
        transaction_to=None,
        source_event_id="event-1",
        source_event_hash="a" * 64,
        epoch_id="epoch-1",
        ledger_position=1,
        actor_id="actor-1",
        source_type=SourceType.USER,
        trust=MemoryTrust.TRUSTED,
        authority="project-owner",
        status=ClaimStatus.ACTIVE,
        supersedes=None,
    )

    assert claim.value == "Ada"
    assert claim.status is ClaimStatus.ACTIVE
    assert claim.valid_to is None


def test_claim_query_enforces_typed_temporal_modes() -> None:
    timestamp = datetime(2026, 3, 15, tzinfo=UTC)

    current = ClaimQuery(
        subject_id="project:atlas",
        predicate="production_region",
        mode=ClaimQueryMode.CURRENT,
    )
    historical = ClaimQuery(
        subject_id="project:atlas",
        predicate="production_region",
        mode=ClaimQueryMode.AS_OF,
        valid_at=timestamp,
    )
    known = ClaimQuery(
        subject_id="project:atlas",
        predicate="production_region",
        mode=ClaimQueryMode.AS_KNOWN_AT,
        valid_at=timestamp,
        known_at=timestamp,
    )

    assert current.valid_at is None
    assert historical.valid_at == timestamp
    assert known.known_at == timestamp


@pytest.mark.parametrize(
    "query",
    [
        ClaimQuery(
            subject_id="project:atlas",
            predicate="production_region",
            mode=ClaimQueryMode.AS_OF,
            valid_at=datetime(2026, 3, 15, tzinfo=UTC),
        ),
    ],
)
def test_claim_query_is_immutable(query: ClaimQuery) -> None:
    with pytest.raises((AttributeError, TypeError)):
        query.subject_id = "changed"  # type: ignore[misc]


@pytest.mark.parametrize(
    "kwargs",
    [
        {"mode": ClaimQueryMode.AS_OF},
        {"mode": ClaimQueryMode.CURRENT, "valid_at": datetime(2026, 3, 15, tzinfo=UTC)},
        {"mode": ClaimQueryMode.AS_KNOWN_AT},
        {
            "mode": ClaimQueryMode.AS_OF,
            "valid_at": datetime(2026, 3, 15),
        },
    ],
)
def test_claim_query_rejects_invalid_mode_field_combinations(kwargs: dict[str, object]) -> None:
    with pytest.raises((TypeError, ValueError)):
        ClaimQuery(
            subject_id="project:atlas",
            predicate="production_region",
            **kwargs,  # type: ignore[arg-type]
        )
