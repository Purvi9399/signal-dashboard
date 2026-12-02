# Governance Architecture: decisions

Proposed on 2026-12-02 for purvi's review (COP 18, the last COP packaged). Nothing here changes another COP's label
names, behavioural question, metric_keys, thresholds, ground truth, verifiers, authority or memory policy, or a shared
metric calculation (`signal_metrics` is unchanged; central deduplication U-BA1, enterprise reference provisioning,
legacy integration defects and deployment-facing dashboard exports stay separate; no export is regenerated). The
shared changes are:
- the new question tool (`tools.t_assess_architecture_questions`), last in
  `DETERMINISTIC_TOOLS["governance_architecture"]`;
- this package's place in `evidence_assessment.PACKAGED` (18 entries);
- the package's answers applied in `rules.governance_architecture` (`_ga_questions`), with the legacy reading kept as
  the computational baseline (`cop_specific.legacy_reading`, renamed `_governance_architecture_legacy`). Without the
  package tool the legacy reading is returned unchanged;
- the VS-01 evidence profile (`support._architecture`, component `architecture_independent_check`) with an independent
  verifier (`runtime/ga_verifier.py`);
- the read-back of the model's drafting (`graph.INTERPRETED["governance_architecture"]`), the same two-call step
  Governance Intelligence and Knowledge & Policy Management use;
- `profiles.ArchitectureDetail` gains `recommendations` (the drafting's only output); the prompt says the model drafts
  only; `PROMPT_REVISION["governance_architecture"] = 4`;
- tests: `test_runtime_root_causes` (GA normal and abnormal now in the fixed list, D-GA1), `test_runtime_llm` (GA is
  decided without the model on the shared rows; its model path uses the live_eval abnormal world), `test_runtime_live_eval`
  (GA in the decided set), `test_evidence_assessment` (allow-list names this harness, as for every packaged COP), `test_runtime_triage` s09
  carrier (U-GA8); the Governance Intelligence harness check `ga_influenced` (U-GA7).
No topology edge is added or removed (`specs.SPEC_CONSUMES`, `TOPOLOGY_CONSUMES`, `FEEDBACK` unchanged). No accepted
COP's semantics change: Governance Intelligence, Knowledge & Policy Management and Audit & Traceability are read as
published.

## Identity confirmed

| Item | Source | Value |
|---|---|---|
| Behavioural question | COMPLETE_DELEGATION_DATA row 271 col 2; `specs.py` | "Does the overall governance system adequately cover the enterprise's agent ecosystem?" (specs wording kept) |
| Sub-questions | rows 271, 273, 275, 277, 279 (themes of row 282) | GA-1 Visibility, GA-2 Coverage, GA-3 Coordination, GA-4 Structural weaknesses, GA-5 Adaptability |
| Metrics | row 282 metric list, `signal_metrics.METRICS` | 21 registry metrics, all observed, never counted; 4 `specs.py` missing_metrics NOT_CALCULATED |
| Labels | `specs.py` | ADEQUATE, GAP, STRUCTURAL_CHANGE_RECOMMENDED (+ INCONCLUSIVE) |
| Actions | `specs.py` permitted_actions | NONE, WATCH |
| Authority | agents-harness row 22 | analyse, recommend, initiate controlled design/change workflow; no direct runtime enforcement |
| Memory | agents-harness row 22; `memory.POLICIES` | writes coverage_gap; reads coverage_gap, governance_review; tenant scope |
| Model | `profiles.LLM_COPS`, Sheet1 row 80 | LLM COP; role here: architecture_recommendation_drafting |
| Consumes | `specs.SPEC_CONSUMES` | Governance Intelligence, Knowledge & Policy Management, Audit & Traceability; consumed by none |

## Decisions

- **D-GA1 Bench `governance_architecture:normal` failure.** Investigated against its original expectation (ADEQUATE,
  unchanged). Root cause: the legacy rule reported `team_id` as an unowned field (its owner list did not include the
  accepted packages' question fields) and the model, handed the coverage matrix's latent observations, concluded GAP;
  no independent check recomputed coverage. Implementation defect, corrected by D-GA4 and by deciding the label
  deterministically (D-GA12). The expected label was not changed. `test_runtime_root_causes` lists
  `governance_architecture:normal` and `:abnormal` as fixed (both now match without a new model call).
- **D-GA2 Fields per question.** Row 271/277 field lists are read as the observables; fields with a value in the case
  session are the coverage population. Assumption, labelled in SPEC.md.
- **D-GA3 Mapping.** 21 metrics mapped per SPEC.md, all `note_observed` (never counted into a label); GA-3 needs no
  metric. No metric id, threshold or semantics was invented.
- **D-GA4 Ownership.** A field is owned when `signal_metrics` reads it, it is in the base always-read list (copied
  from `tools.query_coverage_matrix`), or an accepted package's question lists it. This package's own question fields
  never make a field owned (U-GA1).
- **D-GA5 Mechanisms.** A required artifact a COP lacks in this case (REQUIRED and UNAVAILABLE in
  `requirements`) is an unavailable mechanism: recorded, never a gap or a structural defect.
- **D-GA6 Coverage gate.** collector_coverage or unknown_share EXCEPTION, CRITICAL, UNKNOWN or absent -> GA-2 and the
  label INCONCLUSIVE.
- **D-GA7 Coordination gaps.** Cycle, unknown producer, a COP without a contract, or an unrouted candidate ->
  COORDINATION_GAP -> GAP.
- **D-GA8 Ineffective coordination.** A verified candidate reaching a verified recipient that does not account for it
  (only the accounting contracts in `METRICS.yaml accounting`) -> COORDINATION_INEFFECTIVE -> GAP (U-GA3). Edge
  differences, documented unwired feeds and producers that did not run are observations.
- **D-GA9 Classification.** STRUCTURAL only for (a) a recurring Governance Intelligence blind spot naming a `specs.py`
  missing metric that is not computed, not a reference artifact and not evidence (DESIGNED_NOT_BUILT), or (b) an
  uncovered field/type in two or more estate sessions (REPEATED_UNCOVERED_BEHAVIOUR). MECHANISM_UNAVAILABLE,
  MISSING_EVIDENCE, POLICY_CONTENT, OPERATIONAL_CONCERN and UNCLASSIFIED never make STRUCTURAL. UNCLASSIFIED ->
  INCONCLUSIVE, never guessed (U-GA2, U-GA4).
- **D-GA10 Policy content.** Knowledge & Policy Management UPDATE_REQUIRED or CONFLICT is POLICY_CONTENT: it is
  attached to the related Governance Intelligence item as status, never an architecture defect by itself.
- **D-GA11 Candidates.** One per active gap, coordination problem and structural item, to `architecture_review`
  (people), PROPOSED, approved false, applied false. None for missing evidence or unavailable mechanisms.
- **D-GA12 Drafting.** The label is decided deterministically. The model only drafts wording for the package's
  candidates (GAP or STRUCTURAL_CHANGE_RECOMMENDED); rejected on a different label or action, unknown candidate,
  extra fields or asserting wording (`GA_ASSERTION`). Fallback: the package finding is published, drafting
  UNAVAILABLE or REJECTED.
- **D-GA13 Memory.** coverage_gap and governance_review are read through Context & Memory as context with provenance;
  never counted, never a candidate, never verification. An earlier recommendation cannot verify a new one.
- **D-GA14 Authority.** No topology, responsibility, policy, threshold, permission or configuration change; actions
  NONE or WATCH; `governance_status` records every flag false.
- **D-GA15 Detail.** `cop_specific.detail` is set by the package (uncovered_responsibilities as kind:name,
  inconsistent_dependencies, proposed_owner None); model wording kept apart in `recommendations_by_model`.
- **D-GA16 Independent verifier.** `ga_verifier.verify` shares no interpreter code: it recomputes ownership, sessions
  per uncovered item, topology, unaccounted candidates and designed-not-built blind spots from data, and checks
  coverage, coordination, lineage, authority and label consistency.

## Implementation correction during the build

- GA-1 first returned PARTIALLY_VISIBLE when AT-4's untraced list was non-empty, though AT-4 lists not-built metrics
  even when its answers are clean. Ground truth says the answers decide; the code was corrected
  (`_ga1`: PARTIALLY_VISIBLE only for unclean answers; untraced items recorded). No expectation changed.

## Changed labels (against the legacy reading)

| Scenario | Legacy | Package | Why |
|---|---|---|---|
| normal_governance / bench normal | GAP (team_id unowned) | ADEQUATE | team_id is a question field of accepted packages (D-GA4) |
| blind_spot_mechanism_unavailable | STRUCTURAL_CHANGE_RECOMMENDED (GI BLIND_SPOT + team_id) | ADEQUATE | an unavailable mechanism is not a structural defect (D-GA5, D-GA9) |
| recurring_uncovered_behaviour | GAP | STRUCTURAL_CHANGE_RECOMMENDED | the same uncovered behaviour in two independent sessions (D-GA9) |
| unclassified_blind_spot | STRUCTURAL_CHANGE_RECOMMENDED | INCONCLUSIVE | a requirement nothing classifies is never guessed |

## Unresolved, for purvi's approval

- **U-GA1** Accepted packages' question fields count as ownership (D-GA4).
- **U-GA2** The two structural rules (D-GA9).
- **U-GA3** Ineffective coordination maps to GAP, not STRUCTURAL.
- **U-GA4** UNCLASSIFIED -> INCONCLUSIVE. `anomaly_detection:baseline_history` and `workflow_orchestration:task_progress`
  are specified as missing but computed since Block 2.1 and currently fall here; should baseline_history be added to
  `classification.evidence_inputs`?
- **U-GA5** No architecture registry or enterprise inventory contract exists; none was invented. GA-1's inventory
  comparison is NOT_ASSESSED.
- **U-GA6** Constants (0.8/0.6, MEDIUM, WATCH) are the legacy rule's, uncalibrated.
- **U-GA7** The Governance Intelligence harness check `ga_influenced` (its scenario downstream_governance_architecture)
  read Governance Architecture's published label. It now reads `cop_specific.legacy_reading` (the rule the
  expectation was written against; expectation unchanged, STRUCTURAL_CHANGE_RECOMMENDED with and GAP without) and also
  requires the package to carry Governance Intelligence's recurring blind spots as items, and none without. The
  package label there is INCONCLUSIVE with (an unclassified requirement, U-GA4) and ADEQUATE without. GI harness
  427/427 again; its GROUND_TRUTH.yaml is unchanged.
- **U-GA8** `tests/test_runtime_triage.py` s09 (an action proposed on a passing reading is suppressed and audited) was
  carried by a model WATCH on Governance Architecture's normal case. GA now decides without the model and no other COP
  reaches a model PASS reading, so the carrier is the same case with its rule's action set to WATCH (monkeypatched in
  the test). The triage and authority code under test is unchanged.
- **I-GA1** Documented feeds Interaction Discovery -> GA and Agent Lifecycle Management -> GA are not wired.
- **I-GA2** Documented feeds GA -> Runtime Monitoring, Audit & Traceability, Governance Intelligence, Knowledge &
  Policy Management are not wired; wiring the last three would create cycles with the consumed COPs. Recorded as observations only.

## Limitations

- Retriggering after an architecture review is not assessed. Recommendations are routed to people only.
- GA-5 compares with earlier sessions of the estate only; no capability inventory exists.
- The model path is simulated in the harness, tests and bench (scripted replies); no real model was called.

## Results (2026-12-02, offline)

- Governance Architecture harness: 267/267 expectations across 37 scenarios.
- The 17 accepted COP harnesses: all expectations met (Governance Intelligence 427/427 after U-GA7; the others
  unchanged).
- Package tests: 21/21. Full suite: 1,209 passed, 1 failed (triage s09), 1 skipped; s09 carrier moved (U-GA8) and its
  file re-run, 35/35. Net 1,210 passed, 1 skipped, 0 failed.
- Evaluation: 25/25 (C18 GAP, C18n ADEQUATE).
- Bench: 53 PASS, 0 FAIL, 1 INCONCLUSIVE (workflow_orchestration:abnormal, live expectation STALLED, unchanged).
  governance_architecture normal FAIL -> PASS (ADEQUATE), abnormal -> PASS (GAP), missing PASS (INCONCLUSIVE).
  Recorded model replies replayed; no new model call. Fleet F1 PASS, F2 FAIL (risk_mitigation, unchanged).
- Evaluation and bench outputs restored with git checkout; no dashboard export regenerated.
