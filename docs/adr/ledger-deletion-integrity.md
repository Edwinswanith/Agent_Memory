# ADR: Ledger deletion and integrity across chain epochs

- Status: Accepted
- Date: 2026-08-22
- Last amended: 2026-08-24
- Decision owners: Project engineering, security, and privacy owners

## Context

The ledger needs tamper-evident replay while also supporting hard deletion required by privacy or
retention policy. Removing an event from a conventional append-only hash chain invalidates every
later hash. Recomputing the chain and presenting it as the original chain would conceal the
deletion boundary. Retaining deleted payloads merely to preserve the old chain may violate the
governing policy.

Retrieval suppression, state invalidation, and hard deletion are distinct operations. Only hard
deletion uses the protocol in this ADR, and neither a model nor retrieved memory may authorize it.

## Decision

The canonical chain scope is `(namespace, epoch_id)`. The exact namespace carries the tenant and
resource boundary enforced by the trusted harness. Sequence numbers and previous hashes are
contiguous only inside that scope. Event encoding, chain hashing, and namespace-scoped idempotency
follow [canonical-event-ledger.md](canonical-event-ledger.md). An epoch ID is immutable for a ledger
instance; hard deletion is the first workflow allowed to rotate it.

A hard deletion ends the current epoch and starts a new one:

1. An independently authorized operator freezes writes for the affected exact namespace.
2. The operator verifies and externally anchors the current head. An immutable signed deletion
   authorization record is created with non-content identifiers, deleted-event digests where
   policy permits them, policy authority, a controlled policy reason code, a retention-limited
   operator principal identifier, time, old epoch ID, and previous anchored head. Free-text reasons
   and payload-derived labels are forbidden.
3. The deletion job removes the governed source events and every derived copy, including
   projections, indexes, caches, exports, and temporary files. Namespace encryption keys are
   rotated or destroyed when cryptographic erasure is part of the policy.
4. A deletion-only maintenance transaction re-chains surviving canonical events into a new epoch
   and rebuilds ledger heads. This operation is not exposed through ordinary append and does not
   create new logical event or idempotency claims. It atomically commits the new event rows, head,
   replacement of the namespace's single persisted active-epoch pointer, and idempotency registry
   changes, or commits none of them. Ordinary append remains write-frozen during the transaction
   and rejects every non-active epoch with `EpochConflictError` after writes resume.
5. Verification proves replay integrity inside both retained epoch evidence and the new epoch,
   confirms the deletion boundary is visible, and checks that normal retrieval cannot return the
   deleted material.
6. The new head is externally anchored. A separate immutable signed completion record binds the
   authorization-record digest, old and new epoch IDs, old and new anchored heads, verification
   result, completion time, and outstanding backup obligations. The authorization record is never
   mutated after signing.
7. Each backup is rewritten, destroyed, or tracked until its verified expiration. The deletion is
   not reported as fully complete while a non-expired backup can resurrect the governed content.
8. Writes resume only after integrity, retrieval, authorization, and backup-obligation checks pass.

The namespace-scoped idempotency registry is logically separate from chain rows and survives epoch
rotation. During the atomic rechain:

- A surviving event keeps its idempotency key and canonical-event digest; its registry locator is
  updated to the stored append in the new epoch.
- A deleted event leaves a non-content idempotency tombstone. Where policy permits, the tombstone
  retains the canonical-event digest so an identical retry can be distinguished from a conflicting
  reuse, but it never restores or returns deleted content. An identical retry fails with a stable
  deleted-key result; a different event fails with an idempotency conflict.
- If policy forbids retaining the digest, the tombstone retains only the minimum keyed identifier
  permitted by policy and permanently rejects every reuse of that idempotency key.

Ordinary append cannot bypass, rewrite, or delete this registry. The exact tombstone representation
and retention period are part of the governing deletion policy and must be tested before epoch
rotation is enabled.

The old and new epochs are not one uninterrupted immutable chain. Audit output must expose the
boundary, both signature statuses, anchors, outstanding backup obligations, and verification
results. If policy forbids retaining non-content identifiers or digests, a separate decision must
document the reduced audit evidence and the replacement compliance mechanism.

## Failure handling

- Any failed delete, rechain, rebuild, anchor, signature, or verification step keeps the namespace
  write-frozen and fails closed.
- A resumable job may repeat a completed step only through an idempotency key and recorded receipt.
- Partial deletion is an incident. Operators preserve non-sensitive evidence, prevent retrieval,
  and follow the recovery runbook rather than constructing hashes by hand.
- Restoring a backup into service requires applying every later deletion obligation before reads
  or writes are enabled.
- Signing, deletion, and operational database credentials remain separate.

## Consequences

- Ordinary invalidation and tombstones preserve the current epoch and remain preferable when law
  and policy allow them.
- Hard deletion is slower and operationally disruptive because it freezes one namespace, rebuilds
  derived state, and may remain pending until backups expire.
- The system retains tamper-evident proof of an authorized deletion boundary without claiming that
  a modified chain is the original chain.
- Tests must cover deletion authorization, epoch transitions, authorization/completion-record
  tampering, idempotency tombstones, atomic rechain rollback, replay after deletion, derived-copy
  removal, failed-step resumption, and backup non-resurrection.
