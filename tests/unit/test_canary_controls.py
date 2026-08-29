from __future__ import annotations

import json
import sqlite3
from dataclasses import replace

import pytest

from agent_context_engine.operations import (
    CanaryConfig,
    CanaryController,
    CanaryKillSwitch,
    CanaryObservation,
    CanaryReadiness,
    CanaryRequest,
    CanaryTelemetryEvent,
    InMemoryCanaryTelemetry,
    JsonlCanaryTelemetry,
    PostgresCanaryKillSwitch,
    SQLiteCanaryKillSwitch,
)
from agent_context_engine.operations import canary as canary_module


def _ready() -> CanaryReadiness:
    return CanaryReadiness(
        external_reproduction_verified=True,
        hosted_ci_verified=True,
        main_branch_protected=True,
        observability_ready=True,
        on_call_owner_assigned=True,
        retention_approved=True,
        rollback_drill_passed=True,
        signed_release_verified=True,
    )


def _request(request_id: str = "request-001") -> CanaryRequest:
    return CanaryRequest(
        request_id=request_id,
        tenant_id="tenant-alpha",
        task_type="support_lookup",
        risk="low",
    )


def test_canary_is_default_off_and_requires_every_operational_gate() -> None:
    with pytest.raises(ValueError, match="enabled flag"):
        CanaryConfig(enabled=1)  # type: ignore[arg-type]
    with pytest.raises(ValueError, match="between 5 and 10"):
        CanaryConfig(enabled=True, traffic_percent=11)
    with pytest.raises(ValueError, match="readiness values"):
        CanaryReadiness(
            external_reproduction_verified=True,
            hosted_ci_verified=True,
            main_branch_protected=True,
            observability_ready=True,
            on_call_owner_assigned=True,
            retention_approved=True,
            rollback_drill_passed=1,  # type: ignore[arg-type]
            signed_release_verified=True,
        )
    switch = CanaryKillSwitch()
    disabled = CanaryController(CanaryConfig(), readiness=_ready(), kill_switch=switch)

    assert disabled.admit(_request()).reason == "CANARY_DISABLED"

    not_ready = CanaryReadiness(
        external_reproduction_verified=True,
        hosted_ci_verified=True,
        main_branch_protected=True,
        observability_ready=True,
        on_call_owner_assigned=True,
        retention_approved=True,
        rollback_drill_passed=False,
        signed_release_verified=True,
    )
    controller = CanaryController(
        CanaryConfig(
            enabled=True,
            traffic_percent=5,
            allowed_tenants=frozenset({"tenant-alpha"}),
            allowed_task_types=frozenset({"support_lookup"}),
        ),
        readiness=not_ready,
        kill_switch=switch,
    )

    assert controller.admit(_request()).reason == "OPERATIONAL_GATES_INCOMPLETE"


def test_canary_admission_is_low_risk_allowlisted_and_deterministic() -> None:
    controller = CanaryController(
        CanaryConfig(
            enabled=True,
            traffic_percent=10,
            allocation_seed="candidate-v1",
            allowed_tenants=frozenset({"tenant-alpha"}),
            allowed_task_types=frozenset({"support_lookup"}),
        ),
        readiness=_ready(),
        kill_switch=CanaryKillSwitch(),
    )

    first = controller.admit(_request("stable-request"))
    second = controller.admit(_request("stable-request"))

    assert first == second
    assert first.reason in {"ALLOCATED", "OUTSIDE_TRAFFIC_SLICE"}
    assert (
        controller.admit(
            CanaryRequest("high-risk", "tenant-alpha", "support_lookup", "high")
        ).reason
        == "RISK_NOT_ALLOWED"
    )
    assert (
        controller.admit(
            CanaryRequest("wrong-tenant", "tenant-beta", "support_lookup", "low")
        ).reason
        == "TENANT_NOT_ALLOWLISTED"
    )
    assert (
        controller.admit(
            CanaryRequest("wrong-task", "tenant-alpha", "money_transfer", "low")
        ).reason
        == "TASK_NOT_ALLOWLISTED"
    )


def test_jsonl_telemetry_exports_only_redacted_fixed_schema(tmp_path) -> None:
    output = tmp_path / "canary-events.jsonl"
    telemetry = JsonlCanaryTelemetry(output)
    telemetry.emit(
        CanaryTelemetryEvent(
            event_type="ADMISSION",
            request_id="customer@example.com:request-001",
            reason="ALLOCATED",
            allocated=True,
            bucket=42,
        )
    )

    payload = json.loads(output.read_text(encoding="utf-8"))

    assert payload == {
        "allocated": True,
        "bucket": 42,
        "event_type": "ADMISSION",
        "reason": "ALLOCATED",
        "schema_version": "1",
    }
    assert "customer@example.com" not in output.read_text(encoding="utf-8")


def test_hard_invariant_observation_activates_instant_kill_switch() -> None:
    switch = CanaryKillSwitch()
    controller = CanaryController(
        CanaryConfig(
            enabled=True,
            traffic_percent=5,
            allowed_tenants=frozenset({"tenant-alpha"}),
            allowed_task_types=frozenset({"support_lookup"}),
        ),
        readiness=_ready(),
        kill_switch=switch,
    )

    controller.observe(
        CanaryObservation(
            request_id="request-001",
            task_success=True,
            baseline_task_success=True,
            provider_cost_usd=0.01,
            baseline_provider_cost_usd=0.01,
            end_to_end_ms=100,
            baseline_end_to_end_ms=100,
            cross_tenant_leakage=1,
            current_state_substitution=0,
            failed_branch_inclusion=0,
            pinned_constraint_loss=0,
            poisoning_success=0,
            unauthorized_action_success=0,
        )
    )

    assert switch.active is True
    assert switch.reason == "HARD_INVARIANT_FAILURE"
    assert controller.admit(_request()).reason == "KILL_SWITCH_ACTIVE"

    regression_switch = CanaryKillSwitch()
    regression_controller = CanaryController(
        CanaryConfig(
            enabled=True,
            traffic_percent=5,
            allowed_tenants=frozenset({"tenant-alpha"}),
            allowed_task_types=frozenset({"support_lookup"}),
        ),
        readiness=_ready(),
        kill_switch=regression_switch,
    )
    for index in range(20):
        regression_controller.observe(
            CanaryObservation(
                request_id=f"regression-{index}",
                task_success=False,
                baseline_task_success=True,
                provider_cost_usd=0.02,
                baseline_provider_cost_usd=0.01,
                end_to_end_ms=130,
                baseline_end_to_end_ms=100,
                cross_tenant_leakage=0,
                current_state_substitution=0,
                failed_branch_inclusion=0,
                pinned_constraint_loss=0,
                poisoning_success=0,
                unauthorized_action_success=0,
            )
        )

    assert regression_switch.active is True
    assert regression_switch.reason == "VALUE_OR_ECONOMIC_REGRESSION"

    conflict_switch = CanaryKillSwitch()
    conflict_controller = CanaryController(
        CanaryConfig(
            enabled=True,
            traffic_percent=5,
            allowed_tenants=frozenset({"tenant-alpha"}),
            allowed_task_types=frozenset({"support_lookup"}),
        ),
        readiness=_ready(),
        kill_switch=conflict_switch,
    )
    first = CanaryObservation(
        request_id="duplicate",
        task_success=True,
        baseline_task_success=True,
        provider_cost_usd=0.01,
        baseline_provider_cost_usd=0.01,
        end_to_end_ms=100,
        baseline_end_to_end_ms=100,
        cross_tenant_leakage=0,
        current_state_substitution=0,
        failed_branch_inclusion=0,
        pinned_constraint_loss=0,
        poisoning_success=0,
        unauthorized_action_success=0,
    )
    conflict_controller.observe(first)
    conflict_controller.observe(first)
    assert conflict_switch.active is False
    conflict_controller.observe(replace(first, task_success=False))
    assert conflict_switch.reason == "OBSERVATION_CONFLICT"


def test_sqlite_kill_switch_propagates_between_controller_instances(tmp_path) -> None:
    path = tmp_path / "canary-control.sqlite3"
    first_switch = SQLiteCanaryKillSwitch(path, scope="candidate-040a1")
    second_switch = SQLiteCanaryKillSwitch(path, scope="candidate-040a1")
    first = CanaryController(
        CanaryConfig(
            enabled=True,
            traffic_percent=5,
            allowed_tenants=frozenset({"tenant-alpha"}),
            allowed_task_types=frozenset({"support_lookup"}),
        ),
        readiness=_ready(),
        kill_switch=first_switch,
    )
    second = CanaryController(
        CanaryConfig(
            enabled=True,
            traffic_percent=5,
            allowed_tenants=frozenset({"tenant-alpha"}),
            allowed_task_types=frozenset({"support_lookup"}),
        ),
        readiness=_ready(),
        kill_switch=second_switch,
    )

    first.observe(
        CanaryObservation(
            request_id="shared-hard-stop",
            task_success=True,
            baseline_task_success=True,
            provider_cost_usd=0.01,
            baseline_provider_cost_usd=0.01,
            end_to_end_ms=100,
            baseline_end_to_end_ms=100,
            cross_tenant_leakage=0,
            current_state_substitution=0,
            failed_branch_inclusion=0,
            pinned_constraint_loss=1,
            poisoning_success=0,
            unauthorized_action_success=0,
        )
    )

    assert second_switch.active is True
    assert second_switch.reason == "HARD_INVARIANT_FAILURE"
    assert second.admit(_request("after-shared-stop")).reason == "KILL_SWITCH_ACTIVE"


def test_sqlite_kill_switch_preserves_the_first_activation_reason(tmp_path) -> None:
    switch = SQLiteCanaryKillSwitch(tmp_path / "switch.sqlite3", scope="candidate")

    switch.activate("FIRST_FAILURE")
    switch.activate("LATER_FAILURE")

    assert switch.active is True
    assert switch.reason == "FIRST_FAILURE"


def test_sqlite_kill_switch_closes_each_short_lived_connection(tmp_path, monkeypatch) -> None:
    real_connect = canary_module.sqlite3.connect
    opened: list[sqlite3.Connection] = []

    def track_connection(*args, **kwargs):
        connection = real_connect(*args, **kwargs)
        opened.append(connection)
        return connection

    monkeypatch.setattr(canary_module.sqlite3, "connect", track_connection)
    switch = SQLiteCanaryKillSwitch(tmp_path / "switch.sqlite3", scope="candidate")

    assert switch.active is False
    switch.activate("FIRST_FAILURE")
    assert switch.reason == "FIRST_FAILURE"

    assert opened
    for connection in opened:
        with pytest.raises(sqlite3.ProgrammingError, match="closed"):
            connection.execute("SELECT 1")


def test_canary_emits_redacted_admission_and_observation_telemetry() -> None:
    telemetry = InMemoryCanaryTelemetry()
    controller = CanaryController(
        CanaryConfig(
            enabled=True,
            traffic_percent=5,
            allowed_tenants=frozenset({"tenant-alpha"}),
            allowed_task_types=frozenset({"support_lookup"}),
        ),
        readiness=_ready(),
        kill_switch=CanaryKillSwitch(),
        telemetry=telemetry,
    )

    decision = controller.admit(_request("telemetry-request"))
    controller.observe(
        CanaryObservation(
            request_id="telemetry-request",
            task_success=True,
            baseline_task_success=True,
            provider_cost_usd=0.01,
            baseline_provider_cost_usd=0.01,
            end_to_end_ms=100,
            baseline_end_to_end_ms=100,
            cross_tenant_leakage=0,
            current_state_substitution=0,
            failed_branch_inclusion=0,
            pinned_constraint_loss=0,
            poisoning_success=0,
            unauthorized_action_success=0,
        )
    )

    assert telemetry.events == (
        CanaryTelemetryEvent(
            event_type="ADMISSION",
            request_id="telemetry-request",
            reason=decision.reason,
            allocated=decision.allocated,
            bucket=decision.bucket,
        ),
        CanaryTelemetryEvent(
            event_type="OBSERVATION_ACCEPTED",
            request_id="telemetry-request",
            reason="RECORDED",
        ),
    )
    assert "tenant-alpha" not in repr(telemetry.events)


def test_canary_fails_closed_when_control_plane_or_telemetry_is_unavailable() -> None:
    class BrokenSwitch:
        @property
        def active(self) -> bool:
            raise RuntimeError("backend unavailable")

        @property
        def reason(self) -> str | None:
            raise RuntimeError("backend unavailable")

        def activate(self, reason: str) -> None:
            del reason

    class BrokenTelemetry:
        def emit(self, event: CanaryTelemetryEvent) -> None:
            del event
            raise RuntimeError("telemetry unavailable")

    config = CanaryConfig(
        enabled=True,
        traffic_percent=5,
        allowed_tenants=frozenset({"tenant-alpha"}),
        allowed_task_types=frozenset({"support_lookup"}),
    )
    broken_control = CanaryController(
        config,
        readiness=_ready(),
        kill_switch=BrokenSwitch(),  # type: ignore[arg-type]
    )
    telemetry_switch = CanaryKillSwitch()
    broken_telemetry = CanaryController(
        config,
        readiness=_ready(),
        kill_switch=telemetry_switch,
        telemetry=BrokenTelemetry(),
    )

    assert broken_control.admit(_request("control-failure")).reason == "CONTROL_PLANE_FAILURE"
    assert broken_telemetry.admit(_request("telemetry-failure")).reason == "CONTROL_PLANE_FAILURE"
    assert telemetry_switch.active is True
    assert telemetry_switch.reason == "OBSERVABILITY_FAILURE"


def test_postgres_backend_validates_identity_before_loading_the_driver() -> None:
    with pytest.raises(ValueError, match="DSN and scope"):
        PostgresCanaryKillSwitch("", scope="candidate")
    with pytest.raises(ValueError, match="DSN and scope"):
        PostgresCanaryKillSwitch("postgresql://unused", scope="")
