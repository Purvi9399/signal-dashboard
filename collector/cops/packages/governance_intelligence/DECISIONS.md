# Governance Intelligence: decisions

Proposed on 2026-11-30 for purvi's review. Nothing here changes another COP's label names, behavioural question,
metric_keys, thresholds, ground truth, verifiers, authority or memory policy, or a shared metric calculation
(`signal_metrics` is unchanged; the central deduplication question U-BA1 stays separate). The shared changes are:
- the new question tool (`tools.assess_governance_questions`), last in
  `DETERMINISTIC_TOOLS["governance_intelligence"]`;
- this package's place in `evidence_assessment.PACKAGED`;
- the package's answers applied in `rules.governance_intelligence` (`_gi_questions`), with the legacy reading kept as
  the computational baseline (`cop_specific.legacy_reading`);
- the VS-01 evidence profile for this COP (`support._governance`) with an independent verifier
  (`runtime/gi_verifier.py`);
- the read-back of the model's drafting (`graph.INTERPRETED["governance_intelligence"]`) and the second independent
  check of the package's own finding when a model conclusion is rejected, which Incident Response already has for its
  containment plan; the step is generalized to name this COP's drafting key (D-GI14);
- `profiles.GovIntelDetail` gains `recommendations` (the drafting's only output) and the Governance Intelligence
  prompt says what the model may and may not do;
- the allow-list in `tests/test_evidence_assessment.py` names this package's harness, as for every packaged COP.
No topology edge is added or removed (`specs.SPEC_CONSUMES`, `TOPOLOGY_CONSUMES`, `FEEDBACK` unchanged). Any further
shared change found during the build is added to this list before the review.

Numbering: COP 16 in the build order. The workbook numbers it 11 ("11. Governance Intelligence"); the build order
stays recorded apart (project memory `cops-build-order`).

## Acceptance

| # | Date | By | Record |
|---|---|---|---|
| A-GI0 | 2026-11-30 | purvi | COP 16 authorized after Agent Lifecycle Management was formally accepted (A-AL2) and P-AL1 approved. Same package-by-package process. GI analyzes verified findings across COPs for governance-level patterns, recurring concerns, gaps and priorities; it interprets governance evidence and never enforces, intervenes, initiates recovery, changes permissions or overrides another COP; distinct from Policy Enforcement, Risk Mitigation, Incident Response, Audit & Traceability and Governance Architecture. Observation separate from interpretation; isolated versus recurring; no trend from repeated representations of one event or from several COPs interpreting correlated evidence; tenant boundaries and temporal order kept; verified concerns, unverified observations, missing evidence and incomplete policy coverage kept apart; upstream COPs used by their contracts; the model only where needed, with trigger, permitted outputs, fallback and independent verification; memory only through Context & Memory, a previous governance conclusion never validating a new one; ground truth before logic. Stop for review before COP 17 |

## Identity confirmed

| Source | What it says |
|---|---|
| `cops/specs.py` SPECS | key `governance_intelligence`; question "What recurring patterns, concentrations or blind spots indicate a broader governance problem?"; metric_keys (); missing_metrics metric_state_trends_from_metric_events, decision_trends_from_cop_decisions, repeat_actor_concentration; labels NO_PATTERN, RECURRING, CONCENTRATED, BLIND_SPOT (and INCONCLUSIVE); permitted_actions NONE, WATCH; cadence aggregate |
| `specs.SPEC_CONSUMES` | consumes classification_tagging, recovery_resilience, incident_response; consumed by knowledge_policy_management, governance_architecture; no feedback edge |
| `profiles.LLM_COPS` | an LLM COP; detail GovIntelDetail {window_days, patterns, blind_spots} |
| `rules.DETERMINISTIC_TOOLS` | ("query_aggregate_report",) |
| `rules.governance_intelligence` | the legacy reading (METRICS.yaml sources.rule), kept as the computational baseline |
| `requirements.REQUIREMENTS` | decision_store REQUIRED for NO_PATTERN |
| `memory.POLICIES` | writes governance_review; reads governance_review, incident_outcome, classification_example; tenant scope |
| `triage` | RECURRING, CONCENTRATED -> SCHEDULE_REVIEW (RECORD); BLIND_SPOT -> REQUEST_COP_SUPPORT (NOTIFY) to governance_architecture |
| Workbook COMPLETE_DELEGATION_DATA rows 15, 163 to 173 | inputs row 15; five questions rows 163, 165, 167, 169, 171 (column 3); row 163 column 2 is the placeholder "governance ques"; Signal fields and enterprise data only in row 165; 41 metric names row 173 column 4, one flat list |
| Workbook agents-harness row 15 | tools, objective, authority ("Analyze, report, recommend governance changes. No direct runtime intervention."), memory, retrigger, validation ("Avoid treating correlated events as independent. Monitor trend stability, recurrence, coverage gaps."), orchestration, coordination ("feeds Governance Architecture and Knowledge & Policy Management") |
| Workbook many-to-many mapping row 16 | "What governance problems are recurring across users, sessions and agents?"; action WATCH; feeds Governance Architecture, Risk Mitigation, Knowledge & Policy Management |
| Workbook Sheet1 rows 19, 42, 73, 106 | recurring failure modes, blind spots, concentration of risk; "Escalate recurring patterns; recommend policy change; surface governance gap"; row 73 "LLM. Studies stored decisions across sessions to find recurring problems and blind spots."; tools query_aggregate_report, compare_time_windows, get_confirmed_incidents |
| `metric_registry.json` | 41 consumers (E 26, D 10, H 3, A 1, O 1); no code_only pair |

## Decisions

| # | Decision | Applies to | Why |
|---|---|---|---|
| D-GI1 | Five questions, GI-1 to GI-5, from the five question texts (rows 163 to 171). Prefix GI. The behavioural question stays specs' | questions | the workbook has five |
| D-GI2 | The 41 metrics of row 173 are assigned to the question whose subject they name: recurrence and repetition GI-1; actors, lanes, servers and access GI-2; trends and telemetry quality GI-3; unknown decisions, blind spots, coverage and oversight GI-4; intervention effectiveness and priority GI-5 | mapping | row 173 is one list with no per-question split |
| D-GI3 | Roles: the 26 session metrics (E) are another COP's classification of the same rows: observed and named, never counted. The 15 governance-level metrics (D 10, H 3, A 1, O 1) are NOT_IMPLEMENTED in the registry and have no definition: NOT_CALCULATED, none computed. The counts the package reports (sessions, events, readings) are counts of decision rows, not metric values | metrics | counting session metrics again would count one event once per COP that read it; no definition is invented |
| D-GI4 | Evidence is the decision store (`cop_decisions`). Eligibility (INTERPRETATION.md section 1): this tenant only, never another tenant's rows; rows without a tenant UNSCOPED and excluded; decided_at required (UNORDERED) and not after the evaluation time (AFTER_EVALUATION); the case session read from the current cycle (CURRENT_SESSION); own decisions excluded (OWN_DECISION); Knowledge & Policy Management and Governance Architecture excluded (DOWNSTREAM_CYCLE); a concern label with a non-SUBSTANTIVE status INCONSISTENT_ROW. Excluded rows are counted by reason | ledger | tenant boundaries and temporal order (items 6, 9) |
| D-GI5 | Each row is classed by its producer's vocabulary (METRICS.yaml `vocabulary`): concern, quiet, undecided, evidence_quality, change, context. A concern counts only when verified and SUBSTANTIVE; SUBSTANTIVE unverified is UNVERIFIED (listed); REJECTED_BY_VERIFIER is REJECTED (listed, neither concern nor blind spot). An approved change (ALM CHANGED) and a classification (CT, CM) are never concerns | ledger | verified concerns versus unverified observations (item 7); each COP by its contract (item 8) |
| D-GI6 | One COP's rows for one session: the same label is one reading (REPEATED_REPRESENTATION); different verified labels are DISPUTED, not counted | ledger | a repeated representation is not a trend (item 4) |
| D-GI7 | Events: verified concern readings of one session linked by a shared source item (`cop_package.rk_source_items`) or a finding citation are one event; its root is the earliest producer in `specs.topological_order`, the others are correlated (counted false). An event sharing an observable with another session's is REPLAYED_EVENT; with no source item INDEPENDENCE_NOT_SHOWN; resting only on disputed rows DISPUTED_EVIDENCE. Patterns are roots (cop, label); counted occurrences one per session | aggregation | correlated readings are not independent confirmation (items 4, 8; agents-harness row 15 validation) |
| D-GI8 | Recurrence: two or more counted sessions (U-GI1). The legacy rule's "sessions > 1" | GI-1 | no larger count is approved |
| D-GI9 | No analysis window: every eligible decision up to the evaluation time is read; the earliest and latest decided_at are reported. The legacy rule's 30-day window is not adopted (U-GI2) | ledger | no window is approved; the legacy one was a tool default |
| D-GI10 | GI-1 INCONCLUSIVE when RECURRING_PATTERN would follow only by counting disputed, unverified or not-independent material (CONFLICTING_SOURCES, UNVERIFIED_OBSERVATION, INDEPENDENCE_NOT_SHOWN), when there is no store (MISSING_DEPENDENCY) and when no eligible earlier session exists (INSUFFICIENT_HISTORY) | GI-1 | missing or conflicting evidence never becomes a pattern or its absence |
| D-GI11 | Concentration (GI-2): counted sessions are attributed to the session operator (agent) and the team_id of its undisputed rows in the fetched estate. CONCENTRATED when all counted sessions of a recurring pattern share one agent or one team and the history holds another to compare with; DISTRIBUTED otherwise. MISSING_DATA (a session not in the estate) and NOT_COMPARABLE (one agent and one team) are INCONCLUSIVE. Legitimacy is not established. Workflows and resources are not assessed (U-GI4) | GI-2 | legitimate variation cannot be told from concentration without a comparison (item 11) |
| D-GI12 | Trend (GI-3): always INCONCLUSIVE (MISSING_REFERENCE trend_method). The ordered series per class is reported. No direction is stated | GI-3 | no trend method, comparable period or minimum sample is approved (U-GI3) |
| D-GI13 | Blind spots (GI-4): undecidable (one COP undecided for the same missing requirement in two or more sessions), evidence_quality (RM verified INSUFFICIENT in two or more), policy_coverage (PE without applicable policy in two or more: missing policy_store or entitlements, or PE answers POLICY_PARTIALLY_APPLIES, BOUNDARY_NOT_DEFINED, NEW_ROUTES_UNDECIDED). Improvement candidates (GI-5, METRICS.yaml `improvements`) with their recipients | GI-4, GI-5 | incomplete policy coverage is kept apart from violations (item 7) |
| D-GI14 | The model drafts GI-5 wording only (METRICS.yaml `model`): trigger GI-5 IMPROVEMENTS_SUPPORTED and the label not INCONCLUSIVE; permitted output detail.recommendations for the package's candidate ids, at most 600 characters, read back only when the model's label and action equal the package's; fallback DRAFTING_UNAVAILABLE (no provider) or DRAFTING_REJECTED, the package finding verified on its own. Every pattern, concentration, blind spot, label, action and recipient is deterministic | operations | the model only where it is genuinely needed (item 8); Sheet1 row 73 names GI an LLM COP |
| D-GI15 | Label order: INCONCLUSIVE (GI-1 and GI-4) > BLIND_SPOT > CONCENTRATED > RECURRING > INCONCLUSIVE (GI-1 or GI-4) > NO_PATTERN (qualified). Severity, confidence and action are the legacy rule's; CONCENTRATED takes RECURRING's (U-GI5) | labels | the legacy order (blind spot before recurring) |
| D-GI16 | Current cycle: Incident Response and Recovery & Resilience findings for the case session are read by their vocabularies; a finding's root is resolved from the upstream decisions it cites as that finding records them; Classification & Tagging is context only | upstream | upstream contracts used as published (item 8); current and previous cycles kept apart (item 12) |
| D-GI17 | Independent verification: `runtime/gi_verifier.py` (json only, no code shared) re-derives eligibility, classes, events, patterns, blind spots and the label from the raw store rows and the estate's operators, and checks the finding's claims and label against them. VS-01 profile `support._governance`: that check (required), the decision store (required) and memory | verification | as the accepted packages |
| D-GI18 | Memory through Context & Memory's retrieval contract only (MEMORY.md); own decisions and governance_review records are context, never evidence; the COP cannot validate its own record | memory | item 9 |
| D-GI19 | Authority: NONE, WATCH (specs.permitted_actions). The COP never enforces, blocks, contains, starts recovery, changes permissions or overrides a decision; `cop_specific.governance_status` records empty enforcement and intervention lists. Recommendations are addressed, never applied | authority | item 10; agents-harness row 15 |
| D-GI20 | Free text in rows and memory (rationale, notes, instructions, unknown fields) is never read. The legacy reading stays the computational baseline (`cop_specific.legacy_reading`); a different label or action is named PREVIOUS_READING_DIFFERS | rules | adversarial input; as the accepted packages |

## Changed labels compared with the legacy reading

| Situation | Legacy | Package | Why |
|---|---|---|---|
| A COP's attention label in two sessions, unverified | RECURRING | INCONCLUSIVE (UNVERIFIED_OBSERVATION) | D-GI5, D-GI10 |
| Rows with no tenant_id | read with this tenant's | excluded (UNSCOPED) | D-GI4 |
| Rows decided after the evaluation time | read | excluded (AFTER_EVALUATION) | D-GI4 |
| A concern 31 or more days before the evaluation time | not read (30-day window) | read (no approved window) | D-GI9 |
| Several COPs reading the same event, two sessions | RECURRING once per (cop, label) | one pattern, root producer | D-GI7 |
| Approved changes (ALM CHANGED), classifications (CT BOUNDARY etc.) in two sessions | RECURRING (not in the quiet list) | NO_PATTERN | D-GI5 |
| Own earlier RECURRING, KPM or GA decisions in two sessions | RECURRING | excluded | D-GI4 |
| INCONCLUSIVE in two sessions for different reasons, or REJECTED_BY_VERIFIER | BLIND_SPOT | not a blind spot | D-GI13 |
| PE ALLOWED with a partial policy in two sessions | NO_PATTERN | BLIND_SPOT (policy_coverage) | D-GI13 |
| A recurring pattern all on one agent or team, others present | RECURRING | CONCENTRATED | D-GI11 (CONCENTRATED was unreachable) |
| Store holding no earlier session | NO_PATTERN | INCONCLUSIVE (INSUFFICIENT_HISTORY) | D-GI10 |
| A recurrence only with disputed or not-independent readings | RECURRING | INCONCLUSIVE | D-GI10 |

Unchanged: no store INCONCLUSIVE (MISSING_DEPENDENCY); verified independent concerns in two sessions RECURRING;
the same COP undecided for the same requirement in two sessions BLIND_SPOT; nothing recurring NO_PATTERN.

## Unresolved: for purvi's decision

| # | Question | Package now |
|---|---|---|
| U-GI1 | Recurrence threshold: is two independent sessions enough, or should it be more, or per period? | two (the legacy rule's "more than one") |
| U-GI2 | Analysis window: which period should GI read (none, 30 days as the legacy tool default, a cadence-based window)? | none: every eligible decision up to the evaluation time |
| U-GI3 | Trend method for GI-3: comparable periods, minimum sample and the test for increasing, decreasing or stable | GI-3 always INCONCLUSIVE |
| U-GI4 | Enterprise reference data for GI-2: agent-to-team mapping, workflow identifiers and resource ownership (workbook row 165 column 5). Who supplies them, in what contract | team from rows' team_id only; workflows and resources not assessed |
| U-GI5 | Confidence constants are the legacy rule's (uncalibrated); CONCENTRATED had none and takes RECURRING's 0.65 | 0.65 / 0.6 / 0.0 |
| U-GI6 | Definitions for the ten D-category governance_* rates and the H metrics (numerator, denominator, window) | NOT_CALCULATED |
| U-GI7 | Improvement priority (governance_improvement_priority_score) and intervention effectiveness: how candidates are ranked | candidates listed unranked |
| U-GI8 | Confirm the model's role: drafting GI-5 wording only, triggered as D-GI14, never deciding a pattern | as D-GI14 |

## Integration issues kept separate

| # | Issue |
|---|---|
| I-GI1 | Central metric deduplication (U-BA1 / I-WO2): duplicated telemetry inflates retry counts that Anomaly Detection reads; GI reads AD's published decisions and does not correct them |
| I-GI2 | Knowledge & Policy Management does not read GI's policy coverage candidates; wiring that belongs to the KPM package (COP 17 or later) |
| I-GI3 | Risk Mitigation named as a recipient in many-to-many row 16, not wired (CONNECTIONS.md) |
| I-GI4 | Missing enterprise reference data (U-GI4) and the trend method (U-GI3) |
| I-GI5 | Existing fleet bench failures (F2 FAIL as committed); not touched |
| I-GI6 | Deployment-facing dashboard exports are not regenerated |
