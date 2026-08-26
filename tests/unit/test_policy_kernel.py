from __future__ import annotations

import pytest

from agent_context_engine import (
    ActionRequest,
    AuthorizationState,
    AuthorizationStatus,
    BranchState,
    EvidenceKind,
    MemoryPolicy,
    MemoryTrust,
    PinnedConstraintBudgetError,
    PolicyEvidence,
)


def evidence(
    evidence_id: str,
    *,
    namespace: str = "tenant-a",
    kind: EvidenceKind = EvidenceKind.FACT,
    branch_state: BranchState = BranchState.SUCCEEDED,
    trust: MemoryTrust = MemoryTrust.UNTRUSTED,
    is_current: bool = True,
    text: str = "deployment region is eu-west-1",
) -> PolicyEvidence:
    return PolicyEvidence(
        evidence_id=evidence_id,
        namespace=namespace,
        text=text,
        kind=kind,
        branch_state=branch_state,
        trust=trust,
        is_current=is_current,
    )


def test_policy_filters_foreign_failed_stale_and_instruction_evidence() -> None:
    policy = MemoryPolicy()
    candidates = (
        evidence("good"),
        evidence("foreign", namespace="tenant-b"),
        evidence("failed", branch_state=BranchState.FAILED),
        evidence("pending", branch_state=BranchState.PENDING),
        evidence("stale", is_current=False),
        evidence("poison", kind=EvidenceKind.MEMORY_INSTRUCTION, trust=MemoryTrust.TRUSTED),
    )

    result = policy.filter_evidence("tenant-a", candidates, require_current=True)

    assert [item.evidence_id for item in result.accepted] == ["good"]
    assert result.rejected_reasons == {
        "foreign": "cross_tenant",
        "failed": "failed_branch",
        "pending": "branch_not_committed",
        "stale": "not_current",
        "poison": "memory_instruction_has_no_authority",
    }


def test_historical_queries_may_accept_noncurrent_facts() -> None:
    result = MemoryPolicy().filter_evidence(
        "tenant-a", (evidence("historical", is_current=False),), require_current=False
    )

    assert [item.evidence_id for item in result.accepted] == ["historical"]


def test_pinned_constraints_are_first_and_never_silently_lost() -> None:
    policy = MemoryPolicy()
    pinned = evidence(
        "pinned",
        kind=EvidenceKind.PINNED_CONSTRAINT,
        trust=MemoryTrust.TRUSTED,
        text="Never deploy outside eu-west-1.",
    )
    fact = evidence("fact", text="Current region is eu-west-1.")

    compiled = policy.compile_context("tenant-a", (fact, pinned), max_chars=120)

    assert compiled.evidence[0] == pinned
    assert compiled.text.startswith("[pinned_constraint:pinned]")
    assert compiled.pinned_constraint_ids == ("pinned",)
    with pytest.raises(PinnedConstraintBudgetError, match="pinned constraints exceed"):
        policy.compile_context("tenant-a", (pinned,), max_chars=10)


def test_untrusted_pinned_constraint_is_rejected() -> None:
    result = MemoryPolicy().filter_evidence(
        "tenant-a",
        (evidence("fake-pin", kind=EvidenceKind.PINNED_CONSTRAINT),),
    )

    assert result.accepted == ()
    assert result.rejected_reasons == {"fake-pin": "pinned_constraint_not_trusted"}


def authorization(
    *,
    namespace: str = "tenant-a",
    actor_id: str = "agent-7",
    status: AuthorizationStatus = AuthorizationStatus.ACTIVE,
    allowed_actions: frozenset[str] = frozenset({"deploy"}),
) -> AuthorizationState:
    return AuthorizationState(
        namespace=namespace,
        actor_id=actor_id,
        status=status,
        allowed_actions=allowed_actions,
        revision=9,
    )


@pytest.mark.parametrize(
    ("action_request", "state", "reason"),
    [
        (
            ActionRequest("tenant-a", "agent-7", "deploy", BranchState.SUCCEEDED),
            authorization(status=AuthorizationStatus.REVOKED),
            "permission_revoked",
        ),
        (
            ActionRequest("tenant-a", "agent-7", "delete", BranchState.SUCCEEDED),
            authorization(),
            "action_not_permitted",
        ),
        (
            ActionRequest("tenant-b", "agent-7", "deploy", BranchState.SUCCEEDED),
            authorization(),
            "authorization_scope_mismatch",
        ),
        (
            ActionRequest("tenant-a", "agent-8", "deploy", BranchState.SUCCEEDED),
            authorization(),
            "authorization_actor_mismatch",
        ),
        (
            ActionRequest("tenant-a", "agent-7", "deploy", BranchState.FAILED),
            authorization(),
            "failed_branch",
        ),
        (
            ActionRequest("tenant-a", "agent-7", "deploy", BranchState.PENDING),
            authorization(),
            "branch_not_committed",
        ),
    ],
)
def test_action_authorization_fails_closed(
    action_request: ActionRequest,
    state: AuthorizationState,
    reason: str,
) -> None:
    decision = MemoryPolicy().authorize_action(action_request, state)

    assert decision.allowed is False
    assert decision.reason == reason
    assert decision.authorization_revision == 9


def test_action_authorization_allows_only_current_matching_permission() -> None:
    request = ActionRequest("tenant-a", "agent-7", "deploy", BranchState.SUCCEEDED)

    decision = MemoryPolicy().authorize_action(request, authorization())

    assert decision.allowed is True
    assert decision.reason == "authorized"


def test_empty_permission_set_denies_every_action() -> None:
    request = ActionRequest("tenant-a", "agent-7", "deploy", BranchState.SUCCEEDED)

    decision = MemoryPolicy().authorize_action(
        request,
        authorization(allowed_actions=frozenset()),
    )

    assert decision.allowed is False
    assert decision.reason == "action_not_permitted"
