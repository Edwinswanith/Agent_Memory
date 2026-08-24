# ADR: Canonical event codec and first-slice ledger contract

- Status: Accepted
- Date: 2026-08-22
- Last amended: 2026-08-24
- Decision owners: Project engineering and security owners

## Context

Deterministic replay, idempotency, and hash-chain verification require every implementation to
produce identical bytes for the same event. JSON without a fixed value domain, Unicode policy,
timestamp form, and key ordering is not canonical. The first SQLite slice also needs an explicit
chain scope that is compatible with the deletion epoch protocol.

## Decision

### Immutable event envelope

Codec version 1 serializes exactly these ten immutable fields:

```text
schema_version
id
namespace
event_type
actor_id
content
source_type
event_time
transaction_time
metadata
```

`schema_version` is the string `"1"`. Unsupported schema or codec versions fail closed. Stored
`previous_hash` and `event_hash` values, ledger position, idempotency key, and epoch ID are not
members of this immutable event envelope and are excluded from its canonical JSON.

The version-1 field schema is:

| Field | Type and constraint | Trust assignment |
|---|---|---|
| `schema_version` | Exact string `"1"` | Codec contract |
| `id` | Non-empty NFC Unicode string; unique within a namespace and epoch | Stable ID from the trusted harness |
| `namespace` | Non-empty NFC Unicode string used as an opaque, exact scope | Resolved from authenticated host state, never model or request content |
| `event_type` | Non-empty NFC Unicode string from the adapter's versioned event taxonomy | Trusted lifecycle adapter |
| `actor_id` | Non-empty NFC Unicode string identifying the authenticated actor | Trusted harness |
| `content` | Any version-1 safe JSON value defined below | May be untrusted evidence; grants no authority |
| `source_type` | One of `USER`, `SYSTEM`, `TOOL`, `INFERRED`, `EXTERNAL`, or `IMPORTED` | Derived from the trusted callback path, never supplied by model content |
| `event_time` | Timezone-aware timestamp | Trusted adapter records occurrence time under its source policy |
| `transaction_time` | Timezone-aware timestamp preserved across retries | Trusted harness or ledger boundary records receipt time |
| `metadata` | String-keyed object containing version-1 safe JSON values | Provenance only; cannot override envelope identity or authority |

For opaque identifiers, version 1 performs no trimming, case folding, path parsing, or delimiter
interpretation. Empty and all-whitespace values are rejected; otherwise the NFC-normalized code
point sequence is the identity. The trusted harness must enforce namespace grammar and actor
authorization before calling this first-slice ledger. The ledger API is a trusted-boundary interface
and must not be exposed directly to a request body or model output.

### First-slice input bounds

The codec and ledger enforce these fail-closed, version-1 resource bounds before hashing,
idempotency comparison, or storage:

- `MAX_IDENTIFIER_LENGTH = 512`: each NFC-normalized `id`, `namespace`, `event_type`, `actor_id`,
  `epoch_id`, and `idempotency_key` contains at most 512 Unicode code points, using Python `len()`
  semantics. Empty and all-whitespace values remain invalid.
- `MAX_JSON_DEPTH = 32`: the recursive container depth of each `content` and `metadata` value must
  not exceed 32. A root list or object is depth 1, every nested list or object increments depth by
  one, and scalars do not increment it; depth 32 is accepted and depth 33 is rejected.
- `MAX_COLLECTION_MEMBERS = 10_000`: member count is aggregated across `content` and `metadata`.
  Every list element and mapping entry counts once; a nested container counts as its parent's
  member and its children also count. The two root containers do not count merely for being roots,
  and a mapping key is not an additional member beyond its entry.
- `MAX_CANONICAL_EVENT_BYTES = 1_048_576`: the complete canonical event byte sequence, including
  the domain separator and NUL byte, is at most 1,048,576 bytes. As an allocation preflight, the
  aggregate post-NFC UTF-8 bytes of every string value and mapping key across `content` and
  `metadata` also cannot exceed this ceiling; the final serialized-byte check remains authoritative
  because JSON escaping, syntax, and envelope fields add bytes.

Adapters may impose smaller profile-specific limits, but they cannot raise these codec limits.
Inputs that exceed a bound fail as validation errors rather than surfacing a recursion or allocation
failure. Cyclic lists or mappings are not JSON and fail as validation errors before serialization.
The exported constant names and values are part of the first-slice compatibility contract; changing
them requires the versioning decision below.

### Canonical bytes

The canonical event bytes are the following byte concatenation:

```text
ASCII("agent-context-engine:event:v1") || NUL || UTF8(canonical_json(envelope))
```

The domain separator is exact: the ASCII bytes `agent-context-engine:event:v1` followed by the
single byte `0x00`. The JSON encoding has no byte-order mark or insignificant whitespace. It uses
UTF-8, JSON's lowercase `null`, `true`, and `false` literals, and compact `,` and `:` separators.

The top-level JSON object uses the fixed ten-field order listed above; it is not re-sorted
lexicographically. Before encoding:

- Every string value and every key inside `content` or `metadata` is normalized to Unicode NFC.
- Keys in objects inside `content` or `metadata` are sorted lexicographically by their normalized
  Unicode scalar-value sequences at every nesting level. No locale, UTF-16-unit, or byte-order
  collation is permitted.
- If two original nested keys normalize to the same key, canonicalization rejects the object
  instead of choosing one value.
- A JSON string escapes quotation mark as `\"`, reverse solidus as `\\`, and U+0008, U+0009,
  U+000A, U+000C, and U+000D as `\b`, `\t`, `\n`, `\f`, and `\r`. Other U+0000 through U+001F
  controls use lowercase `\u00xx`. Solidus is never escaped. Every other valid Unicode scalar is
  emitted literally in UTF-8; non-ASCII characters are not converted to `\u` escapes.
- `event_time` and `transaction_time` must be timezone-aware. They are converted to UTC and
  rendered as `YYYY-MM-DDTHH:MM:SS.ffffffZ`, always with six fractional digits. A timezone-aware
  boundary value whose conversion would fall outside Python's supported UTC datetime range fails
  with a stable event-validation error. Numeric fields are zero-padded directly; locale- or
  platform-dependent `strftime` output is not part of the codec.
- Version 1 accepts only JSON null, booleans, strings, safe integers, lists, and string-keyed
  objects, recursively. Booleans are not treated as integers.
- Safe integers range from `-(2^53 - 1)` through `+(2^53 - 1)`, inclusive.
- All floating-point values are rejected, including finite values, infinities, and NaNs. Schemas
  that need decimal quantities encode them as validated strings.
- Invalid Unicode scalar sequences and non-string object keys are rejected.

These rules apply to `content` and `metadata` as well as the scalar envelope fields. A canonical
JSON implementation must be tested against a checked-in golden byte vector; equivalent but
differently formatted JSON is not acceptable.

### Hash chain

The genesis predecessor is exactly 32 zero bytes and is stored and exposed as 64 lowercase `0`
hexadecimal characters. For every other predecessor, the ledger accepts only a lowercase,
64-character hexadecimal string and decodes it to exactly 32 raw bytes. Malformed predecessors
are rejected.

The event hash is:

```text
SHA256(canonical_event_bytes || raw_32_byte_previous_hash)
```

Stored and exposed event hashes are lowercase 64-character hexadecimal strings. Verification
recomputes canonical bytes and hashes, checks predecessor continuity and position continuity, and
checks the declared chain scope.

### Scope, epochs, and idempotency

A first-slice ledger instance takes an explicit, immutable epoch ID; its default is `epoch-1`.
Event rows and chain heads are scoped to `(namespace, epoch_id)`. Each exact namespace therefore
has an independent genesis and chain head inside an epoch. The ledger also persists exactly one
active epoch ID for each non-empty namespace. The first append for a namespace registers the
instance's epoch as active inside the append transaction. Every later ordinary append resolves and
checks that persisted active epoch inside the same write transaction; an instance targeting any
other epoch fails with the dedicated `EpochConflictError` before idempotency, head, or event rows
are changed.
This also prevents an old-epoch idempotent retry from bypassing an epoch transition. Historical
epochs are never writable through ordinary append. The first-slice `get`, `replay`, and `verify`
operations also resolve the persisted active epoch and reject a ledger instance that requests a
different one. A future forensic interface may read an explicitly authorized historical epoch, but
it must be separate from these ordinary operations. Epoch rotation, active-pointer replacement,
historical audit access, and re-chaining are deferred to the authorized deletion workflow in
[ledger-deletion-integrity.md](ledger-deletion-integrity.md).

There is no implicit legacy adoption or genesis reset. Event or head rows without the namespace's
active pointer fail with `LedgerIntegrityError`, as does an active pointer whose event and head rows
have both disappeared. A truly empty namespace with no pointer, events, or head may establish its
first active epoch only inside the first successful append transaction.

Idempotency keys are scoped to the exact namespace across epochs, not merely to one chain epoch.
For `(namespace, idempotency_key)`:

- If no record exists, append the canonical event once in the ledger's current epoch.
- If the same key and the same canonical event bytes already exist, return the original stored
  append without creating another row or projection effect.
- If the same key exists with different canonical event bytes, fail with an idempotency conflict.

Comparisons use canonical event bytes, not caller object identity or non-canonical input text.
Before returning any successful append, the reference ledger verifies the complete existing active
chain and its persisted head inside the same write transaction. A missing row, malformed canonical
event, broken predecessor or hash, position gap, or missing/tampered head fails with
`LedgerIntegrityError`; the attempted append and any active-epoch establishment are rolled back.

### Stable, redacted errors

Public exception types and messages, and any exposed reason codes, are a stable, non-sensitive
interface. Their string form must be selected from a fixed generic allowlist and must not
interpolate event content, metadata, canonical bytes, database paths, SQL text, namespace or epoch
IDs, event or actor IDs, idempotency keys, or hash values. `EpochConflictError` is the dedicated
ordinary-append signal for a non-active epoch; callers must not infer or receive the active epoch
identifier from its message.

The first-slice ledger exposes these stable machine codes on their corresponding exception objects:

| Exception | Public code |
|---|---|
| `EventValidationError` | `EVENT_VALIDATION` |
| `IdempotencyConflictError` | `IDEMPOTENCY_CONFLICT` |
| `DuplicateEventError` | `DUPLICATE_EVENT` |
| `LedgerIntegrityError` | `LEDGER_INTEGRITY` |
| `EventNotFoundError` | `EVENT_NOT_FOUND` |
| `EpochConflictError` | `EPOCH_CONFLICT` |
| `LedgerUnavailableError` | `LEDGER_UNAVAILABLE` |

Raw failure diagnostics may exist only as structured exception attributes for access-controlled
internal handling. API adapters and default logs must not serialize those attributes. They expose
only the stable public error and an independently generated correlation identifier; privileged
diagnostic logging must apply field-level redaction. Unknown namespace, unauthorized namespace,
and inaccessible epoch responses must remain externally indistinguishable where authorization has
not already established access.

### SQLite runtime floor

The first-slice store requires SQLite `>=3.37.0`, including Python's linked SQLite runtime, because
its schema uses `STRICT` tables. Initialization fails closed on an older runtime. Deployments must
check `sqlite3.sqlite_version`, not only the separately installed `sqlite3` command-line version.

### SQLite schema compatibility

A database with none of the three required ledger objects is treated as fresh and creates exactly
three `STRICT`, rowid-backed tables: `ledger_events`, `ledger_heads`, and `active_epochs`. Unrelated
tables may already exist. Once any required object exists, initialization and every later read or
write transaction validate the exact table definitions: columns, primary keys, default conflict
policies, ascending `BINARY` unique-index semantics, positive-position checks on events and heads,
and the absence of foreign keys and triggers on required tables. Extra columns, checks, unique
indexes, generated columns, partial or altered-collation unique indexes, non-default conflict
policies, schema comments, views in place of required tables, and partial required schemas are
incompatible. Additional non-unique indexes are allowed because they cannot change accepted data
or ledger semantics. Event insertion must affect exactly one row before the chain head advances.

Initialization maps every incompatible or incomplete required schema to the stable, redacted
`LedgerUnavailableError` and does not attempt an automatic migration. Unrelated tables may coexist
in the same database. Any future ledger-schema change requires a separately tested, versioned
migration that verifies the pre-migration schema and preserves canonical bytes, chain scope, and
idempotency invariants; editing the required tables in place is unsupported.

## Versioning rule

Any future change to the domain separator, envelope fields, value domain, Unicode rules,
timestamp representation, JSON encoding, hash construction, chain scope, or idempotency
equivalence requires an explicit codec or schema version and a migration/compatibility decision.
Existing version-1 bytes and hashes never change in place.

## Consequences

- Independent implementations can share golden vectors and produce byte-identical replay inputs.
- Floats and ambiguous Unicode maps fail early rather than creating platform-dependent hashes.
- Idempotent retries remain stable across a deletion epoch transition and cannot silently append a
  second event under a previously used key.
- A persisted active-epoch pointer prevents ordinary append from creating a parallel writable
  chain; epoch rotation is deliberately unavailable to ordinary append code.
- Bounded inputs and redacted errors limit denial-of-service amplification and accidental tenant or
  storage-detail disclosure at the first-slice boundary.
- Exact initialization and per-transaction schema validation prevents a similarly named but weaker
  SQLite schema from silently removing uniqueness, position, or storage-type invariants.
- Tests must cover the exact domain separator, UTC rendering, NFC equivalence and key collisions,
  safe-integer boundaries, every rejected value type, malformed predecessors, hash-chain
  continuity, unsupported versions, every resource-bound edge, stable error redaction,
  per-namespace genesis, active-epoch conflicts, immutable epochs, and both duplicate idempotency
  outcomes.
