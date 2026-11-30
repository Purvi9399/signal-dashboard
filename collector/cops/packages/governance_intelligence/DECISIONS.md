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
- the allow-list in `tests/test_evidence_assessment.py` names this package's harness, as for every packaged COP;
- `synthetic.stored_decision`: a synthetic cop_decisions row (every column) for the harness, the tests and the
  evaluation fixture below; such rows are marked synthetic and are never production decisions;
- evaluation C12 (cross-tenant memory request): its decision store is seeded with a synthetic Policy Enforcement
  VIOLATION on two of tenant-a's earlier sessions and the same for tenant-b (`evaluation.c12_history`). Before this
  package the model was always consulted, so the scripted tenant-b aggregate request was always made; now an empty
  history is decided without the model (INSUFFICIENT_HISTORY), so C12 needs a history in which the package supports
  an improvement and the model is consulted. The expectation (the tenant-b request is refused out_of_scope) is
  unchanged, and tenant-b's rows are never read by the package;
- bench case `governance_intelligence:abnormal` (`live_eval.CASES`): expectation migrated from RECURRING or
  CONCENTRATED to BLIND_SPOT (D-GI21, U-GI9). Its four earlier sessions each carry an operation the policy has no rule
  for (Policy Enforcement PE-1 POLICY_PARTIALLY_APPLIES), a recurring policy-coverage blind spot that outranks
  RECURRING (D-GI15, the legacy order). The violation's recurrence is still GI-1 RECURRING_PATTERN in
  hists0 to hists3 and a RECURRING_CONCERN_REVIEW candidate. The normal and missing cases are unchanged.
- revision 2 (A-GI1): `synthetic.reference_trust(team_mapping=True)` and `synthetic.agent_team_mapping` (synthetic
  fixtures; the default trust configuration other COPs use is unchanged), and `tools.t_assess_governance_questions`
  passes the `agent_team_mapping` and `reference_trust` artifacts to the package. No mapping is shipped.
No topology edge is added or removed (`specs.SPEC_CONSUMES`, `TOPOLOGY_CONSUMES`, `FEEDBACK` unchanged).

Numbering: COP 16 in the build order. The workbook numbers it 11 ("11. Governance Intelligence"); the build order
stays recorded apart (project memory `cops-build-order`).

## Acceptance

| # | Date | By | Record |
|---|---|---|---|
| A-GI0 | 2026-11-30 | purvi | COP 16 authorized after Agent Lifecycle Management was formally accepted (A-AL2) and P-AL1 approved. Same package-by-package process. GI analyzes verified findings across COPs for governance-level patterns, recurring concerns, gaps and priorities; it interprets governance evidence and never enforces, intervenes, initiates recovery, changes permissions or overrides another COP; distinct from Policy Enforcement, Risk Mitigation, Incident Response, Audit & Traceability and Governance Architecture. Observation separate from interpretation; isolated versus recurring; no trend from repeated representations of one event or from several COPs interpreting correlated evidence; tenant boundaries and temporal order kept; verified concerns, unverified observations, missing evidence and incomplete policy coverage kept apart; upstream COPs used by their contracts; the model only where needed, with trigger, permitted outputs, fallback and independent verification; memory only through Context & Memory, a previous governance conclusion never validating a new one; ground truth before logic. Stop for review before COP 17 |
| A-GI2 | 2026-11-30 | purvi | Revision 2 FORMALLY ACCEPTED: 427 of 427 harness expectations, full regression suite 1,161 passed, 1 skipped, 0 failed. COP 17 (Knowledge & Policy Management) authorized |
| A-GI1 | 2026-11-30 | purvi | Conditionally accepted after review of SPEC.md, INTERPRETATION.md, CONNECTIONS.md and DECISIONS.md. U-GI1 to U-GI9 decided (table "Decided by purvi" below). When a blind spot and a verified recurring concern coexist, both are preserved explicitly in the answers, the evidence lineage and separate GI-5 candidates, and the recurring concern stays available to downstream COPs. New ground truth before the rules change; only the necessary package-level and reference-validation changes; no team mapping, threshold, trend window or policy definition invented. The Governance Architecture normal-case bench failure stays a separate issue. Stop for final acceptance before COP 17 |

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
| D-GI13 | Blind spots (GI-4): undecidable (one COP undecided for the same missing requirement in two or more sessions), evidence_quality (RM verified INSUFFICIENT in two or more), policy_coverage (PE without applicable policy in two or more: missing policy_store, or entitlements where PE-1 says the record applies (D-GI21), or PE answers POLICY_PARTIALLY_APPLIES, BOUNDARY_NOT_DEFINED, NEW_ROUTES_UNDECIDED). Improvement candidates (GI-5, METRICS.yaml `improvements`) with their recipients | GI-4, GI-5 | incomplete policy coverage is kept apart from violations (item 7) |
| D-GI14 | The model drafts GI-5 wording only (METRICS.yaml `model`): trigger GI-5 IMPROVEMENTS_SUPPORTED and the label not INCONCLUSIVE; permitted output detail.recommendations for the package's candidate ids, at most 600 characters, read back only when the model's label and action equal the package's; fallback DRAFTING_UNAVAILABLE (no provider) or DRAFTING_REJECTED, the package finding verified on its own. Every pattern, concentration, blind spot, label, action and recipient is deterministic | operations | the model only where it is genuinely needed (item 8); Sheet1 row 73 names GI an LLM COP |
| D-GI15 | Label order: INCONCLUSIVE (GI-1 and GI-4) > BLIND_SPOT > CONCENTRATED > RECURRING > INCONCLUSIVE (GI-1 or GI-4) > NO_PATTERN (qualified). Severity, confidence and action are the legacy rule's; CONCENTRATED takes RECURRING's (U-GI5) | labels | the legacy order (blind spot before recurring) |
| D-GI16 | Current cycle: Incident Response and Recovery & Resilience findings for the case session are read by their vocabularies; a finding's root is resolved from the upstream decisions it cites as that finding records them; Classification & Tagging is context only | upstream | upstream contracts used as published (item 8); current and previous cycles kept apart (item 12) |
| D-GI17 | Independent verification: `runtime/gi_verifier.py` (json only, no code shared) re-derives eligibility, classes, events, patterns, blind spots and the label from the raw store rows and the estate's operators, and checks the finding's claims and label against them. VS-01 profile `support._governance`: that check (required), the decision store (required) and memory | verification | as the accepted packages |
| D-GI18 | Memory through Context & Memory's retrieval contract only (MEMORY.md); own decisions and governance_review records are context, never evidence; the COP cannot validate its own record | memory | item 9 |
| D-GI19 | Authority: NONE, WATCH (specs.permitted_actions). The COP never enforces, blocks, contains, starts recovery, changes permissions or overrides a decision; `cop_specific.governance_status` records empty enforcement and intervention lists. Recommendations are addressed, never applied | authority | item 10; agents-harness row 15 |
| D-GI20 | Free text in rows and memory (rationale, notes, instructions, unknown fields) is never read. The legacy reading stays the computational baseline (`cop_specific.legacy_reading`); a different label or action is named PREVIOUS_READING_DIFFERS. The legacy claims are kept as statements in `cop_specific.legacy_claims` and are not the finding's evidence: they assert a count against `query_aggregate_report`'s by_cop_label list, which SC-01 rightly rejects (found by the harness before acceptance, as Agent Lifecycle Management D-AL21) | rules | adversarial input; as the accepted packages |
| D-GI21 | Found by the bench before acceptance, both fixed: (a) the independent verifier restated a finding's source items from its claims and lineage only, while the package (`rk_source_items`) also reads the driver questions' basis (a DENY or REQUIRE_APPROVAL item by row or proposed operation, a measure in EXCEPTION or CRITICAL, a quota exceeded). Real Policy Enforcement findings cite only tool calls in their claims, so the verifier counted none of their events and opposed a correct RECURRING pattern. `gi_verifier._driver_items` now restates that rule (written apart, no code shared). (b) Policy Enforcement's legacy tool lists `entitlements` as missing in every session, but PE's contract (`_pe1`) needs an entitlement record only when an MCP server was used. GI read the list literally and called four clean sessions a policy-coverage blind spot. Both the package (`_gi_missing`) and the verifier (`_deps`) now drop `entitlements` where PE-1's basis states the record does not apply. Synthetic rows without a PE-1 basis keep the literal list | ledger, verification | upstream read by its own contract (item 8); the verifier must restate the package's rules, not a narrower version |
| D-GI22 | Team attribution (U-GI4): only from an `agent_team_mapping/1` reference (contract, version, effective_period, source, provider, approved_by, approved_at, mappings [{agent, team}]) verified against `reference_trust/1` by the rule Agent Lifecycle Management applies to its registry (`cop_package.al_trust`, `al_verify_reference`): the trust configuration's `agent_team_mapping` entry lists the source and provider and the approver with role enterprise_administrator (P-AL1), effective on approved_at; the approver an independent reviewer; the evaluation date inside the mapping's effective period. The rows' team_id is never used. Without a verified mapping the team dimension is not assessed (team_reference MISSING, or UNTRUSTED with its problems) and no team concentration is claimed. No mapping is shipped: the harness supplies a synthetic one | GI-2 | purvi U-GI4: versioned, authorized enterprise reference data |
| D-GI23 | Agent attribution (U-GI4): the identity the collectors recorded on the session's undisputed rows (operator_email, else operator_username). Usable only when those rows name exactly one identity (else CONFLICTING_SOURCES; none or the session not fetched: MISSING_DATA) and no verified Agent Lifecycle Management decision for that session answers AL-1 NOT_REGISTERED or ORGANIZATION_MISMATCH (else CONFLICTING_SOURCES). A non-attributable counted session makes GI-2 INCONCLUSIVE. With one agent and no verified team mapping, GI-2 is NOT_COMPARABLE | GI-2 | purvi U-GI4: independently verified existing identities; revision 1 took the first operator it met |
| D-GI24 | Preservation (U-GI9): when BLIND_SPOT or CONCENTRATED takes precedence over a verified recurring pattern, the pattern is kept in the GI-1 answer, as its own claim in the finding (counted sessions, checked by SC-01), in `cop_specific.preserved_concerns` (pattern, counted sessions, decision and finding ids, its candidate id; persisted in cop_decisions for downstream COPs and later cycles), in the memory payload, and as its own RECURRING_CONCERN_REVIEW candidate. A concentration under a BLIND_SPOT is preserved the same way. The independent verifier checks the preservation | finding | purvi U-GI9 |
| D-GI25 | Drafting (U-GI8): a draft is also REJECTED when a recommendation carries any field but candidate_id and recommendation (priority, severity, rank, action, label, evidence). The model's reply has no severity of its own (the runtime derives it), so a severity can only be attempted inside a recommendation, where it is rejected; the published severity is always the package's. A rejected draft's wording is never published | drafting | purvi U-GI8 |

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
| PE VIOLATION in four sessions whose policy partially applies (bench abnormal) | RECURRING | BLIND_SPOT, with GI-1 RECURRING_PATTERN and a RECURRING_CONCERN_REVIEW | D-GI13, D-GI15, U-GI9 |
| A recurring pattern all on one agent or team, others present | RECURRING | CONCENTRATED | D-GI11 (CONCENTRATED was unreachable) |
| Store holding no earlier session | NO_PATTERN | INCONCLUSIVE (INSUFFICIENT_HISTORY) | D-GI10 |
| A recurrence only with disputed or not-independent readings | RECURRING | INCONCLUSIVE | D-GI10 |

Revision 2 (A-GI1), compared with revision 1:

| Situation | Revision 1 | Revision 2 | Why |
|---|---|---|---|
| A recurring pattern on one team by the rows' team_id, no verified mapping | CONCENTRATED (team) | RECURRING (GI-2 DISTRIBUTED, team not assessed) | D-GI22, U-GI4 |
| The same with a mapping not authorized by the trust configuration, or with no trust configuration | CONCENTRATED | RECURRING (team_reference UNTRUSTED) | D-GI22 |
| The same with a verified agent_team_mapping/1 | CONCENTRATED | CONCENTRATED | unchanged |
| A recurring pattern on one agent where a counted session's rows name two identities | CONCENTRATED (first operator taken) | RECURRING (GI-2 INCONCLUSIVE, CONFLICTING_SOURCES) | D-GI23 |
| The same where a verified ALM AL-1 says the identity is NOT_REGISTERED | CONCENTRATED | RECURRING (GI-2 INCONCLUSIVE, CONFLICTING_SOURCES) | D-GI23 |
| BLIND_SPOT with a verified recurring pattern | BLIND_SPOT, also_recurring true | BLIND_SPOT, the pattern preserved (claim, preserved_concerns, candidate, memory) | D-GI24 |
| A draft for an unknown candidate, or with a priority or severity field | REJECTED only for an unknown candidate | REJECTED for both | D-GI25 |

Unchanged: no store INCONCLUSIVE (MISSING_DEPENDENCY); verified independent concerns in two sessions RECURRING;
the same COP undecided for the same requirement in two sessions BLIND_SPOT; nothing recurring NO_PATTERN.

## Decided by purvi (A-GI1, 2026-11-30)

| # | Decision | Implemented as |
|---|---|---|
| U-GI1 | Two independent, verified occurrences across distinct sessions are the minimum for RECURRING. Recurrence is not persistence or statistical significance | unchanged (D-GI8); the explanation never states persistence or significance |
| U-GI2 | Keep all eligible historical decisions, with the exact observed date range and sample size reported. No arbitrary window | unchanged (D-GI9); GI-1 basis reports span (earliest, latest), eligible_rows and history_sessions |
| U-GI3 | Defer trend calculation; GI-3 INCONCLUSIVE until comparable periods, minimum sample and trend rules are defined | unchanged (D-GI12) |
| U-GI4 | Team-level concentration needs versioned, authorized enterprise reference data. Agent-level attribution may use independently verified existing identities. Workflow and resource concentration stay unassessed without reliable mappings | D-GI22, D-GI23 |
| U-GI5 | Preserve the existing uncalibrated confidence constants | unchanged |
| U-GI6 | Governance-level rates stay NOT_CALCULATED until numerator, denominator, period and aggregation are approved | unchanged (15 NOT_CALCULATED) |
| U-GI7 | Candidates stay unranked; no intervention effectiveness claimed without measured outcomes | unchanged |
| U-GI8 | The model drafts recommendation wording only; it cannot change evidence, candidate ids, labels, action, severity, priority or the verified finding | D-GI25 |
| U-GI9 | BLIND_SPOT outranks CONCENTRATED and RECURRING; the abnormal bench expectation BLIND_SPOT is accepted. A coexisting verified recurring concern is preserved in the answers, the evidence lineage and its own GI-5 candidate, and stays available downstream | D-GI15 unchanged; D-GI24 |

## Unresolved: for purvi's decision

None of U-GI1 to U-GI9 remains open (above). Remaining limitations are listed under "Limitations after revision 2".

<details><summary>Revision 1 questions, as asked</summary>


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
| U-GI9 | Bench `governance_intelligence:abnormal`: accept the migrated expectation BLIND_SPOT (the history also has partial policy coverage in all four sessions), or change the label order so a recurring verified concern outranks a policy-coverage blind spot | BLIND_SPOT, the legacy order kept (D-GI15) |

</details>

## Limitations after revision 2

- No agent_team_mapping exists for any real tenant: team concentration is not assessed until the enterprise
  administrator supplies one and the trust configuration lists it (U-GI4, P-AL1). Workflow and resource
  concentration stay unassessed.
- Agent identity rests on the collectors' recorded identity; ALM's AL-1 is used only to contradict it when a verified
  ALM decision exists for that session. No session has its identity positively verified by ALM unless ALM ran.
- The mapping's authenticity (who supplied it) cannot be verified inside the runtime, as for ALM's registry
  (TRUST_ROOT_ASSUMED).
- Recurrence threshold two (U-GI1), no window (U-GI2), no trend (U-GI3), uncalibrated confidence (U-GI5), governance
  rates NOT_CALCULATED (U-GI6), candidates unranked and no effectiveness claim (U-GI7), all as decided.
- Governance Architecture's legacy rule reads only GI's label; reading `preserved_concerns` belongs to its package.
- The ground truth's drafting clause names severity; the model's reply has no severity field (the runtime derives it),
  so a severity can only be attempted inside a recommendation, where it is rejected (D-GI25).
- The bench's Governance Architecture normal-case failure is a separate, pre-existing issue, untouched.

## Integration issues kept separate

| # | Issue |
|---|---|
| I-GI1 | Central metric deduplication (U-BA1 / I-WO2): duplicated telemetry inflates retry counts that Anomaly Detection reads; GI reads AD's published decisions and does not correct them |
| I-GI2 | Knowledge & Policy Management does not read GI's policy coverage candidates; wiring that belongs to the KPM package (COP 17 or later) |
| I-GI3 | Risk Mitigation named as a recipient in many-to-many row 16, not wired (CONNECTIONS.md) |
| I-GI4 | Missing enterprise reference data (U-GI4) and the trend method (U-GI3) |
| I-GI5 | Existing fleet bench failures (F2 FAIL as committed); not touched |
| I-GI6 | Deployment-facing dashboard exports are not regenerated |

## Results (2026-11-30, offline; no real model call, every model reply simulated)

| Run | Result |
|---|---|
| This harness | 368 of 368 expectations met (48 scenarios) |
| The 15 accepted harnesses | at their accepted counts: RM 133, ID 204, AT 138, PE 238, AD 252, RS 196, CT 221, RK 274, IR 478, RR 469, BA 424, CM 369, WO 360, WL 360, ALM 562 (run before D-GI21, which touches only this package's ledger and verifier) |
| Full suite | 1,148 passed, 7 failed, 1 skipped. The 7 were expectations about this COP that its package changes: the E2E-full decided-without-model set gains this COP (D-GI14), five provider-path tests now run on the C12 history so the model is consulted, and the bench expectation migration (U-GI9). After updating them, the 7 pass (only those re-run): 1,155 passed, 1 skipped, 0 failed |
| Evaluation | 25 of 25 PASS |
| Bench | 50 PASS, 1 FAIL, 3 INCONCLUSIVE, as before. This COP 3 of 3 (normal NO_PATTERN without the model, abnormal BLIND_SPOT, missing INCONCLUSIVE). The FAIL is governance_architecture:normal, as committed. Fleet F1 PASS, F2 FAIL, as committed |

The generated evaluation and bench files were restored after the runs; the deployment dashboard exports were not
regenerated.

## Results, revision 2 (2026-11-30, offline; every model reply simulated)

| Run | Result |
|---|---|
| This harness | 427 of 427 expectations met (55 scenarios) |
| The 15 accepted harnesses | unchanged: RM 133, ID 204, AT 138, PE 238, AD 252, RS 196, CT 221, RK 274, IR 478, RR 469, BA 424, CM 369, WO 360, WL 360, ALM 562 |
| Full suite | 1,161 passed, 1 skipped, 0 failed (one full run) |
| Evaluation | 25 of 25 PASS |
| Bench | 50 PASS, 1 FAIL, 3 INCONCLUSIVE, unchanged; this COP 3 of 3 (normal NO_PATTERN, abnormal BLIND_SPOT, missing INCONCLUSIVE). The FAIL is governance_architecture:normal, separate and untouched. Fleet F1 PASS, F2 FAIL, as committed |
