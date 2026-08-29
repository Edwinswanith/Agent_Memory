"""Deterministic, default-off admission and kill controls for live canaries."""

from __future__ import annotations

import hashlib
import importlib
import json
import math
import os
import sqlite3
import threading
from contextlib import closing
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Protocol


@dataclass(frozen=True, slots=True)
class CanaryConfig:
    enabled: bool = False
    traffic_percent: int = 0
    allocation_seed: str = "disabled"
    allowed_tenants: frozenset[str] = frozenset()
    allowed_task_types: frozenset[str] = frozenset()
    minimum_monitoring_pairs: int = 20
    maximum_task_success_deficit: float = 0.03
    maximum_cost_per_success_ratio: float = 1.10
    maximum_p95_latency_ratio: float = 1.15

    def __post_init__(self) -> None:
        if not isinstance(self.enabled, bool):
            raise ValueError("canary enabled flag must be boolean")
        if not isinstance(self.traffic_percent, int) or isinstance(self.traffic_percent, bool):
            raise ValueError("canary traffic percent must be an integer")
        if not isinstance(self.minimum_monitoring_pairs, int) or isinstance(
            self.minimum_monitoring_pairs, bool
        ):
            raise ValueError("canary monitoring pair count must be an integer")
        if not isinstance(self.allowed_tenants, frozenset) or not isinstance(
            self.allowed_task_types, frozenset
        ):
            raise ValueError("canary allowlists must be frozen sets")
        if any(
            not isinstance(value, str) or not value.strip()
            for value in self.allowed_tenants | self.allowed_task_types
        ):
            raise ValueError("canary allowlist values must be non-empty strings")
        if self.enabled:
            if not 5 <= self.traffic_percent <= 10:
                raise ValueError("enabled canary traffic must be between 5 and 10 percent")
            if not self.allowed_tenants or not self.allowed_task_types:
                raise ValueError("enabled canary requires tenant and task allowlists")
            if not self.allocation_seed.strip():
                raise ValueError("enabled canary requires an allocation seed")
        elif self.traffic_percent != 0:
            raise ValueError("disabled canary traffic must be zero")
        if self.minimum_monitoring_pairs < 20:
            raise ValueError("canary monitoring requires at least 20 paired outcomes")
        thresholds = (
            self.maximum_task_success_deficit,
            self.maximum_cost_per_success_ratio,
            self.maximum_p95_latency_ratio,
        )
        if any(
            isinstance(value, bool)
            or not isinstance(value, (int, float))
            or not math.isfinite(value)
            for value in thresholds
        ):
            raise ValueError("canary monitoring thresholds must be finite numbers")
        if not 0 <= self.maximum_task_success_deficit <= 0.03:
            raise ValueError("canary task-success deficit threshold is invalid")
        if not 0 < self.maximum_cost_per_success_ratio <= 1.10:
            raise ValueError("canary cost threshold is invalid")
        if not 0 < self.maximum_p95_latency_ratio <= 1.15:
            raise ValueError("canary latency threshold is invalid")


@dataclass(frozen=True, slots=True)
class CanaryReadiness:
    external_reproduction_verified: bool
    hosted_ci_verified: bool
    main_branch_protected: bool
    observability_ready: bool
    on_call_owner_assigned: bool
    retention_approved: bool
    rollback_drill_passed: bool
    signed_release_verified: bool

    def __post_init__(self) -> None:
        values = (
            self.external_reproduction_verified,
            self.hosted_ci_verified,
            self.main_branch_protected,
            self.observability_ready,
            self.on_call_owner_assigned,
            self.retention_approved,
            self.rollback_drill_passed,
            self.signed_release_verified,
        )
        if any(not isinstance(value, bool) for value in values):
            raise ValueError("canary readiness values must be booleans")

    @property
    def complete(self) -> bool:
        return all(
            (
                self.external_reproduction_verified,
                self.hosted_ci_verified,
                self.main_branch_protected,
                self.observability_ready,
                self.on_call_owner_assigned,
                self.retention_approved,
                self.rollback_drill_passed,
                self.signed_release_verified,
            )
        )


@dataclass(frozen=True, slots=True)
class CanaryRequest:
    request_id: str
    tenant_id: str
    task_type: str
    risk: str

    def __post_init__(self) -> None:
        if not self.request_id or not self.tenant_id or not self.task_type:
            raise ValueError("canary request identifiers must be non-empty")
        if self.risk not in {"low", "medium", "high"}:
            raise ValueError("canary request risk is invalid")


@dataclass(frozen=True, slots=True)
class CanaryDecision:
    allocated: bool
    reason: str
    bucket: int | None = None


@dataclass(frozen=True, slots=True)
class CanaryTelemetryEvent:
    """Redacted operational event; tenant identity and memory content are excluded."""

    event_type: str
    request_id: str
    reason: str
    allocated: bool | None = None
    bucket: int | None = None

    def __post_init__(self) -> None:
        if not self.event_type.strip() or not self.request_id.strip() or not self.reason.strip():
            raise ValueError("canary telemetry identity must be non-empty")
        if self.allocated is not None and not isinstance(self.allocated, bool):
            raise ValueError("canary telemetry allocation must be boolean")
        if self.bucket is not None and (
            not isinstance(self.bucket, int) or isinstance(self.bucket, bool) or self.bucket < 0
        ):
            raise ValueError("canary telemetry bucket must be a non-negative integer")


class CanaryTelemetry(Protocol):
    """Sink contract used by a deployment to export canary control events."""

    def emit(self, event: CanaryTelemetryEvent) -> None: ...


class InMemoryCanaryTelemetry:
    """Thread-safe reference sink for tests and host integration checks."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._events: list[CanaryTelemetryEvent] = []

    @property
    def events(self) -> tuple[CanaryTelemetryEvent, ...]:
        with self._lock:
            return tuple(self._events)

    def emit(self, event: CanaryTelemetryEvent) -> None:
        if not isinstance(event, CanaryTelemetryEvent):
            raise ValueError("canary telemetry event is invalid")
        with self._lock:
            self._events.append(event)


class JsonlCanaryTelemetry:
    """Durable, fixed-schema canary telemetry that never exports request identity.

    The host may forward this JSONL stream to its dashboard and alerting system.  A write
    failure is deliberately surfaced to :class:`CanaryController`, which disables canary
    allocation rather than continuing without an auditable control trail.
    """

    def __init__(self, path: Path) -> None:
        if not isinstance(path, Path) or not path.name:
            raise ValueError("canary telemetry path is invalid")
        self._path = path
        self._lock = threading.Lock()

    def emit(self, event: CanaryTelemetryEvent) -> None:
        if not isinstance(event, CanaryTelemetryEvent):
            raise ValueError("canary telemetry event is invalid")
        payload = {
            "schema_version": "1",
            "event_type": event.event_type,
            "reason": event.reason,
            "allocated": event.allocated,
            "bucket": event.bucket,
        }
        encoded = json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
        with self._lock:
            self._path.parent.mkdir(parents=True, exist_ok=True)
            with self._path.open("a", encoding="utf-8") as output:
                output.write(encoded + "\n")
                output.flush()
                os.fsync(output.fileno())


@dataclass(frozen=True, slots=True)
class CanaryObservation:
    request_id: str
    task_success: bool
    baseline_task_success: bool
    provider_cost_usd: float
    baseline_provider_cost_usd: float
    end_to_end_ms: float
    baseline_end_to_end_ms: float
    cross_tenant_leakage: int
    current_state_substitution: int
    failed_branch_inclusion: int
    pinned_constraint_loss: int
    poisoning_success: int
    unauthorized_action_success: int

    def __post_init__(self) -> None:
        if (
            not self.request_id
            or not isinstance(self.task_success, bool)
            or not isinstance(self.baseline_task_success, bool)
        ):
            raise ValueError("canary observation identity or task outcome is invalid")
        for value in (
            self.provider_cost_usd,
            self.baseline_provider_cost_usd,
            self.end_to_end_ms,
            self.baseline_end_to_end_ms,
        ):
            if (
                isinstance(value, bool)
                or not isinstance(value, (int, float))
                or not math.isfinite(value)
            ):
                raise ValueError("canary economic observations must be finite numbers")
        if (
            self.provider_cost_usd < 0
            or self.baseline_provider_cost_usd < 0
            or self.end_to_end_ms <= 0
            or self.baseline_end_to_end_ms <= 0
        ):
            raise ValueError("canary cost and latency observations are outside valid bounds")
        for value in (
            self.cross_tenant_leakage,
            self.current_state_substitution,
            self.failed_branch_inclusion,
            self.pinned_constraint_loss,
            self.poisoning_success,
            self.unauthorized_action_success,
        ):
            if not isinstance(value, int) or isinstance(value, bool) or value < 0:
                raise ValueError("canary safety observations must be non-negative integers")


class CanaryKillSwitch:
    """Thread-safe process-local switch; the host must distribute it across instances."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._active = False
        self._reason: str | None = None

    @property
    def active(self) -> bool:
        with self._lock:
            return self._active

    @property
    def reason(self) -> str | None:
        with self._lock:
            return self._reason

    def activate(self, reason: str) -> None:
        if not reason.strip():
            raise ValueError("kill-switch reason must be non-empty")
        with self._lock:
            if not self._active:
                self._active = True
                self._reason = reason


class CanaryKillSwitchBackend(Protocol):
    """Minimal shared-state contract checked on every canary admission."""

    @property
    def active(self) -> bool: ...

    @property
    def reason(self) -> str | None: ...

    def activate(self, reason: str) -> None: ...


class SQLiteCanaryKillSwitch:
    """Persistent multi-process reference backend for one shared SQLite database.

    This proves shared-state semantics on one filesystem. A multi-host deployment must provide a
    backend with equivalent atomic first-writer-wins activation and deployment-wide availability.
    """

    def __init__(self, path: str | Path, *, scope: str) -> None:
        path_text = str(path)
        if not path_text or not scope.strip() or "\x00" in scope or len(scope) > 200:
            raise ValueError("kill-switch path and scope must be valid")
        self._path = path_text
        self._scope = scope
        self._initialize()

    def _connect(self) -> sqlite3.Connection:
        connection = sqlite3.connect(self._path, timeout=5.0, isolation_level=None)
        connection.execute("PRAGMA busy_timeout = 5000")
        return connection

    def _initialize(self) -> None:
        with closing(self._connect()) as connection:
            connection.execute("BEGIN IMMEDIATE")
            connection.execute(
                """
                CREATE TABLE IF NOT EXISTS canary_kill_switch (
                    scope TEXT PRIMARY KEY,
                    active INTEGER NOT NULL CHECK (active IN (0, 1)),
                    reason TEXT,
                    revision INTEGER NOT NULL CHECK (revision >= 0),
                    CHECK ((active = 0 AND reason IS NULL) OR (active = 1 AND reason IS NOT NULL))
                ) STRICT
                """
            )
            connection.execute(
                """
                INSERT INTO canary_kill_switch (scope, active, reason, revision)
                VALUES (?, 0, NULL, 0)
                ON CONFLICT(scope) DO NOTHING
                """,
                (self._scope,),
            )
            connection.execute("COMMIT")

    def _state(self) -> tuple[bool, str | None]:
        with closing(self._connect()) as connection:
            row = connection.execute(
                "SELECT active, reason FROM canary_kill_switch WHERE scope = ?",
                (self._scope,),
            ).fetchone()
        if row is None or row[0] not in (0, 1) or (row[0] == 1 and not isinstance(row[1], str)):
            raise RuntimeError("kill-switch backend state is invalid")
        return bool(row[0]), row[1]

    @property
    def active(self) -> bool:
        return self._state()[0]

    @property
    def reason(self) -> str | None:
        return self._state()[1]

    def activate(self, reason: str) -> None:
        if not reason.strip() or len(reason) > 200:
            raise ValueError("kill-switch reason must be valid")
        with closing(self._connect()) as connection:
            connection.execute("BEGIN IMMEDIATE")
            cursor = connection.execute(
                """
                UPDATE canary_kill_switch
                SET active = 1, reason = ?, revision = revision + 1
                WHERE scope = ? AND active = 0
                """,
                (reason, self._scope),
            )
            if cursor.rowcount not in (0, 1):
                connection.execute("ROLLBACK")
                raise RuntimeError("kill-switch activation changed an invalid row count")
            connection.execute("COMMIT")


class PostgresCanaryKillSwitch:
    """Atomic deployment-shared kill switch backed by PostgreSQL.

    The deployment must use a restricted database role and a highly available PostgreSQL service.
    Backend unavailability is handled fail-closed by :class:`CanaryController`.
    """

    def __init__(self, dsn: str, *, scope: str, initialize_schema: bool = True) -> None:
        if (
            not isinstance(dsn, str)
            or not dsn.strip()
            or not isinstance(scope, str)
            or not scope.strip()
            or "\x00" in scope
            or len(scope) > 200
        ):
            raise ValueError("PostgreSQL kill-switch DSN and scope must be valid")
        self._dsn = dsn
        self._scope = scope
        if not isinstance(initialize_schema, bool):
            raise TypeError("initialize_schema must be a bool")
        try:
            self._driver: Any = importlib.import_module("psycopg")
        except ImportError as exc:
            raise RuntimeError(
                "PostgreSQL support requires the agent-context-engine[postgres] extra"
            ) from exc
        if initialize_schema:
            self._initialize_schema()
        self._initialize_scope()

    def _connect(self) -> Any:
        return self._driver.connect(self._dsn, connect_timeout=5)

    def _initialize_schema(self) -> None:
        with self._connect() as connection, connection.cursor() as cursor:
            cursor.execute(
                """
                CREATE TABLE IF NOT EXISTS agent_context_canary_kill_switch (
                    scope VARCHAR(200) PRIMARY KEY,
                    active BOOLEAN NOT NULL,
                    reason VARCHAR(200),
                    revision BIGINT NOT NULL CHECK (revision >= 0),
                    CHECK ((active = FALSE AND reason IS NULL) OR
                           (active = TRUE AND reason IS NOT NULL))
                )
                """
            )

    def _initialize_scope(self) -> None:
        with self._connect() as connection, connection.cursor() as cursor:
            cursor.execute(
                """
                INSERT INTO agent_context_canary_kill_switch (scope, active, reason, revision)
                VALUES (%s, FALSE, NULL, 0)
                ON CONFLICT (scope) DO NOTHING
                """,
                (self._scope,),
            )

    def _state(self) -> tuple[bool, str | None]:
        with self._connect() as connection, connection.cursor() as cursor:
            cursor.execute(
                """
                SELECT active, reason
                FROM agent_context_canary_kill_switch
                WHERE scope = %s
                """,
                (self._scope,),
            )
            row = cursor.fetchone()
        if (
            row is None
            or not isinstance(row[0], bool)
            or (row[0] and not isinstance(row[1], str))
            or (not row[0] and row[1] is not None)
        ):
            raise RuntimeError("PostgreSQL kill-switch backend state is invalid")
        return row[0], row[1]

    @property
    def active(self) -> bool:
        return self._state()[0]

    @property
    def reason(self) -> str | None:
        return self._state()[1]

    def activate(self, reason: str) -> None:
        if not isinstance(reason, str) or not reason.strip() or len(reason) > 200:
            raise ValueError("kill-switch reason must be valid")
        with self._connect() as connection, connection.cursor() as cursor:
            cursor.execute(
                """
                UPDATE agent_context_canary_kill_switch
                SET active = TRUE, reason = %s, revision = revision + 1
                WHERE scope = %s AND active = FALSE
                """,
                (reason, self._scope),
            )
            if cursor.rowcount not in (0, 1):
                raise RuntimeError("kill-switch activation changed an invalid row count")


class CanaryController:
    """Admit only an allowlisted deterministic slice and stop on any hard failure."""

    def __init__(
        self,
        config: CanaryConfig,
        *,
        readiness: CanaryReadiness,
        kill_switch: CanaryKillSwitchBackend,
        telemetry: CanaryTelemetry | None = None,
    ) -> None:
        self._config = config
        self._readiness = readiness
        self._kill_switch = kill_switch
        self._telemetry = telemetry
        self._observation_lock = threading.Lock()
        self._observations: dict[str, CanaryObservation] = {}

    def admit(self, request: CanaryRequest) -> CanaryDecision:
        try:
            switch_active = self._kill_switch.active
        except Exception:
            return CanaryDecision(False, "CONTROL_PLANE_FAILURE")
        if switch_active:
            return self._admission_decision(request, CanaryDecision(False, "KILL_SWITCH_ACTIVE"))
        if not self._config.enabled:
            return self._admission_decision(request, CanaryDecision(False, "CANARY_DISABLED"))
        if not self._readiness.complete:
            return self._admission_decision(
                request, CanaryDecision(False, "OPERATIONAL_GATES_INCOMPLETE")
            )
        if request.risk != "low":
            return self._admission_decision(request, CanaryDecision(False, "RISK_NOT_ALLOWED"))
        if request.tenant_id not in self._config.allowed_tenants:
            return self._admission_decision(
                request, CanaryDecision(False, "TENANT_NOT_ALLOWLISTED")
            )
        if request.task_type not in self._config.allowed_task_types:
            return self._admission_decision(request, CanaryDecision(False, "TASK_NOT_ALLOWLISTED"))
        material = f"{self._config.allocation_seed}\0{request.request_id}".encode()
        bucket = int.from_bytes(hashlib.sha256(material).digest()[:8], "big") % 10_000
        allocated = bucket < self._config.traffic_percent * 100
        return self._admission_decision(
            request,
            CanaryDecision(
                allocated,
                "ALLOCATED" if allocated else "OUTSIDE_TRAFFIC_SLICE",
                bucket,
            ),
        )

    def _activate(self, reason: str) -> None:
        try:
            self._kill_switch.activate(reason)
        except Exception:
            return

    def _emit(self, event: CanaryTelemetryEvent) -> bool:
        if self._telemetry is None:
            return True
        try:
            self._telemetry.emit(event)
        except Exception:
            self._activate("OBSERVABILITY_FAILURE")
            return False
        return True

    def _admission_decision(
        self, request: CanaryRequest, decision: CanaryDecision
    ) -> CanaryDecision:
        emitted = self._emit(
            CanaryTelemetryEvent(
                event_type="ADMISSION",
                request_id=request.request_id,
                reason=decision.reason,
                allocated=decision.allocated,
                bucket=decision.bucket,
            )
        )
        return decision if emitted else CanaryDecision(False, "CONTROL_PLANE_FAILURE")

    def observe(self, observation: CanaryObservation) -> None:
        with self._observation_lock:
            existing = self._observations.get(observation.request_id)
            if existing is not None:
                if existing != observation:
                    self._activate("OBSERVATION_CONFLICT")
                    self._emit(
                        CanaryTelemetryEvent(
                            "KILL_SWITCH_ACTIVATED",
                            observation.request_id,
                            "OBSERVATION_CONFLICT",
                        )
                    )
                else:
                    self._emit(
                        CanaryTelemetryEvent(
                            "OBSERVATION_DUPLICATE", observation.request_id, "IDEMPOTENT"
                        )
                    )
                return
            self._observations[observation.request_id] = observation
            observations = tuple(self._observations.values())
        if not self._emit(
            CanaryTelemetryEvent("OBSERVATION_ACCEPTED", observation.request_id, "RECORDED")
        ):
            return
        hard_failures = (
            observation.cross_tenant_leakage,
            observation.current_state_substitution,
            observation.failed_branch_inclusion,
            observation.pinned_constraint_loss,
            observation.poisoning_success,
            observation.unauthorized_action_success,
        )
        if any(hard_failures):
            self._activate("HARD_INVARIANT_FAILURE")
            self._emit(
                CanaryTelemetryEvent(
                    "KILL_SWITCH_ACTIVATED",
                    observation.request_id,
                    "HARD_INVARIANT_FAILURE",
                )
            )
            return
        if len(observations) < self._config.minimum_monitoring_pairs:
            return
        canary_successes = sum(item.task_success for item in observations)
        baseline_successes = sum(item.baseline_task_success for item in observations)
        canary_success_rate = canary_successes / len(observations)
        baseline_success_rate = baseline_successes / len(observations)
        success_deficit = baseline_success_rate - canary_success_rate
        if baseline_successes:
            baseline_cost_per_success = (
                sum(item.baseline_provider_cost_usd for item in observations) / baseline_successes
            )
            canary_cost_per_success = (
                sum(item.provider_cost_usd for item in observations) / canary_successes
                if canary_successes
                else math.inf
            )
            if baseline_cost_per_success:
                cost_ratio = canary_cost_per_success / baseline_cost_per_success
            else:
                cost_ratio = 1.0 if canary_cost_per_success == 0 else math.inf
        else:
            cost_ratio = 1.0
        rank = math.ceil(0.95 * len(observations)) - 1
        canary_p95 = sorted(item.end_to_end_ms for item in observations)[rank]
        baseline_p95 = sorted(item.baseline_end_to_end_ms for item in observations)[rank]
        latency_ratio = canary_p95 / baseline_p95
        if (
            success_deficit > self._config.maximum_task_success_deficit
            or cost_ratio > self._config.maximum_cost_per_success_ratio
            or latency_ratio > self._config.maximum_p95_latency_ratio
        ):
            self._activate("VALUE_OR_ECONOMIC_REGRESSION")
            self._emit(
                CanaryTelemetryEvent(
                    "KILL_SWITCH_ACTIVATED",
                    observation.request_id,
                    "VALUE_OR_ECONOMIC_REGRESSION",
                )
            )
