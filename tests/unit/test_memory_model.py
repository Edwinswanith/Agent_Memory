from __future__ import annotations

import pytest

from agent_context_engine import AppendContext, IdentityScope, MemoryTrust, SourceType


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
