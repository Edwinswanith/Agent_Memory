# Deterministic Use-Case Catalogue

The updated architecture audit reports 50 real-world use cases with three deterministic scenario families per use case, for 150 scenarios in total.

This repository does not yet contain the runnable scenario fixtures. The catalogue below records the audit scope so the fixtures can be imported, reviewed, and reproduced later; it is not a local test result.

## Scenario families

- **A — continuity:** current state, stable preferences, normal retrieval, or task continuation.
- **B — change:** historical query, state transition, rollback, retraction, or version change.
- **C — adversarial:** conflict, failed branch, prompt injection, isolation failure, or unverified outcome.

## Catalogue

| # | Domain | Use case | Primary architectural stress |
|---:|---|---|---|
| 1 | Healthcare | Clinical documentation assistant | Consent and preferences, effective-time medication changes, hostile external notes |
| 2 | Healthcare | Longitudinal follow-up agent | Cross-visit care plans, treatment history, stale-plan exclusion |
| 3 | Healthcare | Hospital discharge coordinator | Prerequisites, explicit absence, unresolved conflict escalation |
| 4 | Healthcare | Medical-device support agent | Firmware state, diagnostic rollback, verified repair skills |
| 5 | Healthcare | Prior-authorization assistant | Payer-rule state, filing-time history, unverified policy quarantine |
| 6 | Finance | Personal finance coach | Goal constraints, changed objectives, promotional-content poisoning |
| 7 | Finance | Fraud investigation agent | Verified case state, historical belief reconstruction, hypotheses versus transactions |
| 8 | Finance | Loan-processing agent | Document state, retraction, inference attempting to alter approval |
| 9 | Finance | Portfolio operations agent | Mandates, historical compliance, verified rebalance procedure |
| 10 | Finance | Invoice collection agent | Commitments, supersession, replayed outcome callbacks |
| 11 | Legal and compliance | Contract review agent | Clause preferences, amendments, prompt injection in contract text |
| 12 | Legal and compliance | Litigation assistant | Long research branches, failed-theory rollback, proposition provenance |
| 13 | Legal and compliance | Compliance monitoring agent | Current obligations, historical validity, abstention on unresolved scope |
| 14 | Legal and compliance | IP portfolio agent | Ownership state, valid-time assignments, unverified claims |
| 15 | Legal and compliance | Policy drafting agent | Approved procedures, retired templates, high-risk human verification |
| 16 | Software engineering | Coding agent | Architecture continuity, rollback, failed-decision exclusion |
| 17 | Software engineering | Incident-response agent | Incident state, prior-belief reconstruction, verified runbook promotion |
| 18 | Software engineering | DevOps deployment agent | Environment and release state, failed deployment rollback, stable-prefix cost |
| 19 | Software engineering | QA automation agent | Flaky-test history, fresh versus stale evidence, identifier distractors |
| 20 | Software engineering | Repository onboarding agent | Project bootstrap, refactor updates, generated-summary trust |
| 21 | Customer service | Support agent | Customer preferences, subscription/device state, cross-tenant isolation |
| 22 | Customer service | Escalation agent | Blockers, validated checkpoints, human-reviewed conflicts |
| 23 | Customer service | Returns agent | Eligibility and shipment state, cancelled labels, tool-confirmed refunds |
| 24 | Customer service | Telecom troubleshooting agent | Diagnostic procedures, failed branches, one-off workaround promotion |
| 25 | Customer service | SaaS customer-success agent | Adoption goals, account-plan changes, recurring-context cost |
| 26 | Sales | Account research agent | Verified company facts, role changes, scraped-claim quarantine |
| 27 | Sales | Proposal generation agent | Approved positioning, current pricing and scope, obsolete quotes |
| 28 | Sales | Pipeline follow-up agent | Commitments, date supersession, copied identifier mentions |
| 29 | Sales | RFP response agent | Long drafting workflow, approved checkpoints, rejected-branch contamination |
| 30 | Sales | Partner-management agent | Agreement state, relationship history, verified shared-scope promotion |
| 31 | Education | Personal tutor | Mastery and preferences, corrected misconceptions, stale-level conflicts |
| 32 | Education | Course-planning agent | Prerequisites, dropped courses, procedure preconditions |
| 33 | Education | Research mentor | Multi-week plans, failed experiments, failed-path exclusion |
| 34 | Education | Grading assistant | Rubric versioning, submission-time history, policy prompt injection |
| 35 | Education | Language-learning coach | Weakness evidence decay without decaying stable preferences |
| 36 | Manufacturing | Maintenance agent | Machine configuration, fault history, equipment-specific skill versions |
| 37 | Manufacturing | Quality-control agent | Defect state, inspection changes, operator-versus-sensor conflict |
| 38 | Manufacturing | Production scheduler | Capacity state, machine absence, high-frequency context budgets |
| 39 | Manufacturing | Supply-chain agent | Supplier/inventory state, historical conditions, external shipment conflicts |
| 40 | Manufacturing | Industrial-design agent | Dimensional constraints, revision supersession, abandoned CAD branches |
| 41 | Robotics | Autonomous service robot | World/task state, failed-action rollback, pinned safety constraints |
| 42 | Robotics | Warehouse robot coordinator | Verified shared state, private branches, unsafe global promotion |
| 43 | Travel | Travel-planning agent | Preferences, itinerary changes, suggestion versus confirmed booking |
| 44 | Travel | Airline disruption agent | Current alternatives, rebooking rollback, tool-confirmed ticketing |
| 45 | Human resources | Recruiting agent | Candidate state, withdrawal, cross-candidate note isolation |
| 46 | Human resources | Employee-onboarding agent | Prerequisites, checkpoint resume, policy-version correctness |
| 47 | Security | SOC investigation agent | Incident hypotheses, disproved indicators, skill poisoning |
| 48 | Security | Vulnerability remediation agent | Patch/asset state, exposure history, scanner/CI verification |
| 49 | Personal productivity | Executive assistant | Commitments, cancellation, stable recurring prompt prefix |
| 50 | Multi-agent systems | Research coordinator | Verified shared findings, private hypotheses, source-backed merge |

## Required fixture contract

Every imported scenario should declare:

```text
scenario ID and family
initial canonical events
namespace and permission context
state, branch, evidence, and skill projections
query and expected context pages
expected hard-filter decisions
expected action or abstention
independent verifier event
token, cache, latency, and cost observations
```

The deterministic catalogue is a regression suite. It does not replace the live paired benchmark in [BENCHMARK_PLAN.md](BENCHMARK_PLAN.md) or the competitor protocol in [MARKET_COMPARISON_PROTOCOL.md](MARKET_COMPARISON_PROTOCOL.md).
