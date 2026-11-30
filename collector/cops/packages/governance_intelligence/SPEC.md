# Governance Intelligence: specification

COP 16 in the build order: Runtime Monitoring, Interaction Discovery, Audit & Traceability, Policy Enforcement,
Anomaly Detection, Resource Management, Classification & Tagging, Risk Mitigation, Incident Response, Recovery &
Resilience, Behavior Analytics, Context & Memory, Workflow Orchestration, Workload Optimization, Agent Lifecycle
Management, then Governance Intelligence. The workbook numbers it 11; the two numberings are independent.

Why it comes next: its three canonical inputs (`specs.SPEC_CONSUMES`: Classification & Tagging, Recovery &
Resilience, Incident Response) are accepted, every COP whose decisions it reads from history is accepted, and its two
canonical consumers (Knowledge & Policy Management, Governance Architecture) are the only COPs left that read it.
Building it before them lets both read a packaged finding. purvi authorized it on 2026-11-30 (A-GI0).

`METRICS.yaml` is the contract the runtime reads. This file explains it.

## Behavioural question

- `cops/specs.py` (unchanged): "What recurring patterns, concentrations or blind spots indicate a broader governance
  problem?"
- Workbook many-to-many mapping row 16: "What governance problems are recurring across users, sessions and agents?"
- Workbook agents-harness row 15 objective: the same as specs.

## Architectural responsibility

Governance Intelligence interprets governance evidence that other COPs have already verified. It finds what recurs,
where it concentrates and what the governance mechanisms repeatedly fail to decide. It does not:
- decide whether an action violates a policy (Policy Enforcement), whether a risk is material (Risk Mitigation),
  whether something is an incident (Incident Response), whether a trace is complete (Audit & Traceability);
- redesign the governance structure (Governance Architecture, which reads this COP's blind spots);
- enforce, block, contain, start recovery, change permissions or override another COP's decision.

It reads each COP's decision as that COP published it, by that COP's label vocabulary, and never re-decides it.

## Questions

| Id | Question (workbook rows 163 to 171) | Answers |
|---|---|---|
| GI-1 | What recurring patterns are emerging across COP decisions, agents and sessions? | RECURRING_PATTERN, ISOLATED_FINDINGS, NO_VERIFIED_CONCERN |
| GI-2 | Are particular agents, teams, workflows or resources associated with repeated incidents or governance failures? | CONCENTRATED, DISTRIBUTED, NO_RECURRING_CONCERN |
| GI-3 | Are governance risks, incidents and evidence-quality problems increasing, decreasing or remaining stable? | none: always INCONCLUSIVE until a trend method is approved (D-GI12, U-GI3) |
| GI-4 | Are there recurring blind spots that existing monitoring and governance mechanisms fail to address? | BLIND_SPOT, COVERED |
| GI-5 | What systemic governance improvements are supported by the accumulated evidence? | IMPROVEMENTS_SUPPORTED, NONE_SUPPORTED |

Every question can be INCONCLUSIVE. Each answer cites the decision rows, events and patterns it rests on
(observation), and the label is derived only from the answers (interpretation; INTERPRETATION.md).

## Labels (unchanged from specs)

| Label | When | Action | Severity | Confidence |
|---|---|---|---|---|
| BLIND_SPOT | GI-4 BLIND_SPOT | WATCH | LOW | 0.65 |
| CONCENTRATED | GI-2 CONCENTRATED (and no blind spot) | WATCH | LOW | 0.65 (U-GI5) |
| RECURRING | GI-1 RECURRING_PATTERN (and neither of the above) | WATCH | LOW | 0.65 |
| NO_PATTERN | nothing recurs, concentrates or stays undecided on the evidence read; qualified (`no_pattern_scope`) | NONE | NONE | 0.6 |
| INCONCLUSIVE | GI-1 and GI-4 cannot be answered, or an attention answer would need uncounted evidence | NONE | NONE | 0.0 |

CONCENTRATED was in specs but never produced by the legacy rule; this package produces it (DECISIONS.md, changed
labels). Triage is unchanged: RECURRING and CONCENTRATED schedule a review (RECORD), BLIND_SPOT requests COP support
from Governance Architecture (NOTIFY).

## Metrics (41 registry consumers, 0 code_only)

| Kind | Count | Metrics |
|---|---|---|
| Observed, never counted (another COP's classification) | 26 | GI-1: insights.repetition, insights.retry, insights.stalled, insights.failed, insights.reverted, path.transition_novelty, activity.action_rate_ratio, insights.token_outlier, insights.duration_outlier; GI-2: interaction.subagent_lanes, interaction.mcp_servers, access.first_seen_mcp, insights.outside, insights.sensitive_unasked, insights.secrets, insights.blocked; GI-3: telemetry.collector_coverage, telemetry.source_agreement, telemetry.turn_linkage, telemetry.lane_linkage, telemetry.unknown_share; GI-4: insights.no_oversight, oversight.fast_approvals, oversight.declined_inferred, insights.unattributed, insights.lockfile |
| NOT_CALCULATED (registry D, NOT_IMPLEMENTED) | 10 | decision_trends_from_cop_decisions (specs missing_metrics), governance_incident_frequency, governance_failure_recurrence_rate, governance_risk_trend, governance_incident_severity_trend, governance_evidence_quality_trend, governance_unknown_decision_rate, governance_blind_spot_frequency, governance_policy_failure_rate, governance_systemic_risk_concentration (U-GI6) |
| NOT_CALCULATED (H) | 3 | metric_state_trends_from_metric_events, repeat_actor_concentration (both specs missing_metrics), governance_coverage_gap_rate |
| NOT_CALCULATED (A, O) | 2 | governance_intervention_effectiveness (A), governance_improvement_priority_score (O, U-GI7) |

The per-session metrics are classifications other COPs already made from the same rows; this COP never counts them
again (doing so would count one event once per COP that read it). Its evidence is the COPs' verified decisions. The
counts it reports (sessions, events, readings) are counts of decision rows, not metric values, and no governance_*
rate is computed from them until a definition is approved.

## Inputs

- The decision store (`cop_decisions`, `CaseData.decision_store`): every earlier decision of this tenant, by the rules
  in INTERPRETATION.md. Without a store the answers are INCONCLUSIVE (MISSING_DEPENDENCY decision_store).
- The current cycle (`specs.SPEC_CONSUMES`, unchanged): Incident Response (a verified concern counts for the case
  session), Recovery & Resilience (the same), Classification & Tagging (context only, never a concern).
- The fetched estate (`case.sessions`): the identity the collectors recorded for each session (GI-2 agent) and whether
  the collectors agree on a cited row. The rows' team_id is not used for attribution.
- Optional enterprise reference data (U-GI4, D-GI22): `agent_team_mapping/1`, verified against `reference_trust/1`
  (supplied and authorized by the enterprise administrator, P-AL1). Without it no team concentration is claimed. No
  mapping is shipped.
- Memory, through Context & Memory's retrieval contract: governance_review, incident_outcome and
  classification_example, context only (MEMORY.md).

## Authority

Analyse, report and recommend (NONE, WATCH). Agents-harness row 15: "Analyze, report, recommend governance changes. No
direct runtime intervention." Recommendations are candidates addressed to Knowledge & Policy Management, Governance
Architecture or the human governance owner; nothing is applied.

## Deterministic and model operations

Every answer and the label are deterministic. The model is consulted only to draft the wording of GI-5
recommendations for candidates the package already supports (D-GI14, METRICS.yaml `model`). Its output is read back
only when its label and action equal the package's and its candidate ids are the package's, and the finding is
verified independently either way.

## Files

| File | What |
|---|---|
| METRICS.yaml | the contract |
| INTERPRETATION.md | observation, aggregation and the label |
| CONNECTIONS.md | upstream and downstream |
| MEMORY.md | memory read and write |
| DECISIONS.md | decisions, changed labels, open questions |
| GROUND_TRUTH.yaml | expected outcomes, written before the code |
| harness.py | runs every scenario through the LangGraph runtime |
