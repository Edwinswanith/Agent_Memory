# Mathematical Specification

## Status and scope

This document is the normative mathematical contract for the hardened Agent Context Operating Layer. It formalizes the objective, invariants, state visibility, retrieval, context selection, provider cost, skill reliability, and adaptive controller described in [README.md](README.md) and [ARCHITECTURE_REVIEW.md](ARCHITECTURE_REVIEW.md).

The formulas specify intended behavior beyond the clean-room canonical-codec and SQLite-ledger slice currently implemented here. They are not a claim that this checkout implements or locally verifies the broader context engine. [VALIDATION_REPORT.md](VALIDATION_REPORT.md) records 48 package tests and 150 separate deterministic scenarios as **audit-reported** results from an external release; the source package and fixtures required to reproduce them are not present here.

The key words **MUST**, **MUST NOT**, **SHOULD**, and **MAY** are normative.

## Notation

| Symbol | Meaning |
|---|---|
| \(n\) | Exact namespace resolved by the trusted harness |
| \(q\) | Current context request |
| \(E_i\) | Canonical event at ledger position \(i\) |
| \(k\) | Exact state `fact_key` |
| \(v\) | Valid-time query instant: when a fact is true in the modeled world |
| \(\tau\) | Transaction-time query instant: when the system knew the fact |
| \(d\) | An admissible evidence candidate |
| \(p\) | A typed logical context page |
| \(r\) | One representation or fidelity of a page |
| \(B\) | Maximum input-token budget assigned to memory context |
| \(a\) | A retrieval profile available to the controller |
| \(Y\) | Independently verified task outcome |

Intervals are half-open: \([a,b)\). An omitted upper bound means \(+\infty\).

## Objective and hard invariants

For an eligible policy \(\pi\), the product objective is verified task value after cost, latency, and risk:

\[
\max_{\pi \in \Pi_{\mathrm{safe}}}
\mathbb{E}\left[
w_s S + w_q Q_o + w_a A
- \lambda_m C_{money}
- \lambda_t C_{tokens}
- \lambda_l L
- \lambda_r R
\right]
\]

where:

- \(S\) is verified task success;
- \(Q_o\) is independently scored output quality;
- \(A\) is correct abstention when the premise or authority is insufficient;
- \(C_{money}\), \(C_{tokens}\), and \(L\) are monetary cost, token use, and latency;
- \(R\) is residual safety risk after hard controls; and
- weights and normalization are fixed before evaluation.

This soft objective is subordinate to hard feasibility. A candidate policy is in \(\Pi_{\mathrm{safe}}\) only if all of the following hold:

\[
\begin{aligned}
\mathrm{namespace\_leakage} &= 0 \\
\mathrm{pinned\_constraint\_loss} &= 0 \\
\mathrm{unverified\_skill\_activation} &= 0 \\
\mathrm{failed\_branch\_reentry} &= 0 \\
T_{context} &\le B \\
\mathrm{current\_state\_source} &= \mathrm{accepted\ exact\ state} \\
\mathrm{memory\_authorized\_external\_actions} &= 0.
\end{aligned}
\]

No learned score, retrieval score, cache saving, or expected reward MAY relax these invariants. The preferred economic metric is

\[
\mathrm{cost\ per\ success}=
\frac{\sum_i C_{money,i}}{\sum_i \mathbf{1}[Y_i=\mathrm{success}]},
\]

reported together with total attempts and successes. It is undefined, and operationally treated as unbounded, if there are no successes.

## Canonical event ledger

### Canonical encoding

Let \(\operatorname{canon}(E_i)\) be a versioned, deterministic byte encoding of all immutable event fields except `previous_hash` and `event_hash`:

```text
schema_version, id, namespace, event_type, actor_id, content,
source_type, event_time, transaction_time, metadata
```

The encoding MUST define field order, Unicode normalization, timestamp precision and timezone, numeric representation, null handling, and map-key ordering. Ambiguous string concatenation is forbidden; use a canonical serialization or length-prefixed fields.

With a fixed genesis value \(h_0\), the chain is:

\[
\begin{aligned}
p_i &= h_{i-1}, \\
h_i &= \operatorname{SHA256}(\operatorname{CanonicalSerialize}(E_i) \parallel h_{i-1}),
\end{aligned}
\]

where `CanonicalSerialize` is the versioned encoding defined above and includes a domain/schema discriminator. The stored values MUST satisfy `previous_hash = p_i` and `event_hash = h_i`. Concurrent appends MUST serialize selection and update of the chain head.

Verification recomputes every \(h_i\), checks the predecessor relation, and checks the declared chain scope. The scope, such as global ledger or namespace shard, MUST be explicit and immutable for that chain.

The chain detects discontinuity under the assumed storage boundary. It does not prevent a privileged attacker from rewriting the database and recomputing all later hashes. Stronger assurance requires signed or externally anchored chain heads; see [SECURITY.md](SECURITY.md#event-integrity). A policy-required hard deletion MUST close the affected chain epoch and follow the documented deletion-integrity protocol; a re-chained surviving set is a new epoch and MUST NOT be represented as the unchanged original chain.

## Bi-temporal state visibility

A state version \(z\) contains:

\[
z=(n,k,c,v_f,v_t,\tau_f,\tau_t,trust,authority,confidence,P,status),
\]

where \(c\) is a canonical value or the tombstone \(\bot\), \([v_f,v_t)\) is the valid-time interval, \([\tau_f,\tau_t)\) is the transaction-time interval, and \(P\) is non-empty provenance. Trust records source class, authority records the fact-key-specific permission level, and confidence is diagnostic; confidence never overrides authority or verification.

It is visible for a query `(namespace=n, fact_key=k, valid_at=v, known_at=τ)` exactly when:

\[
\operatorname{visible}(z;v,\tau) \iff
z.n=n \land z.k=k
\land z.v_f \le v < z.v_t
\land z.\tau_f \le \tau < z.\tau_t
\land z.status=\mathrm{accepted}.
\]

At most one accepted non-conflicting version MAY be visible for a given \((n,k,v,\tau)\). A correction closes the previous transaction-time interval and inserts a new belief; it MUST NOT rewrite what the system knew at an earlier \(\tau\). A world-state transition closes the previous valid-time interval and creates the next valid version.

The result domain is three-valued:

\[
\operatorname{state}(n,k,v,\tau)=
\begin{cases}
\mathrm{VALUE}(c), & \text{if one visible version has }c\ne\bot,\\
\mathrm{KNOWN\_ABSENT}, & \text{if one visible version has }c=\bot,\\
\mathrm{UNKNOWN}, & \text{if no accepted version is visible.}
\end{cases}
\]

`KNOWN_ABSENT` MUST NOT be collapsed into `UNKNOWN`. Historical mode without a resolved valid-time instant MUST abstain instead of silently injecting current state.

## Canonical values and source authority

Every mutable fact key \(k\) has a versioned canonicalizer \(N_k\). State equality is:

\[
c_1 \equiv_k c_2 \iff N_k(c_1)=N_k(c_2).
\]

Embedding or text similarity MUST NOT determine state equality, transition, or current truth. Canonicalizers SHOULD be schema-aware and preserve the original asserted representation for audit.

Authority is a fact-key-specific policy, not a universal total ordering. Let

\[
A_k(e,\,actor,\,verification) \in \mathcal{L}_k
\]

return an authority level in the configured partial order \(\mathcal{L}_k\). An assertion is admissible for state transition only if:

1. its source event exists in the same namespace;
2. its declared source type equals the canonical event's source type;
3. the authenticated actor is permitted to assert \(k\);
4. external or imported content has a distinct trusted verification event when policy requires one; and
5. the transition verifier accepts coverage, preservation, faithfulness, temporal consistency, and authority.

A lower-authority claim MUST NOT silently supersede stronger accepted state. A conflicting claim that cannot be resolved is stored as a quarantined candidate while the accepted value remains unchanged. Model-generated extraction and summaries are `INFERRED`; they do not inherit `TOOL`, `SYSTEM`, or `USER` authority from their inputs.

## Active execution path

A task is a rooted directed tree \(T=(V,E,r)\). Every non-root node has exactly one parent. At most one leaf \(\ell_a\) is active for a task. The active path is the unique root-to-leaf path:

\[
P_a(T)=\operatorname{path}(r,\ell_a).
\]

The execution contribution to context is:

\[
C_{exec}=\operatorname{validated\_checkpoints}(P_a)
\cup \operatorname{recent\_raw\_suffix}(P_a).
\]

A checkpoint may replace an older raw prefix only after a separate authoritative validation event. `Revise` selects a prior node, marks the abandoned suffix inactive or failed, and creates a new child branch. Nodes outside \(P_a\), including failed descendants, MUST be removed from every active candidate corpus before semantic, lexical, entity, temporal, graph, raw-event, evidence, reranking, or cache processing.

This is stronger than filtering only the rendered task snapshot: a failed branch has zero eligibility, regardless of its retrieval relevance.

## Evidence admission and hard filtering

An evidence record \(d\) enters a retrieval candidate set only if all admission predicates are true:

\[
\operatorname{eligible}(d,q)=
N(d,q)\land P(d,q)\land B(d,q)\land T(d,q)\land V(d),
\]

where:

- \(N\): exact namespace and allowed shared-scope match;
- \(P\): authenticated read permission;
- \(B\): active-branch eligibility or branch-independent evidence classification;
- \(T\): taint and policy eligibility for this request; and
- \(V\): valid source-event provenance with matching source type.

The admissible corpus is \(D_q=\{d:\operatorname{eligible}(d,q)\}\). Every retrieval channel MUST rank only members of \(D_q\). Post-ranking removal is insufficient because an ineligible item may already have influenced ranks, reranking, caching, or summaries.

Generated segment summaries require their own `INFERRED` event and MUST retain links to all raw contributing source events. Retrieved evidence is data, not instruction authority, and cannot by itself change permissions, activate a skill, or authorize a tool action.

## Retrieval, fusion, quality, and diversity

### Channel rankings

Eligible evidence may be ranked independently by semantic, lexical, entity, and temporal channels, plus an optional bounded cross-encoder. Stable state bypasses this pipeline.

For channel \(c\), let \(r_c(d)\) be the one-based rank of \(d\); absent candidates contribute zero. Weighted reciprocal-rank fusion is:

\[
F(d\mid q)=\sum_{c\in\mathcal{C}}
\frac{w_c\,\mathbf{1}[d\in R_c(q)]}{K+r_c(d)},
\qquad w_c\ge0,\ K>0.
\]

Normalize within the eligible candidate set:

\[
\widetilde F(d\mid q)=
\begin{cases}
F(d\mid q)/\max_{x\in D_q}F(x\mid q), & \max F>0,\\
0, & \text{otherwise.}
\end{cases}
\]

### Quality factors

Each quality factor \(g_j(d,q)\) lies in \([0,1]\). Required factors include fused relevance, bounded reranker relevance when enabled, provenance quality, source/evidence-type suitability, predicate alignment, and type-conditioned temporal fitness. Exact-identifier requests also include an assertion-versus-mention factor: verbatim occurrence alone is insufficient; predicate context, evidence type, quotation or repetition signals, and source authority determine whether the item asserts the requested fact.

For perishable evidence with configured half-life \(H_t>0\):

\[
g_{time}(d)=2^{-\max(0,\Delta t)/H_t}.
\]

For stable evidence types, \(g_{time}=1\). State never decays through this equation.

The multiplicative quality score is the weighted geometric mean:

\[
Q(d\mid q)=
\exp\left(
\frac{\sum_j \gamma_j\log(\max(\epsilon,g_j(d,q)))}
{\sum_j\gamma_j}
\right),
\qquad \gamma_j\ge0,\ \epsilon>0.
\]

Hard failures are filtered before this calculation rather than softened with \(\epsilon\). Weights, factor definitions, reranker bounds, and identifier-distractor penalties MUST be versioned and frozen before test evaluation. \(Q\) is a ranking utility, not a probability of truth.

### MMR selection

After fusion and quality scoring, diversity is selected iteratively. Given already selected set \(S\):

\[
d^*=\arg\max_{d\in D_q\setminus S}
\left[
\lambda Q(d\mid q)
-(1-\lambda)\max_{s\in S}\operatorname{sim}(d,s)
\right],\quad 0\le\lambda\le1.
\]

For \(S=\varnothing\), the redundancy term is zero. MMR MUST NOT reintroduce an item removed by a hard filter. Contradictory admissible evidence SHOULD remain visible through an explicit conflict page rather than being hidden as redundancy.

## Exact typed-page optimizer

### Page representations

Each logical page \(p\) has a finite set of representations

\[
R_p\subseteq\{\mathrm{none},\mathrm{pointer},\mathrm{structured},\mathrm{compressed},\mathrm{full}\}.
\]

For choice \((p,r)\), define integer token cost \(t_{pr}\), utility \(u_{pr}\), monetary estimate \(m_{pr}\), latency estimate \(l_{pr}\), risk class, cache class, and fidelity order \(f(r)\). `pointer` is inadmissible unless the receiving agent has an authorized resolver tool.

Hard namespace, permission, branch, taint, risk, and resolver checks first remove illegal representations. Pinned pages set a minimum fidelity \(\underline f_p\). Mandatory safety categories may require coverage by one or more pages.

### Multiple-choice knapsack program

Let \(x_{pr}\in\{0,1\}\) indicate the selected representation. The normative core is:

\[
\max_x \sum_p\sum_{r\in R_p}u_{pr}x_{pr}
\]

subject to:

\[
\begin{aligned}
\sum_{r\in R_p}x_{pr}&=1 &&\forall p,\\
\sum_p\sum_r t_{pr}x_{pr}&\le B,\\
x_{pr}&=0 &&\forall f(r)<\underline f_p,\\
\sum_{p\in C_j}\sum_{r:f(r)\ge f_j}x_{pr}&\ge1 &&\forall\text{ mandatory category }j.
\end{aligned}
\]

`none` is the explicit zero-cost choice for an optional page. If the minimum legal representations exceed \(B\), the assembler MUST raise `ContextBudgetError`; it MUST NOT drop a pinned constraint. Pre-registered monetary or latency ceilings MAY be added as linear constraints \(\sum m_{pr}x_{pr}\le M\) and \(\sum l_{pr}x_{pr}\le L_{max}\), yielding a multidimensional multiple-choice knapsack.

For a single integer token budget and no cross-page coverage constraints, exact dynamic programming uses:

\[
DP[i,b]=\max_{r\in R_{p_i}:t_{p_i r}\le b}
\left(DP[i-1,b-t_{p_i r}]+u_{p_i r}\right).
\]

Invalid choices have value \(-\infty\); backpointers recover one fidelity per page. Exact ILP, branch-and-bound, or multidimensional DP MAY be used for additional resource constraints. Deterministic ties resolve by: higher utility, then stronger mandatory fidelity, then lower tokens, lower money, lower latency, and finally stable `(page_id, representation_id)` order.

When mandatory categories span multiple pages, let \(m_{pr}\) be the bitmask of categories covered by representation \((p,r)\), and let \(M_*\) be the required mask. The exact recurrence must retain coverage state:

\[
DP[i,b+t_{p_i r},M\cup m_{p_i r}]
=\max\left(
DP[i,b+t_{p_i r},M\cup m_{p_i r}],
DP[i-1,b,M]+u_{p_i r}
\right).
\]

The final state is legal only when its mask covers \(M_*\). For \(m\) mandatory categories, this requires approximately \(O(nFB2^m)\) time. If \(m\), the monetary constraints, or latency constraints make that state space impractical, use an exact ILP or branch-and-bound solver. The one-budget \(O(nFB)\) recurrence MUST NOT be described as exact for a problem that still has unsatisfied cross-page coverage constraints.

If there are \(n\) pages, at most \(F\) legal fidelities per page, and integer budget \(B\), the no-coverage one-budget dynamic program runs in \(O(nFB)\) time and \(O(B)\) value memory, plus backpointer storage needed to recover the chosen representations.

An implementation MUST record the candidate set, costs, utilities, constraints, solver, and optimal selection. Token bucketing, greedy selection, early termination, or other approximation MUST be labeled as approximate and MUST NOT be reported as exact. Bounded reference cases SHOULD be compared with exhaustive enumeration.

## Provider-aware token and monetary cost

Token eligibility and billing are different calculations: provider-cached tokens still consume context-window capacity even when their price is lower.

A versioned provider profile \(P\) defines the tokenizer, context and output limits, cache semantics, billing units and rounding, currency, region, effective date, and price vector. For one task, let the provider-reported or deterministically estimated usage vector be:

\[
\mathbf{u}=(I_u,I_{cr},I_{cw},O,E,R,T,S),
\]

where the components are uncached input, cache-read input, cache-write input when separately billed, output, embedding, reranking, tool, and storage usage. Then:

\[
C_{money}(P,\mathbf{u})=
\sum_j \operatorname{round}_P(u_j)\,\rho_{P,j}+C_{fixed,P}.
\]

Rates \(\rho_{P,j}\) are stored in the provider's declared billing units; the profile performs any per-million-token conversion. If cache writes are included in uncached input under a provider's contract, the components MUST be mapped accordingly rather than double counted.

The memory-context token constraint uses

\[
T_{context}=I_u^{memory}+I_{cr}^{memory}+I_{cw,window}^{memory}\le B,
\]

according to the provider's context accounting. Stable, authorized pages MAY be ordered as a byte-stable prefix to improve cache reuse. Cache identity MUST include namespace, permissions, active branch, taint policy, page versions, provider profile, and model. A cache hit changes cost and latency only; it cannot change eligibility or authority.

When provider usage is available, preserve raw usage and reconcile estimates to it. Unknown cache semantics receive no assumed discount. Historical benchmark results MUST retain token counts and the pricing-profile version so later price changes do not rewrite the result.

## Bayesian skill verification

For skill key and version \((s,v)\), count only distinct, authoritative, idempotent verification runs. Let \(y_i\in\{0,1\}\) denote verified success or failure. With a pre-registered Beta prior:

\[
\theta_{sv}\sim\operatorname{Beta}(\alpha_0,\beta_0),
\qquad
\theta_{sv}\mid y_{1:n}\sim
\operatorname{Beta}(\alpha_0+S,\beta_0+F),
\]

where \(S=\sum_i y_i\) and \(F=n-S\). Replayed `verification_key` values contribute zero additional evidence.

For low-risk automatic activation, all lifecycle and evidence requirements must pass and:

\[
n\ge n_{min}(risk),\qquad
\Pr(\theta_{sv}\ge\theta_{min}(risk)\mid data)\ge1-\delta(risk).
\]

Equivalently, the one-sided posterior lower credible bound must exceed \(\theta_{min}\). Higher-risk skills require larger evidence thresholds, stronger independent verifiers, and where applicable human approval, dry runs, rollback tests, and version pinning. Bayesian reliability never overrides taint, precondition, authorization, or safety gates. A new version starts with its own evidence unless an explicit, justified compatibility policy says otherwise; activating it retires the older active version.

The Bernoulli model assumes comparable, sufficiently independent verification runs. Correlated repeated runs, changing environments, and grader error violate that assumption and require clustered or hierarchical analysis rather than inflated counts.

## Adaptive contextual UCB

The controller chooses among eligible retrieval profiles such as `no_memory`, `state_only`, `lean`, `procedure_first`, `deep`, and `re_retrieve`. It does not choose whether hard invariants apply.

For each arm \(a\), contextual features \(x_t\in\mathbb{R}^d\), regularization \(\lambda>0\), and authoritative bounded reward \(r_t\), maintain:

\[
A_a=\lambda I+\sum_{t:a_t=a}x_tx_t^\top,
\qquad
b_a=\sum_{t:a_t=a}r_tx_t,
\qquad
\hat\theta_a=A_a^{-1}b_a.
\]

The LinUCB score is:

\[
UCB_a(x)=x^\top\hat\theta_a+\alpha
\sqrt{x^\top A_a^{-1}x}.
\]

Reward is a pre-registered, clipped form of the product objective, for example verified success and quality minus normalized money, tokens, latency, and eligible safety penalties. Only an event-backed `USER`, `TOOL`, or `SYSTEM` outcome with a unique outcome key may update \(A_a\) and \(b_a\). Policy state is namespace-scoped unless an explicitly authorized shared scope is configured.

Exploration is disabled by default. Before enough clean outcomes exist, deterministic routing is used. High-risk contexts may restrict the eligible arm set or set \(\alpha=0\). Benchmark arm J is trained only on its training split and frozen with exploration disabled on the held-out test split; it cannot learn from evaluation outcomes. Deterministic arm I remains the product gate even if adaptive arm J performs better.

## Assumptions and limitations

- Event hashes provide tamper evidence under a declared storage boundary, not prevention against a privileged rewrite.
- Bi-temporal correctness depends on accurate valid-time input, transaction ordering, and explicit correction semantics.
- Source authority is only as trustworthy as authentication, tool execution, and adapter boundaries.
- Canonicalizers and fact-key ownership policies are domain configuration and can themselves be wrong.
- Retrieval scores, reranker outputs, and Bayesian posteriors are not proof of factual truth or operational safety.
- Failed-branch and exact-identifier filters require adversarial evaluation across every retrieval and cache path.
- The exact page optimizer is exact only for the declared candidates, token counts, utilities, and constraints. Bad estimates can still produce a bad packet.
- Provider tokenizers, prices, cache rules, regions, and billing fields change. Profiles must be versioned and checked against raw provider usage and invoices.
- The skill model's independent Bernoulli assumption is often optimistic for repeated runs in one environment.
- Contextual UCB assumes sufficiently stable rewards and honest feedback. Sparse, delayed, censored, or non-stationary outcomes can produce misleading policies.
- Structural and deterministic tests do not establish market superiority or real-agent improvement. Use the paired protocol in [MARKET_COMPARISON_PROTOCOL.md](MARKET_COMPARISON_PROTOCOL.md) and the task strata in [BENCHMARK_PLAN.md](BENCHMARK_PLAN.md).
