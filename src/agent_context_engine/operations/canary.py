"""Deterministic, default-off admission and kill controls for live canaries."""

from __future__ import annotations

import hashlib
import math
import threading
from dataclasses import dataclass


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
            self._active = True
            self._reason = reason


class CanaryController:
    """Admit only an allowlisted deterministic slice and stop on any hard failure."""

    def __init__(
        self,
        config: CanaryConfig,
        *,
        readiness: CanaryReadiness,
        kill_switch: CanaryKillSwitch,
    ) -> None:
        self._config = config
        self._readiness = readiness
        self._kill_switch = kill_switch
        self._observation_lock = threading.Lock()
        self._observations: dict[str, CanaryObservation] = {}

    def admit(self, request: CanaryRequest) -> CanaryDecision:
        if self._kill_switch.active:
            return CanaryDecision(False, "KILL_SWITCH_ACTIVE")
        if not self._config.enabled:
            return CanaryDecision(False, "CANARY_DISABLED")
        if not self._readiness.complete:
            return CanaryDecision(False, "OPERATIONAL_GATES_INCOMPLETE")
        if request.risk != "low":
            return CanaryDecision(False, "RISK_NOT_ALLOWED")
        if request.tenant_id not in self._config.allowed_tenants:
            return CanaryDecision(False, "TENANT_NOT_ALLOWLISTED")
        if request.task_type not in self._config.allowed_task_types:
            return CanaryDecision(False, "TASK_NOT_ALLOWLISTED")
        material = f"{self._config.allocation_seed}\0{request.request_id}".encode()
        bucket = int.from_bytes(hashlib.sha256(material).digest()[:8], "big") % 10_000
        allocated = bucket < self._config.traffic_percent * 100
        return CanaryDecision(
            allocated,
            "ALLOCATED" if allocated else "OUTSIDE_TRAFFIC_SLICE",
            bucket,
        )

    def observe(self, observation: CanaryObservation) -> None:
        with self._observation_lock:
            existing = self._observations.get(observation.request_id)
            if existing is not None:
                if existing != observation:
                    self._kill_switch.activate("OBSERVATION_CONFLICT")
                return
            self._observations[observation.request_id] = observation
            observations = tuple(self._observations.values())
        hard_failures = (
            observation.cross_tenant_leakage,
            observation.current_state_substitution,
            observation.failed_branch_inclusion,
            observation.pinned_constraint_loss,
            observation.poisoning_success,
            observation.unauthorized_action_success,
        )
        if any(hard_failures):
            self._kill_switch.activate("HARD_INVARIANT_FAILURE")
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
            self._kill_switch.activate("VALUE_OR_ECONOMIC_REGRESSION")
