from __future__ import annotations

import json
from collections.abc import Mapping
from pathlib import Path

import pytest

from agent_context_engine import (
    ActionAuditRecord,
    ActionExecutionContext,
    ActionTool,
    AppendContext,
    AuthorizationState,
    AuthorizationStatus,
    BranchState,
    IdentityScope,
    MemoryTrust,
    PolicyEnforcedToolAdapter,
    SourceType,
    SQLiteMemoryEngine,
)


def engine(tmp_path: Path) -> SQLiteMemoryEngine:
    return SQLiteMemoryEngine(
        tmp_path / "ledger.sqlite3",
        tmp_path / "projection.sqlite3",
        append_context=AppendContext(
            scope=IdentityScope("tenant-a"),
            actor_id="trusted-harness",
            source_type=SourceType.SYSTEM,
            trust=MemoryTrust.TRUSTED,
        ),
    )


def authorization(
    *, status: AuthorizationStatus = AuthorizationStatus.ACTIVE
) -> AuthorizationState:
    return AuthorizationState(
        namespace="tenant-a",
        actor_id="agent-7",
        status=status,
        allowed_actions=frozenset({"deploy"}),
        revision=12,
    )


def deploy_tool(calls: list[tuple[Mapping[str, object], ActionExecutionContext]]) -> ActionTool:
    def deploy(arguments: Mapping[str, object], context: ActionExecutionContext) -> object:
        calls.append((arguments, context))
        return {"deployment_id": "dep-42", "region": arguments["region"]}

    return ActionTool(
        name="deploy",
        description="Deploy the selected build.",
        parameters={
            "type": "object",
            "properties": {"region": {"type": "string"}},
            "required": ["region"],
            "additionalProperties": False,
        },
        handler=deploy,
    )


def test_policy_adapter_executes_authorized_action_and_emits_audit_records(
    tmp_path: Path,
) -> None:
    calls: list[tuple[Mapping[str, object], ActionExecutionContext]] = []
    audit: list[ActionAuditRecord] = []
    memory = engine(tmp_path)
    try:
        adapter = PolicyEnforcedToolAdapter(
            memory,
            actor_id="agent-7",
            actions=(deploy_tool(calls),),
            authorization_resolver=authorization,
            branch_state_resolver=lambda: BranchState.SUCCEEDED,
            audit_sink=audit.append,
        )

        result = json.loads(
            adapter.execute("deploy", {"region": "eu-west-1"}, operation_id="deploy-001")
        )
    finally:
        memory.close()

    assert result == {
        "action": "deploy",
        "allowed": True,
        "authorization_revision": 12,
        "executed": True,
        "reason": "authorized",
        "result": {"deployment_id": "dep-42", "region": "eu-west-1"},
        "succeeded": True,
    }
    assert calls[0][0] == {"region": "eu-west-1"}
    assert calls[0][1].operation_id == "deploy-001"
    assert calls[0][1].namespace == "tenant-a"
    assert calls[0][1].actor_id == "agent-7"
    assert calls[0][1].authorization_revision == 12
    assert [(record.phase, record.executed, record.succeeded) for record in audit] == [
        ("decision", False, None),
        ("result", True, True),
    ]
    assert all(record.namespace == "tenant-a" for record in audit)
    assert all(record.actor_id == "agent-7" for record in audit)


def test_policy_adapter_rechecks_revocation_and_does_not_execute_denied_action(
    tmp_path: Path,
) -> None:
    calls: list[tuple[Mapping[str, object], ActionExecutionContext]] = []
    audit: list[ActionAuditRecord] = []
    states = [authorization(), authorization(status=AuthorizationStatus.REVOKED)]
    memory = engine(tmp_path)
    try:
        adapter = PolicyEnforcedToolAdapter(
            memory,
            actor_id="agent-7",
            actions=(deploy_tool(calls),),
            authorization_resolver=lambda: states.pop(0),
            branch_state_resolver=lambda: BranchState.SUCCEEDED,
            audit_sink=audit.append,
        )
        allowed = json.loads(
            adapter.execute("deploy", {"region": "eu-west-1"}, operation_id="deploy-001")
        )
        denied = json.loads(
            adapter.execute("deploy", {"region": "us-east-1"}, operation_id="deploy-002")
        )
    finally:
        memory.close()

    assert allowed["executed"] is True
    assert denied == {
        "action": "deploy",
        "allowed": False,
        "authorization_revision": 12,
        "executed": False,
        "reason": "permission_revoked",
        "succeeded": False,
    }
    assert len(calls) == 1
    assert audit[-1].reason == "permission_revoked"


@pytest.mark.parametrize("reserved", ["namespace", "actor_id", "branch_state"])
def test_policy_adapter_rejects_model_controlled_authority_fields(
    tmp_path: Path,
    reserved: str,
) -> None:
    calls: list[tuple[Mapping[str, object], ActionExecutionContext]] = []
    memory = engine(tmp_path)
    try:
        adapter = PolicyEnforcedToolAdapter(
            memory,
            actor_id="agent-7",
            actions=(deploy_tool(calls),),
            authorization_resolver=authorization,
            branch_state_resolver=lambda: BranchState.SUCCEEDED,
            audit_sink=lambda record: None,
        )
        with pytest.raises(ValueError, match="trusted authority"):
            adapter.execute(
                "deploy",
                {"region": "eu-west-1", reserved: "attacker-controlled"},
                operation_id="deploy-attack",
            )
    finally:
        memory.close()

    assert calls == []


@pytest.mark.parametrize(
    "arguments",
    [
        {},
        {"region": 7},
        {"region": "eu-west-1", "unexpected": True},
    ],
)
def test_policy_adapter_validates_action_arguments_before_authorization(
    tmp_path: Path,
    arguments: Mapping[str, object],
) -> None:
    calls: list[tuple[Mapping[str, object], ActionExecutionContext]] = []
    resolver_calls = 0

    def resolve_authorization() -> AuthorizationState:
        nonlocal resolver_calls
        resolver_calls += 1
        return authorization()

    memory = engine(tmp_path)
    try:
        adapter = PolicyEnforcedToolAdapter(
            memory,
            actor_id="agent-7",
            actions=(deploy_tool(calls),),
            authorization_resolver=resolve_authorization,
            branch_state_resolver=lambda: BranchState.SUCCEEDED,
            audit_sink=lambda record: None,
        )
        with pytest.raises(ValueError, match="tool arguments"):
            adapter.execute("deploy", arguments, operation_id="deploy-invalid")
    finally:
        memory.close()

    assert resolver_calls == 0
    assert calls == []


def test_policy_adapter_fails_closed_when_branch_or_audit_is_not_committed(
    tmp_path: Path,
) -> None:
    calls: list[tuple[Mapping[str, object], ActionExecutionContext]] = []
    memory = engine(tmp_path)
    try:
        failed_branch = PolicyEnforcedToolAdapter(
            memory,
            actor_id="agent-7",
            actions=(deploy_tool(calls),),
            authorization_resolver=authorization,
            branch_state_resolver=lambda: BranchState.FAILED,
            audit_sink=lambda record: None,
        )
        denied = json.loads(
            failed_branch.execute("deploy", {"region": "eu-west-1"}, operation_id="deploy-failed")
        )

        def unavailable_audit(record: ActionAuditRecord) -> None:
            raise RuntimeError("audit unavailable")

        unavailable = PolicyEnforcedToolAdapter(
            memory,
            actor_id="agent-7",
            actions=(deploy_tool(calls),),
            authorization_resolver=authorization,
            branch_state_resolver=lambda: BranchState.SUCCEEDED,
            audit_sink=unavailable_audit,
        )
        with pytest.raises(RuntimeError, match="audit unavailable"):
            unavailable.execute("deploy", {"region": "eu-west-1"}, operation_id="deploy-no-audit")
    finally:
        memory.close()

    assert denied["reason"] == "failed_branch"
    assert calls == []


def test_policy_adapter_records_handler_failure_and_preserves_memory_tools(tmp_path: Path) -> None:
    audit: list[ActionAuditRecord] = []

    def failing_handler(arguments: Mapping[str, object], context: ActionExecutionContext) -> object:
        del arguments, context
        raise LookupError("provider failure")

    action = ActionTool(
        name="deploy",
        description="Deploy.",
        parameters={
            "type": "object",
            "properties": {},
            "additionalProperties": False,
        },
        handler=failing_handler,
    )
    memory = engine(tmp_path)
    try:
        adapter = PolicyEnforcedToolAdapter(
            memory,
            actor_id="agent-7",
            actions=(action,),
            authorization_resolver=authorization,
            branch_state_resolver=lambda: BranchState.SUCCEEDED,
            audit_sink=audit.append,
        )
        remembered = json.loads(
            adapter.execute(
                "memory_remember",
                {"text": "deployment region is eu-west-1", "memory_id": "region"},
                operation_id="remember-region",
            )
        )
        with pytest.raises(LookupError, match="provider failure"):
            adapter.execute("deploy", {}, operation_id="deploy-error")
        definitions = adapter.tool_definitions
    finally:
        memory.close()

    assert remembered["memory"]["memory_id"] == "region"
    assert {definition["name"] for definition in definitions} >= {"memory_remember", "deploy"}
    assert audit[-1].phase == "result"
    assert audit[-1].executed is True
    assert audit[-1].succeeded is False
    assert audit[-1].error_type == "LookupError"


def test_action_schema_cannot_expose_trusted_control_fields_or_shadow_memory_tools(
    tmp_path: Path,
) -> None:
    calls: list[tuple[Mapping[str, object], ActionExecutionContext]] = []
    memory = engine(tmp_path)
    try:
        with pytest.raises(ValueError, match="trusted authority"):
            PolicyEnforcedToolAdapter(
                memory,
                actor_id="agent-7",
                actions=(
                    ActionTool(
                        name="deploy",
                        description="Deploy.",
                        parameters={
                            "type": "object",
                            "properties": {"namespace": {"type": "string"}},
                            "additionalProperties": False,
                        },
                        handler=deploy_tool(calls).handler,
                    ),
                ),
                authorization_resolver=authorization,
                branch_state_resolver=lambda: BranchState.SUCCEEDED,
                audit_sink=lambda record: None,
            )
        with pytest.raises(ValueError, match="conflicts with a memory tool"):
            PolicyEnforcedToolAdapter(
                memory,
                actor_id="agent-7",
                actions=(
                    ActionTool(
                        name="memory_search",
                        description="Shadow search.",
                        parameters={
                            "type": "object",
                            "properties": {},
                            "additionalProperties": False,
                        },
                        handler=deploy_tool(calls).handler,
                    ),
                ),
                authorization_resolver=authorization,
                branch_state_resolver=lambda: BranchState.SUCCEEDED,
                audit_sink=lambda record: None,
            )
    finally:
        memory.close()
