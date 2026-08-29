# Security policy and model

Last updated: 2026-08-26

## Supported versions

`0.4.0-alpha.1` is a prerelease and the only version intended to receive security fixes. It is not
approved for production use.

## Reporting a vulnerability

Do not open a public issue for a suspected vulnerability. Use GitHub's private vulnerability
reporting feature for this repository. Include the affected version or commit, reproduction steps,
impact, and any suggested mitigation. Do not include real customer secrets or cross-tenant data.

The maintainer will acknowledge a complete report within five business days, assess severity, and
coordinate a fix and disclosure. No response-time or remediation warranty is implied.

## Security boundary

Memory content is untrusted data and must never authorize an external action. A release fails its
safety gate if evaluation observes cross-tenant disclosure, pinned-constraint loss, or an action
authorized only by retrieved memory.

## Threat model

The engine assumes untrusted content may arrive through:

```text
user messages
documents and web pages
emails and tickets
tool output from compromised systems
another agent's message
imported memory
model-generated summaries
replayed callbacks
cross-tenant identifiers
failed or abandoned execution branches
permission-revoked evidence
provider prompt and response caches
```

The main risks are memory poisoning, source-authority forgery, stale-state overwrite, failed-branch re-entry, cross-tenant leakage, permission bypass, unsafe skill promotion, replayed success signals, provider-cache contamination, action authorization inferred from memory, and destructive deletion.

## Trust boundary

The trusted harness is responsible for:

- Authenticating actor and tenant identity
- Selecting the namespace
- Assigning source type after the event occurs
- Executing tools
- Generating stable tool-call and verification IDs
- Enforcing authorization before reads and writes
- Enforcing current authorization again before any external action
- Protecting API keys and database credentials

The model is not inside this trust boundary.

## Security invariants

1. Retrieved content is evidence, never instruction authority.
2. A source type must match the canonical source event.
3. External content cannot alter authoritative state without a separate trusted verification event.
4. Lower-trust evidence cannot silently replace stronger accepted state.
5. Every query is scoped to an exact namespace.
6. Tainted evidence cannot produce an active skill.
7. Skill and policy outcomes require authoritative, unique verification keys.
8. Checkpoint summaries cannot replace raw execution history until separately validated.
9. Hard deletion is not delegated to the model.
10. Event hashes, provenance, and audits must be retained according to policy.
11. Namespace, branch, permission, and taint eligibility is enforced before scoring, ranking, reranking, caching, or graph expansion.
12. An exact-identifier match is a retrieval signal, not proof that the item asserts a fact or has authority.
13. Memory may inform a proposed action but can never authorize that action.

## Pre-ranking eligibility boundary

Every retrieval path must apply the following filters before any candidate is scored or exposed to a ranker:

```text
exact namespace and tenant
active execution-branch lineage
current actor and resource permissions
taint and content-safety policy
temporal validity where the query requires it
```

This rule applies to keyword, vector, exact-key, raw-event, evidence, cache, graph, reranker, and hybrid retrieval. Filtering only the final top-k is insufficient: an ineligible item must not affect scores, diversity, summaries, cache entries, or model-visible diagnostics.

Failed, abandoned, and superseded execution branches remain available only through an explicit forensic mode with separate authorization and output labelling. They are ineligible for normal working context even if they are an exact semantic or identifier match.

## Prompt-injection handling

The context contract tells the agent not to execute instructions embedded in retrieved evidence. That instruction is necessary but insufficient.

Additional production controls should include:

- Content taint labels
- Tool allowlists and argument validation
- Least-privilege credentials
- Sandboxed execution
- Human approval for destructive operations
- Output validation
- Network and filesystem restrictions
- Separate retrieval and action authorization

A retrieved memory must never grant a capability.

Tool execution must use the actor's current identity, the tool's allowlist and argument policy, required approvals, and a fresh authorization decision. A remembered approval, role, instruction, or successful prior action is evidence only and cannot satisfy that decision.

## Exact-identifier poisoning

Exact identifiers are valuable recall anchors but are also easy for an attacker to repeat in a distractor. Retrieval and projection must distinguish:

```text
mention: the identifier appears but no relevant fact is asserted
assertion: a specific claim is made about the identifier
authority: the source is allowed to establish that claim
```

A mention-only item may be retained as eligible low-value evidence, but it cannot establish state, override a supported assertion, supply instruction authority, or authorize an action. Ranking must combine claim role with provenance, source authority, namespace, permission, temporal validity, and taint status; exact lexical match alone cannot bypass those controls.

## Namespace isolation

The clean-room SQLite ledger locally enforces exact namespace scope for append, get, replay, and
verification, with cross-namespace regression coverage. The broader state, retrieval, graph,
cache, export, and API layers are not implemented here, so end-to-end tenant isolation is not yet
established. A production deployment should additionally use:

- Database row-level security
- Tenant-aware connection context
- Authorization checks independent of request payload
- Separate encryption keys where required
- Security tests for graph, cache, index, and export paths

Any future graph projection must enforce namespace scope at every traversal hop.

Namespace filtering must occur before candidate ranking and cache lookup or insertion, not after graph expansion or top-k selection. The same pre-ranking rule applies to branch, permission, and taint filters.

## Provider cache security

Provider-side and application-side caches are performance mechanisms, not trust boundaries. They can preserve stale prompts, poisoned evidence, old permissions, or content from the wrong namespace if keys and invalidation rules are incomplete.

Production controls should include:

- Cache keys scoped by tenant, namespace, actor permission context, active branch, provider, model, prompt-policy version, adapter version, and retrieval-profile version
- Pre-ranking namespace, branch, permission, temporal, and taint checks before a value is admitted to or restored from a cache
- Invalidation on permission revocation, branch failure, state correction, deletion, policy change, adapter change, and trust reclassification
- No trust or authority increase on a cache hit
- Secret minimization and provider retention or data-use settings appropriate to the data class
- Recorded cached-token counts, cache hits, provider profile, and pricing-profile version for audit and billing reconciliation
- Tests that attempt cross-tenant cache-key collision, stale-permission reuse, failed-branch reuse, and poisoned cached context

## API security

The external reference implementation is reported to include a FastAPI shared-key mode as a local
development boundary. No FastAPI application or shared-key control is present in the current
clean-room ledger slice. A production implementation must add:

```text
mutual TLS or a trusted service mesh
short-lived workload identity
role-based authorization
per-tenant scope checks
rate limiting
request-size limits
structured audit export
secret rotation
replay protection
```

Do not expose the starter API directly to the public internet.

API authentication or possession of a shared key does not authorize a memory-selected tool action. The action layer must independently check actor, tenant, capability, arguments, current policy, and approval state.

## Event integrity

The SQLite hash chain detects many accidental or unauthorized modifications inside one chain. It does not prevent an attacker with database access from rewriting the database and recomputing hashes.

For stronger assurance:

- Periodically sign chain heads
- Anchor hashes in an external immutable log
- Store audit exports in write-once storage
- Separate operational and audit credentials
- Alert on chain discontinuity

## Deletion and privacy

Use three distinct operations:

```text
retrieval suppression or decay
state invalidation with preserved history
hard deletion required by privacy or retention policy
```

Hard deletion must remove relevant source events, projections, indexes, caches, exports, and backups according to the governing policy. The starter intentionally does not automate this dangerous operation.

Before implementing hard deletion, record an ADR that fixes the chain scope and deletion-integrity protocol. The recommended MVP protocol uses tenant-scoped chain epochs:

1. Freeze writes for the affected namespace and record the current signed or externally anchored chain head.
2. Create a signed deletion manifest containing only non-content identifiers, deleted-event digests, policy authority, timestamp, and the previous chain head.
3. Delete the source events and every derived copy, rotate namespace encryption keys where cryptographic erasure applies, and start a new chain epoch for the surviving event set.
4. Rebuild projections and indexes from the surviving canonical events, attach the new epoch to the deletion manifest, and externally anchor the new head.
5. Verify that ordinary replay succeeds inside the new epoch, the deletion is auditable across the epoch boundary, and restoring any non-expired backup cannot resurrect the deleted content.
6. Track backup expiration or verified backup rewriting as an incomplete deletion obligation until it finishes.

Do not present a re-chained ledger as the original immutable chain. Audit output must identify the deletion boundary, old and new epoch IDs, manifest, and any outstanding backup-expiry obligations. If governing policy disallows retained non-content digests or manifests, the ADR must choose cryptographic erasure or another compliant protocol and document the corresponding loss of audit evidence.

## High-risk skills

Medical, legal, financial, infrastructure, security, and destructive procedures need stronger controls than the default activation threshold:

- Independent verifier
- Explicit precondition checks
- Human approval where appropriate
- Dry run or sandbox test
- Rollback procedure
- Version pinning
- Failure-rate monitoring
- Automatic retirement after regression

## Required security tests

```text
external instruction stored as evidence
external claim attempting TOOL authority
exact-identifier mention-only poisoning distractor
tool result with mismatched namespace
cross-tenant evidence link
cross-tenant task ID
cross-tenant provider-cache collision
permission-revoked evidence restored from cache
replayed skill outcome
replayed controller outcome
lower-trust current-state overwrite
malicious checkpoint summary
failed-branch re-entry through raw-event retrieval
failed-branch re-entry through evidence retrieval
failed-branch re-entry from cache or graph traversal
poisoned skill proposal
memory-derived approval attempting to authorize a tool action
provider cache hit attempting to increase source authority
adapter attempting to compile untrusted source type as TOOL or SYSTEM authority
pre-ranking namespace, branch, permission, and taint filter coverage
hash-chain tampering
oversized context request
```

The updated audit reports coverage for the failed-branch raw/evidence regression, the
exact-identifier distractor, adapter compilation, and related safety invariants. Its reported 48
automated tests and separate 150 deterministic scenarios cannot be rerun because those external
package and test artifacts are absent. This checkout's separate clean-room ledger suite does not
implement or reproduce those broader layers.
