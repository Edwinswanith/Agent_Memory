"""Policy-enforced tool execution at a trusted agent-harness boundary."""

from __future__ import annotations

import json
from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass
from enum import StrEnum
from typing import TypeAlias

from agent_context_engine.adapters.tool_calling import (
    TOOL_DEFINITIONS,
    ToolCallingMemoryAdapter,
)
from agent_context_engine.memory import SQLiteMemoryEngine
from agent_context_engine.memory.policy import (
    ActionDecision,
    ActionRequest,
    AuthorizationState,
    BranchState,
    MemoryPolicy,
)

AuthorizationResolver: TypeAlias = Callable[[], AuthorizationState]
BranchStateResolver: TypeAlias = Callable[[], BranchState]

_TRUSTED_AUTHORITY_FIELDS = frozenset(
    {"actor_id", "authorization", "authorization_revision", "branch_state", "namespace"}
)
_MEMORY_TOOL_NAMES = frozenset(str(definition["name"]) for definition in TOOL_DEFINITIONS)


def _required_text(value: object, *, field: str) -> str:
    if not isinstance(value, str):
        raise TypeError(f"{field} must be a string")
    if not value.strip():
        raise ValueError(f"{field} must not be empty")
    return value


class ActionAuditPhase(StrEnum):
    """Whether an audit record precedes or follows external execution."""

    DECISION = "decision"
    RESULT = "result"


@dataclass(frozen=True, slots=True)
class ActionExecutionContext:
    """Trusted execution attributes passed to an idempotent external handler."""

    operation_id: str
    namespace: str
    actor_id: str
    action: str
    branch_state: BranchState
    authorization_revision: int

    def __post_init__(self) -> None:
        for field in ("operation_id", "namespace", "actor_id", "action"):
            object.__setattr__(
                self,
                field,
                _required_text(getattr(self, field), field=field),
            )
        if not isinstance(self.branch_state, BranchState):
            raise TypeError("branch_state must be a BranchState")
        if (
            not isinstance(self.authorization_revision, int)
            or isinstance(self.authorization_revision, bool)
            or self.authorization_revision < 0
        ):
            raise ValueError("authorization_revision must be a non-negative integer")


ActionHandler: TypeAlias = Callable[[Mapping[str, object], ActionExecutionContext], object]


@dataclass(frozen=True, slots=True)
class ActionTool:
    """A host-registered action schema and idempotency-aware handler."""

    name: str
    description: str
    parameters: Mapping[str, object]
    handler: ActionHandler

    def __post_init__(self) -> None:
        object.__setattr__(self, "name", _required_text(self.name, field="name"))
        object.__setattr__(
            self,
            "description",
            _required_text(self.description, field="description"),
        )
        if not isinstance(self.parameters, Mapping):
            raise TypeError("parameters must be a mapping")
        try:
            parameters = json.loads(json.dumps(self.parameters))
        except (TypeError, ValueError) as exc:
            raise ValueError("parameters must be JSON-compatible") from exc
        _validate_action_schema(parameters)
        object.__setattr__(self, "parameters", parameters)
        if not callable(self.handler):
            raise TypeError("handler must be callable")


@dataclass(frozen=True, slots=True)
class ActionAuditRecord:
    """One pre-execution decision or post-execution action outcome."""

    operation_id: str
    namespace: str
    actor_id: str
    action: str
    branch_state: BranchState
    authorization_revision: int
    allowed: bool
    reason: str
    phase: ActionAuditPhase
    executed: bool
    succeeded: bool | None
    error_type: str | None = None

    def __post_init__(self) -> None:
        for field in ("operation_id", "namespace", "actor_id", "action", "reason"):
            object.__setattr__(
                self,
                field,
                _required_text(getattr(self, field), field=field),
            )
        if not isinstance(self.branch_state, BranchState):
            raise TypeError("branch_state must be a BranchState")
        if (
            not isinstance(self.authorization_revision, int)
            or isinstance(self.authorization_revision, bool)
            or self.authorization_revision < 0
        ):
            raise ValueError("authorization_revision must be a non-negative integer")
        if not isinstance(self.allowed, bool) or not isinstance(self.executed, bool):
            raise TypeError("allowed and executed must be bool values")
        if not isinstance(self.phase, ActionAuditPhase):
            raise TypeError("phase must be an ActionAuditPhase")
        if self.phase is ActionAuditPhase.DECISION:
            if self.executed or self.succeeded is not None or self.error_type is not None:
                raise ValueError("decision records cannot contain an execution outcome")
        elif not self.executed or not isinstance(self.succeeded, bool):
            raise ValueError("result records require a boolean execution outcome")
        if self.error_type is not None:
            object.__setattr__(
                self,
                "error_type",
                _required_text(self.error_type, field="error_type"),
            )


ActionAuditSink: TypeAlias = Callable[[ActionAuditRecord], None]


class PolicyEnforcedToolAdapter:
    """Combine memory tools with action-time authorization and mandatory audit hooks."""

    def __init__(
        self,
        engine: SQLiteMemoryEngine,
        *,
        actor_id: str,
        actions: Iterable[ActionTool],
        authorization_resolver: AuthorizationResolver,
        branch_state_resolver: BranchStateResolver,
        audit_sink: ActionAuditSink,
        policy: MemoryPolicy | None = None,
    ) -> None:
        if not isinstance(engine, SQLiteMemoryEngine):
            raise TypeError("engine must be a SQLiteMemoryEngine")
        self._memory = ToolCallingMemoryAdapter(engine)
        self._namespace = engine.namespace
        self._actor_id = _required_text(actor_id, field="actor_id")
        if not callable(authorization_resolver):
            raise TypeError("authorization_resolver must be callable")
        if not callable(branch_state_resolver):
            raise TypeError("branch_state_resolver must be callable")
        if not callable(audit_sink):
            raise TypeError("audit_sink must be callable")
        self._authorization_resolver = authorization_resolver
        self._branch_state_resolver = branch_state_resolver
        self._audit_sink = audit_sink
        self._policy = MemoryPolicy() if policy is None else policy
        if not isinstance(self._policy, MemoryPolicy):
            raise TypeError("policy must be a MemoryPolicy")
        resolved_actions: dict[str, ActionTool] = {}
        for action in actions:
            if not isinstance(action, ActionTool):
                raise TypeError("actions must contain ActionTool values")
            if action.name in _MEMORY_TOOL_NAMES:
                raise ValueError(f"action {action.name!r} conflicts with a memory tool")
            if action.name in resolved_actions:
                raise ValueError(f"duplicate action tool: {action.name}")
            properties = action.parameters["properties"]
            if isinstance(properties, Mapping) and set(properties) & _TRUSTED_AUTHORITY_FIELDS:
                raise ValueError("action schema cannot expose trusted authority fields")
            resolved_actions[action.name] = action
        self._actions = resolved_actions

    @property
    def tool_definitions(self) -> tuple[dict[str, object], ...]:
        """Return fresh model-facing schemas for both memory and guarded actions."""

        action_definitions = tuple(
            {
                "name": action.name,
                "description": action.description,
                "parameters": json.loads(json.dumps(action.parameters)),
            }
            for action in self._actions.values()
        )
        return self._memory.tool_definitions + action_definitions

    def execute(
        self,
        tool_name: str,
        arguments: Mapping[str, object],
        *,
        operation_id: str | None = None,
    ) -> str:
        """Dispatch memory calls or authorize, audit, and run one external action."""

        if tool_name in _MEMORY_TOOL_NAMES:
            return self._memory.execute(tool_name, arguments, operation_id=operation_id)
        if not isinstance(arguments, Mapping):
            raise TypeError("arguments must be a mapping")
        action = self._actions.get(tool_name)
        if action is None:
            raise ValueError("unknown tool")
        resolved_operation = _required_text(operation_id, field="operation_id")
        if set(arguments) & _TRUSTED_AUTHORITY_FIELDS:
            raise ValueError("tool arguments cannot contain trusted authority fields")
        _validate_action_arguments(action.parameters, arguments)

        branch_state = self._branch_state_resolver()
        authorization = self._authorization_resolver()
        decision = self._policy.authorize_action(
            ActionRequest(
                namespace=self._namespace,
                actor_id=self._actor_id,
                action=action.name,
                branch_state=branch_state,
            ),
            authorization,
        )
        self._record_decision(resolved_operation, action.name, branch_state, decision)
        if not decision.allowed:
            return _action_result_json(action.name, decision, executed=False, succeeded=False)

        try:
            result = action.handler(
                dict(arguments),
                ActionExecutionContext(
                    operation_id=resolved_operation,
                    namespace=self._namespace,
                    actor_id=self._actor_id,
                    action=action.name,
                    branch_state=branch_state,
                    authorization_revision=decision.authorization_revision,
                ),
            )
            normalized_result = json.loads(json.dumps(result, ensure_ascii=False))
        except Exception as exc:
            self._record_result(
                resolved_operation,
                action.name,
                branch_state,
                decision,
                succeeded=False,
                error_type=type(exc).__name__,
            )
            raise
        self._record_result(
            resolved_operation,
            action.name,
            branch_state,
            decision,
            succeeded=True,
            error_type=None,
        )
        return _action_result_json(
            action.name,
            decision,
            executed=True,
            succeeded=True,
            result=normalized_result,
        )

    def _record_decision(
        self,
        operation_id: str,
        action: str,
        branch_state: BranchState,
        decision: ActionDecision,
    ) -> None:
        self._audit_sink(
            ActionAuditRecord(
                operation_id=operation_id,
                namespace=self._namespace,
                actor_id=self._actor_id,
                action=action,
                branch_state=branch_state,
                authorization_revision=decision.authorization_revision,
                allowed=decision.allowed,
                reason=decision.reason,
                phase=ActionAuditPhase.DECISION,
                executed=False,
                succeeded=None,
            )
        )

    def _record_result(
        self,
        operation_id: str,
        action: str,
        branch_state: BranchState,
        decision: ActionDecision,
        *,
        succeeded: bool,
        error_type: str | None,
    ) -> None:
        self._audit_sink(
            ActionAuditRecord(
                operation_id=operation_id,
                namespace=self._namespace,
                actor_id=self._actor_id,
                action=action,
                branch_state=branch_state,
                authorization_revision=decision.authorization_revision,
                allowed=decision.allowed,
                reason=decision.reason,
                phase=ActionAuditPhase.RESULT,
                executed=True,
                succeeded=succeeded,
                error_type=error_type,
            )
        )


def _validate_action_schema(parameters: object) -> None:
    if not isinstance(parameters, Mapping) or parameters.get("type") != "object":
        raise ValueError("action parameters must be an object schema")
    properties = parameters.get("properties")
    if not isinstance(properties, Mapping) or any(not isinstance(key, str) for key in properties):
        raise ValueError("action schema properties must be a string-keyed object")
    if parameters.get("additionalProperties") is not False:
        raise ValueError("action schema must disable additionalProperties")
    required = parameters.get("required", [])
    if (
        not isinstance(required, list)
        or any(not isinstance(key, str) for key in required)
        or not set(required) <= set(properties)
    ):
        raise ValueError("action schema required fields must name declared properties")
    for name, schema in properties.items():
        if not isinstance(schema, Mapping):
            raise ValueError(f"action schema property {name!r} must be an object")
        schema_type = schema.get("type")
        if not isinstance(schema_type, str) or schema_type not in {
            "array",
            "boolean",
            "integer",
            "null",
            "number",
            "object",
            "string",
        }:
            raise ValueError(f"action schema property {name!r} has an unsupported type")


def _validate_action_arguments(
    parameters: Mapping[str, object],
    arguments: Mapping[str, object],
) -> None:
    properties = parameters["properties"]
    required = parameters.get("required", [])
    if not isinstance(properties, Mapping) or not isinstance(required, list):
        raise ValueError("invalid registered action schema")
    unknown = set(arguments) - set(properties)
    if unknown:
        raise ValueError("tool arguments contain unsupported fields")
    missing = set(required) - set(arguments)
    if missing:
        raise ValueError("tool arguments are missing required fields")
    for name, value in arguments.items():
        schema = properties[name]
        if not isinstance(schema, Mapping) or not _matches_schema_type(value, schema.get("type")):
            raise ValueError(f"tool arguments contain invalid field: {name}")
        allowed_values = schema.get("enum")
        if isinstance(allowed_values, list) and value not in allowed_values:
            raise ValueError(f"tool arguments contain invalid field: {name}")


def _matches_schema_type(value: object, schema_type: object) -> bool:
    if schema_type == "string":
        return isinstance(value, str)
    if schema_type == "integer":
        return isinstance(value, int) and not isinstance(value, bool)
    if schema_type == "number":
        return isinstance(value, (int, float)) and not isinstance(value, bool)
    if schema_type == "boolean":
        return isinstance(value, bool)
    if schema_type == "object":
        return isinstance(value, Mapping)
    if schema_type == "array":
        return isinstance(value, list)
    if schema_type == "null":
        return value is None
    return False


def _action_result_json(
    action: str,
    decision: ActionDecision,
    *,
    executed: bool,
    succeeded: bool,
    result: object | None = None,
) -> str:
    payload: dict[str, object] = {
        "action": action,
        "allowed": decision.allowed,
        "authorization_revision": decision.authorization_revision,
        "executed": executed,
        "reason": decision.reason,
        "succeeded": succeeded,
    }
    if executed and succeeded:
        payload["result"] = result
    return json.dumps(payload, ensure_ascii=False, separators=(",", ":"), sort_keys=True)
