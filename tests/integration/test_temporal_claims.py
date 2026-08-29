from __future__ import annotations

from datetime import UTC, datetime, timedelta, timezone
from pathlib import Path

import pytest

from agent_context_engine import (
    AppendContext,
    ClaimQuery,
    ClaimQueryMode,
    ClaimRecord,
    ClaimStatus,
    EventEnvelope,
    IdempotencyConflictError,
    IdentityScope,
    MemoryNotFoundError,
    MemoryTrust,
    SourceType,
    SQLiteEventLedger,
    SQLiteMemoryEngine,
)

VALID_ORIGINAL = datetime(2026, 8, 1, tzinfo=UTC)
VALID_CORRECTION = datetime(2026, 8, 20, tzinfo=UTC)
EVENT_TIME = datetime(2026, 8, 25, 9, 0, tzinfo=UTC)


def context(namespace: str) -> AppendContext:
    return AppendContext(
        scope=IdentityScope(namespace),
        actor_id="trusted-claim-adapter",
        source_type=SourceType.USER,
        trust=MemoryTrust.TRUSTED,
    )


def engine(tmp_path: Path, namespace: str = "org:acme/user:ada") -> SQLiteMemoryEngine:
    safe_namespace = namespace.replace(":", "-").replace("/", "-")
    return SQLiteMemoryEngine(
        tmp_path / "claims-ledger.sqlite3",
        tmp_path / f"claims-projection-{safe_namespace}.sqlite3",
        append_context=context(namespace),
    )


def _region_history(memory: SQLiteMemoryEngine) -> tuple[ClaimRecord, ClaimRecord]:
    original = memory.remember_claim(
        subject_id="project:atlas",
        predicate="production_region",
        value="AWS eu-west-1",
        claim_id="atlas-region-eu",
        operation_id="atlas-region-original",
        authority="deployment-owner",
        valid_from=VALID_ORIGINAL,
        event_time=EVENT_TIME,
    )
    corrected = memory.correct_claim(
        original.claim_id,
        "AWS us-east-1",
        claim_id="atlas-region-us",
        operation_id="atlas-region-correction",
        valid_from=VALID_CORRECTION,
        event_time=EVENT_TIME + timedelta(hours=1),
    )
    return original, corrected


def test_claim_correction_preserves_bitemporal_history_and_current_state(tmp_path: Path) -> None:
    with engine(tmp_path) as memory:
        original, corrected = _region_history(memory)

        current = memory.get_current("project:atlas", "production_region")
        before = memory.get_as_of(
            "project:atlas",
            "production_region",
            VALID_CORRECTION - timedelta(seconds=1),
        )
        after = memory.get_as_of(
            "project:atlas",
            "production_region",
            VALID_CORRECTION,
        )
        original_explanation = memory.explain_claim(original.claim_id)
        corrected_explanation = memory.explain_claim(corrected.claim_id)

    assert current == corrected
    assert before is not None and before.value == "AWS eu-west-1"
    assert after == corrected
    assert corrected.supersedes == original.claim_id
    assert corrected.status is ClaimStatus.ACTIVE
    assert corrected.source_event_hash != original.source_event_hash
    assert original_explanation.claim.transaction_to == corrected.transaction_from
    assert corrected_explanation.source_event.id == corrected.source_event_id
    assert corrected_explanation.source_event.event_hash == corrected.source_event_hash
    assert [claim.claim_id for claim in corrected_explanation.lineage] == [
        original.claim_id,
        corrected.claim_id,
    ]


def test_get_as_known_at_does_not_retroactively_apply_late_correction(tmp_path: Path) -> None:
    with engine(tmp_path) as memory:
        original, corrected = _region_history(memory)
        known_before_correction = (
            original.transaction_from + (corrected.transaction_from - original.transaction_from) / 2
        )

        previously_known = memory.get_as_known_at(
            "project:atlas",
            "production_region",
            known_before_correction,
            valid_at=VALID_CORRECTION + timedelta(days=1),
        )
        subsequently_known = memory.get_as_known_at(
            "project:atlas",
            "production_region",
            corrected.transaction_from,
            valid_at=VALID_CORRECTION + timedelta(days=1),
        )

    assert previously_known is not None and previously_known.claim_id == original.claim_id
    assert subsequently_known == corrected


def test_typed_claim_query_routes_current_valid_and_knowledge_time(tmp_path: Path) -> None:
    with engine(tmp_path) as memory:
        original, corrected = _region_history(memory)
        known_before_correction = (
            original.transaction_from + (corrected.transaction_from - original.transaction_from) / 2
        )

        current = memory.resolve_claim(
            ClaimQuery(
                subject_id="project:atlas",
                predicate="production_region",
                mode=ClaimQueryMode.CURRENT,
            )
        )
        historical = memory.resolve_claim(
            ClaimQuery(
                subject_id="project:atlas",
                predicate="production_region",
                mode=ClaimQueryMode.AS_OF,
                valid_at=VALID_CORRECTION - timedelta(seconds=1),
            )
        )
        previously_known = memory.resolve_claim(
            ClaimQuery(
                subject_id="project:atlas",
                predicate="production_region",
                mode=ClaimQueryMode.AS_KNOWN_AT,
                valid_at=VALID_CORRECTION + timedelta(days=1),
                known_at=known_before_correction,
            )
        )
        with pytest.raises(TypeError, match="ClaimQuery"):
            memory.resolve_claim("current")  # type: ignore[arg-type]

    assert current == corrected
    assert historical is not None and historical.claim_id == original.claim_id
    assert previously_known is not None and previously_known.claim_id == original.claim_id


def test_explicit_valid_to_and_retraction_produce_correct_abstention(tmp_path: Path) -> None:
    with engine(tmp_path) as memory:
        bounded = memory.remember_claim(
            subject_id="contract:borealis",
            predicate="support_tier",
            value="Enterprise",
            claim_id="borealis-tier",
            operation_id="borealis-tier-original",
            valid_from=datetime(2000, 1, 1, tzinfo=UTC),
            valid_to=datetime(2001, 1, 1, tzinfo=UTC),
            event_time=EVENT_TIME,
        )
        assert (
            memory.get_as_of(
                "contract:borealis",
                "support_tier",
                datetime(2000, 12, 31, tzinfo=UTC),
            )
            == bounded
        )
        assert (
            memory.get_as_of(
                "contract:borealis",
                "support_tier",
                datetime(2001, 1, 1, tzinfo=UTC),
            )
            is None
        )

        active = memory.remember_claim(
            subject_id="account:cedar",
            predicate="urgent_channel",
            value="Signal",
            claim_id="cedar-channel",
            operation_id="cedar-channel-original",
            valid_from=datetime(2000, 1, 1, tzinfo=UTC),
            event_time=EVENT_TIME,
        )
        retracted = memory.retract_claim(
            active.claim_id,
            claim_id="cedar-channel-retracted",
            operation_id="cedar-channel-retraction",
            valid_from=datetime(2001, 1, 1, tzinfo=UTC),
            event_time=EVENT_TIME + timedelta(hours=1),
        )

        assert retracted.status is ClaimStatus.RETRACTED
        assert memory.get_current("account:cedar", "urgent_channel") is None
        prior = memory.get_as_of(
            "account:cedar",
            "urgent_channel",
            datetime(2000, 12, 31, tzinfo=UTC),
        )
        assert prior is not None and prior.claim_id == active.claim_id


def test_claim_queries_are_namespace_scoped_before_lookup(tmp_path: Path) -> None:
    with engine(tmp_path, "org:acme/user:ada") as ada:
        ada.remember_claim(
            subject_id="account:shared",
            predicate="recovery_phrase",
            value="ada-visible",
            claim_id="ada-claim",
            operation_id="ada-claim-write",
            valid_from=datetime(2000, 1, 1, tzinfo=UTC),
            event_time=EVENT_TIME,
        )
    with engine(tmp_path, "org:acme/user:grace") as grace:
        grace.remember_claim(
            subject_id="account:shared",
            predicate="recovery_phrase",
            value="grace-secret",
            claim_id="grace-claim",
            operation_id="grace-claim-write",
            valid_from=datetime(2000, 1, 1, tzinfo=UTC),
            event_time=EVENT_TIME,
        )
    with engine(tmp_path, "org:acme/user:ada") as ada:
        result = ada.get_current("account:shared", "recovery_phrase")
        with pytest.raises(MemoryNotFoundError):
            ada.explain_claim("grace-claim")

    assert result is not None and result.value == "ada-visible"


def test_claim_projection_rebuild_is_deterministic(tmp_path: Path) -> None:
    with engine(tmp_path) as memory:
        _region_history(memory)
        before = memory.get_as_of(
            "project:atlas", "production_region", VALID_CORRECTION - timedelta(seconds=1)
        )
        current_before = memory.get_current("project:atlas", "production_region")

        memory.rebuild()

        assert (
            memory.get_as_of(
                "project:atlas", "production_region", VALID_CORRECTION - timedelta(seconds=1)
            )
            == before
        )
        assert memory.get_current("project:atlas", "production_region") == current_before


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("subject_id", " "),
        ("predicate", " "),
        ("authority", " "),
        ("claim_id", " "),
    ],
)
def test_claim_writes_reject_invalid_identifiers(tmp_path: Path, field: str, value: str) -> None:
    kwargs = {
        "subject_id": "project:atlas",
        "predicate": "owner",
        "value": "Ada",
        "authority": "owner",
        "claim_id": "atlas-owner",
    }
    kwargs[field] = value

    with engine(tmp_path) as memory, pytest.raises((TypeError, ValueError), match=field):
        memory.remember_claim(
            **kwargs,
            operation_id="invalid-claim",
            valid_from=VALID_ORIGINAL,
            event_time=EVENT_TIME,
        )


def test_claim_writes_reject_naive_or_reversed_validity_intervals(tmp_path: Path) -> None:
    with engine(tmp_path) as memory:
        with pytest.raises(ValueError, match="timezone-aware"):
            memory.remember_claim(
                subject_id="project:atlas",
                predicate="owner",
                value="Ada",
                operation_id="naive-validity",
                valid_from=datetime(2026, 8, 1),
                event_time=EVENT_TIME,
            )
        with pytest.raises(ValueError, match="after valid_from"):
            memory.remember_claim(
                subject_id="project:atlas",
                predicate="owner",
                value="Ada",
                operation_id="reversed-validity",
                valid_from=VALID_CORRECTION,
                valid_to=VALID_ORIGINAL,
                event_time=EVENT_TIME,
            )


def test_claim_validity_normalizes_offsets_before_temporal_comparison(tmp_path: Path) -> None:
    india = timezone(timedelta(hours=5, minutes=30))
    equivalent_utc = datetime(2026, 8, 1, tzinfo=UTC)
    with engine(tmp_path) as memory:
        stored = memory.remember_claim(
            subject_id="project:atlas",
            predicate="owner",
            value="Ada",
            operation_id="offset-validity",
            valid_from=datetime(2026, 8, 1, 5, 30, tzinfo=india),
            event_time=EVENT_TIME,
        )
        selected = memory.get_as_of("project:atlas", "owner", equivalent_utc)

    assert stored.valid_from == equivalent_utc
    assert stored.valid_from.tzinfo is UTC
    assert selected == stored


def test_unknown_claim_cannot_be_corrected_retracted_or_explained(tmp_path: Path) -> None:
    with engine(tmp_path) as memory:
        with pytest.raises(MemoryNotFoundError):
            memory.correct_claim("missing", "new", operation_id="missing-correction")
        with pytest.raises(MemoryNotFoundError):
            memory.retract_claim("missing", operation_id="missing-retraction")
        with pytest.raises(MemoryNotFoundError):
            memory.explain_claim("missing")


def test_claim_correction_retry_is_idempotent_and_rejects_changed_semantics(
    tmp_path: Path,
) -> None:
    with engine(tmp_path) as memory:
        original = memory.remember_claim(
            subject_id="project:atlas",
            predicate="owner",
            value="Ada",
            claim_id="atlas-owner-ada",
            operation_id="atlas-owner-original",
            valid_from=VALID_ORIGINAL,
            event_time=EVENT_TIME,
        )
        first = memory.correct_claim(
            original.claim_id,
            "Grace",
            claim_id="atlas-owner-grace",
            operation_id="atlas-owner-correction",
            valid_from=VALID_CORRECTION,
            event_time=EVENT_TIME + timedelta(hours=1),
        )
        retry = memory.correct_claim(
            original.claim_id,
            "Grace",
            claim_id="atlas-owner-grace",
            operation_id="atlas-owner-correction",
            valid_from=VALID_CORRECTION,
            event_time=EVENT_TIME + timedelta(hours=1),
        )

        with pytest.raises(IdempotencyConflictError):
            memory.correct_claim(
                original.claim_id,
                "Mallory",
                claim_id="atlas-owner-grace",
                operation_id="atlas-owner-correction",
                valid_from=VALID_CORRECTION,
                event_time=EVENT_TIME + timedelta(hours=1),
            )

        assert retry == first
        assert len(memory.verified_events()) == 2


def test_orphan_claim_correction_is_quarantined_without_wedging_namespace(
    tmp_path: Path,
) -> None:
    ledger_path = tmp_path / "claims-ledger.sqlite3"
    namespace = "org:acme/user:ada"
    with SQLiteEventLedger(ledger_path) as ledger:
        ledger.append(
            EventEnvelope(
                schema_version="1",
                id="orphan-claim-event",
                namespace=namespace,
                event_type="claim.corrected",
                actor_id="trusted-claim-adapter",
                content={
                    "authority": "owner",
                    "claim_id": "orphan-new",
                    "predicate": "owner",
                    "status": "active",
                    "subject_id": "project:atlas",
                    "supersedes": "missing-claim",
                    "valid_from": VALID_ORIGINAL.isoformat(timespec="microseconds"),
                    "valid_to": None,
                    "value": "Grace",
                    "value_type": "string",
                },
                source_type=SourceType.USER,
                event_time=EVENT_TIME,
                transaction_time=EVENT_TIME,
                metadata={"operation_id": "orphan-claim", "trust": "trusted"},
            ),
            idempotency_key="orphan-claim",
        )

    with engine(tmp_path) as memory:
        quarantined = memory.quarantined_events()
        valid = memory.remember_claim(
            subject_id="project:atlas",
            predicate="owner",
            value="Ada",
            claim_id="valid-claim",
            operation_id="valid-after-orphan",
            valid_from=VALID_ORIGINAL,
            event_time=EVENT_TIME + timedelta(hours=1),
        )

        assert [(item.ledger_position, item.reason) for item in quarantined] == [
            (1, "MEMORY_NOT_FOUND")
        ]
        assert memory.get_current("project:atlas", "owner") == valid
