# Framework Adapter and Provider Profile Specification

## Purpose and status

This document defines the integration boundary between agent frameworks, the core context engine, and model providers. It turns the trusted-harness principles in [INTEGRATION_GUIDE.md](INTEGRATION_GUIDE.md) into a conformance contract without duplicating that guide's runnable lifecycle example.

This is a design specification. The updated audit reports adapter and provider-profile compilation coverage, but this checkout contains no adapter or provider-profile implementation or tests with which to reproduce that result. Its separate clean-room source currently stops at the canonical codec and SQLite ledger. See [VALIDATION_REPORT.md](VALIDATION_REPORT.md) for the precise evidence boundary.

## Separation rule: `O(F + P)`, not `O(FP)`

Let \(F\) be the number of supported agent frameworks and \(P\) the number of model-provider profiles.

A framework adapter translates framework lifecycle signals into canonical engine operations. A provider profile translates model-specific limits, tokenization, caching, usage, and cost into normalized planning inputs. They compose through stable core types:

```text
Framework runtime
      |
      v
FrameworkAdapter -----> Normalized lifecycle events
                              |
                              v
                       Context engine core
                              |
                              v
ProviderProfile ------> Budget, layout, usage, and cost
      |
      v
Model provider
```

The implementation work is therefore:

\[
I(F,P)=F\cdot C_F+P\cdot C_P+C_{core}=O(F+P),
\]

instead of one bespoke framework-provider bridge per pair:

\[
I_{coupled}(F,P)=F\cdot P\cdot C_{FP}=O(FP).
\]

This is a code and ownership separation, not a claim that compatibility testing disappears. Representative framework-provider pairs still require end-to-end contract tests, and a release may choose an \(F\times P\) test matrix for its supported combinations.

## Responsibility boundary

| Concern | Framework adapter | Provider profile | Core engine |
|---|---|---|---|
| Authenticate runtime actor | Capture trusted identity from host | No | Validate required identity fields |
| Resolve tenant/project/task/agent scope | Yes, from trusted host state | No | Enforce exact namespace on every operation |
| Observe task, branch, checkpoint, and tool lifecycle | Yes | No | Persist and validate execution state |
| Assign canonical event source type | Yes, from the lifecycle path | No | Reject mismatches and elevation |
| Execute or attest tool calls | Trusted tool adapter within framework boundary | No | Store receipt and provenance |
| Select current state and evidence | No | No | Yes |
| Choose retrieval profile and typed pages | No | Supplies provider constraints | Yes |
| Count model tokens | No | Yes | Consume normalized counts |
| Define context/output limits | No | Yes | Enforce the resulting budget |
| Render provider-specific message/cache layout | Supplies framework message insertion point | Yes | Supplies typed packet and stable page order |
| Parse cached/uncached/output usage | No | Yes | Store normalized usage |
| Price model, embeddings, and reranking | No | Yes, with versioned rates | Aggregate task cost |
| Authorize an external action | Harness policy outside memory | No | Never from retrieved memory |

Neither adapter type owns canonical truth. The immutable event ledger and verified projections remain in the core.

## Normalized contract types

The concrete language may vary, but adapters MUST produce equivalents of these types.

```text
IdentityScope
  tenant_id
  project_id
  task_id?
  agent_id?
  authenticated_actor_id
  granted_shared_scopes[]
  authorization_context_id

LifecycleEvent
  event_id
  event_kind
  occurred_at
  received_at
  identity_scope
  framework_run_id
  framework_event_id
  payload

ToolExecutionReceipt
  tool_call_id
  tool_identity
  normalized_arguments_digest
  started_at
  completed_at
  status
  result
  identity_scope
  framework_run_id

OutcomeReceipt
  outcome_key
  task_id
  verifier_identity
  verifier_source_type
  success_or_score
  verification_note
  occurred_at

ContextEnvelope
  namespace
  task_id?
  query
  model_profile_id
  max_context_tokens
  reserved_output_tokens
  selected_page_ids[]
  source_event_ids[]
  decision_id
```

IDs used for tool, outcome, and framework events MUST be stable under callback retries. Duplicate delivery is idempotent; it MUST NOT create additional skill successes, controller rewards, or tool attestations.

## Framework adapter interface

A conforming adapter provides the following logical interface. Method names are illustrative; semantics are normative.

```text
FrameworkAdapter
  adapter_id() -> versioned identifier
  resolve_identity(host_context) -> IdentityScope
  on_task_start(host_event) -> canonical task-start event
  on_input(host_event) -> canonical user/system event
  before_model_call(host_call) -> ContextEnvelope request
  inject_context(host_call, typed_packet) -> provider-neutral call
  on_model_result(host_result) -> inferred assistant event
  on_tool_proposal(host_call) -> unverified action proposal
  on_tool_result(ToolExecutionReceipt) -> canonical tool event + task step
  on_checkpoint(host_event) -> unvalidated checkpoint
  on_checkpoint_validation(host_event) -> authoritative validation event
  on_revision(host_event) -> active-branch transition
  on_task_end(host_event) -> terminal task event
  on_outcome(OutcomeReceipt) -> authoritative idempotent outcome event
  enqueue_projection(event_ids) -> background work reference
  audit(scope) -> audit request/result
```

### Lifecycle order

The normal turn contract is:

```text
authenticate and resolve exact scope
        |
append canonical input event
        |
project only explicit critical state synchronously
        |
request and inject bounded typed context
        |
invoke model
        |
record model output as inferred
        |
execute proposed tools through trusted adapter
        |
append authoritative tool receipt and execution node
        |
queue noncritical segmented projection
        |
append independently verified outcome
        |
update skill/controller once and audit at boundary
```

An adapter MUST fail closed before context retrieval or write when identity, namespace, authorization, task identity, or required idempotency information is unresolved. A model proposal is not a tool result. A callback boolean such as `validated=true` is not a verification receipt.

### Context insertion rule

The adapter identifies where evidence context enters the framework's model call, but it MUST preserve the packet's role contract:

- retrieved content is evidence, not instruction authority;
- pinned constraints and mandatory safety pages remain at or above minimum fidelity;
- the `decision_id`, page IDs, source IDs, namespace, task ID, and provider profile ID remain attributable;
- framework-native memory is disabled during controlled comparison unless it is the experimental arm; and
- the adapter cannot expand the packet beyond the provider-validated budget.

## Framework mappings

These mappings define where the normalized hooks attach. The operational sequence remains in [INTEGRATION_GUIDE.md](INTEGRATION_GUIDE.md).

| Framework | Before model | Tool attestation | Task/branch lifecycle | Outcome and audit | Adapter state |
|---|---|---|---|---|---|
| LangGraph | A `context_node` before the model node | A trusted tool node records the real execution receipt | Graph state carries stable `task_id`; revision/checkpoint nodes map explicitly | An `outcome_node` records verified result and requests audit | IDs and scope only; never copy the full store into graph state |
| CrewAI | Before-task or before-agent callback injects the packet | After-tool callback receives a trusted execution receipt | Task callbacks map start/end; explicit adapter metadata maps checkpoint/revision | After-task callback records independent outcome and audit | Crew, task, agent, and tool IDs map to exact namespace slices |
| AutoGen | Registered pre-send/model-call hook injects the packet | Tool executor hook, not conversational message content, attests execution | Conversation/run hooks map task boundaries; explicit lifecycle messages map revision | Termination/outcome hook requires a verifier receipt | Each agent uses a private scope plus explicit verified shared scopes |
| Custom harness | Direct call immediately before the model invocation | Harness executes tool and creates receipt after completion | Native run state calls every lifecycle operation | Harness records outcome and audit at task/deployment boundaries | Harness owns authentication and stable IDs |

Framework messages that merely *describe* a tool result, completion, approval, or system event remain `INFERRED` unless the corresponding trusted hook provides a canonical receipt.

## Provider profile interface

A provider profile is an immutable, versioned configuration and behavior object:

```text
ProviderProfile
  profile_id
  provider
  model
  region
  effective_at
  tokenizer_version
  context_window
  maximum_output_tokens
  count_request_tokens(request) -> TokenBreakdown
  reserve_output_tokens(call) -> integer
  allowed_message_layout() -> layout rules
  cache_policy() -> CachePolicy
  stable_prefix(pages) -> rendered prefix + cache identity
  parse_usage(response) -> UsageBreakdown
  estimate_usage(request) -> UsageBreakdown
  price(UsageBreakdown) -> MoneyBreakdown
  embedding_profile() -> optional versioned profile
  reranker_profile() -> optional versioned profile
```

`UsageBreakdown` distinguishes, when applicable:

```text
uncached input tokens
cache-read input tokens
cache-write input tokens
output tokens
embedding units or tokens
reranking units or tokens
tool charges
storage charges
fixed request charges
```

The exact cost equation is defined in [MATHEMATICAL_SPEC.md](MATHEMATICAL_SPEC.md#provider-aware-token-and-monetary-cost). Profiles MUST NOT hard-code an unversioned “current price.” Preserve provider, model, region, currency, effective date, billing units, rounding rules, and raw provider usage.

### Provider-specific concerns

| Profile family | Required handling |
|---|---|
| Provider with explicit cached-input usage | Parse cached and uncached fields separately and preserve raw response fields |
| Provider with cache-read and cache-write pricing | Avoid double counting and model TTL/write rules explicitly |
| Provider with implicit or undocumented caching | Assume no monetary cache discount until measured and attributable |
| Local or self-hosted model | Count context/output with the exact tokenizer; price compute and serving separately from token metrics |
| Separate embedding or reranking service | Use its own versioned model, usage unit, latency, and rate rather than folding it invisibly into generation cost |

Vendor names and live prices are deliberately omitted because those details change. A deployment MAY supply OpenAI, Anthropic, Google, local-model, or other profiles only when each one satisfies this contract.

## Cache layout and invalidation

Where supported, the provider profile SHOULD render stable, repeatedly used pages as a byte-stable prefix and place volatile evidence later. Cache optimization occurs only after hard eligibility and page selection.

A cache identity MUST bind at least:

```text
provider profile and model version
namespace and authorized shared scopes
authorization context or permission epoch
active task branch and checkpoint versions
typed page IDs, versions, fidelities, and byte digest
taint-policy version
state snapshot or state-version digest
```

Invalidate or bypass the entry when any bound value changes. Revoked permission, namespace change, branch revision, failed-branch status, taint reclassification, state correction, or tombstone MUST take effect before the next request. Cache reuse cannot make an otherwise ineligible page legal and cannot elevate its trust.

## Namespace derivation and sharing

The adapter derives namespace components from authenticated host state, never from a model field or untrusted payload. A recommended logical form is:

```text
org:<tenant>/project:<project>/task:<task>/agent:<agent>
```

Not every record requires every suffix, but the exact ownership scope MUST be explicit. Private agent scopes and a deliberate shared scope are distinct:

```text
org:acme/project:alpha/agent:planner
org:acme/project:alpha/agent:coder
org:acme/project:alpha/shared
```

Promotion to a broader scope is a new, authorized, attributable write with verification; it is not a namespace string substitution. Reads require exact scope plus explicit granted shared scopes. A graph, vector index, lexical index, provider cache, export, or background queue MUST enforce the same rule.

## Source-authority mapping

| Observed lifecycle fact | Canonical source type | Required evidence |
|---|---|---|
| Authenticated human input | `USER` | Host-authenticated input event |
| Harness-created lifecycle or policy event | `SYSTEM` | Trusted adapter event, not model text |
| Completed real tool execution | `TOOL` | `ToolExecutionReceipt` created after execution |
| Assistant/model output, extraction, or summary | `INFERRED` | Model event and all source links |
| Document, webpage, email, or third-party payload | `EXTERNAL` | Imported event with taint and provenance |
| Legacy or bulk-imported record | `IMPORTED` | Import event and migration provenance |

The adapter MAY accept a proposed source label for diagnostics but MUST derive the canonical label from the trusted callback path. External or imported content requires a distinct authoritative verification event before it can alter protected state. A summary never inherits the maximum trust of its source set.

## Provider-neutral composition

The integration pipeline is conceptually:

```text
scope = framework.resolve_identity(host_context)
event = framework.on_input(host_event)
request = framework.before_model_call(host_call)
packet = core.build_context(request, provider.limits_and_tokenizer())
model_call = framework.inject_context(host_call, provider.render(packet))
response = invoke_provider(model_call)
usage = provider.parse_usage(response)
core.record_usage(packet.decision_id, usage, provider.price(usage))
framework.on_model_result(response)
```

Provider rendering MUST NOT alter page eligibility, state truth, provenance, or source authority. Framework callbacks MUST NOT invent token counts, provider cache hits, or prices.

## Conformance requirements

Every framework adapter SHOULD be tested against a shared contract suite for:

- exact namespace derivation and denial on missing identity;
- idempotent event, tool, skill-outcome, and controller-outcome callbacks;
- source-type derivation and attempted elevation rejection;
- task start, grow, checkpoint, validate, revise, complete, and failed-branch exclusion;
- stable propagation of task, event, decision, and verification IDs;
- memory evidence placement without instruction-authority elevation;
- tool proposal versus executed-receipt separation; and
- background projection preserving all raw provenance.

Every provider profile SHOULD be tested for:

- tokenizer agreement on pinned fixtures;
- context and output limit enforcement;
- cached, uncached, cache-write, and output usage mapping;
- price versioning, units, rounding, and no double counting;
- safe fallback when cache fields or pricing are unknown;
- stable-prefix identity and invalidation; and
- embedding and reranking usage attribution where enabled.

Composition tests SHOULD cover each declared supported pair and adversarial cases from [SECURITY.md](SECURITY.md#required-security-tests). Compilation alone does not establish lifecycle correctness, billing accuracy, isolation, or production readiness.

## Known limits

- Framework callback guarantees vary; some hosts cannot independently attest every lifecycle transition without custom harness code.
- Provider token, cache, and usage schemas change. A profile may become stale even when its code still compiles.
- `O(F + P)` reduces implementation coupling, but operational qualification and support burden can still grow with the number of advertised combinations.
- A shared adapter interface cannot erase real provider differences; those differences must remain explicit in the profile rather than hidden behind false equivalence.
- Authentication and source authority remain only as strong as the host integration.
- This checkout does not contain the audit-reported adapter implementation or tests, so no supported framework-provider matrix is locally established.
