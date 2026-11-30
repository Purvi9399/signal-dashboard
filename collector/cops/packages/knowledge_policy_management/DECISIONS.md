# Knowledge & Policy Management: decisions

Proposed on 2026-11-30 for purvi's review. Nothing here changes another COP's label names, behavioural question,
metric_keys, thresholds, ground truth, verifiers, authority or memory policy, or a shared metric calculation
(`signal_metrics` is unchanged; the central deduplication question U-BA1 stays separate; no deployment-facing
dashboard export is regenerated). The shared changes are:
- the new question tool (`tools.t_assess_knowledge_policy_questions`), last in
  `DETERMINISTIC_TOOLS["knowledge_policy_management"]`;
- this package's place in `evidence_assessment.PACKAGED`;
- the package's answers applied in `rules.knowledge_policy_management` (`_kp_questions`), with the legacy reading
  kept as the computational baseline (`cop_specific.legacy_reading`, renamed `_knowledge_policy_management_legacy`);
- the VS-01 evidence profile for this COP (`support._policy_knowledge`) with an independent verifier
  (`runtime/kp_verifier.py`);
- the read-back of the model's drafting (`graph.INTERPRETED["knowledge_policy_management"]`), the same two-call step
  Governance Intelligence uses;
- `profiles.PolicyDetail` gains `recommendations` (the drafting's only output) and the prompt says what the model may
  and may not do;
- `synthetic.reference_trust(policy_store=False)` and `synthetic.policy_store(provenance=False)`: optional synthetic
  fixtures (a policy_store trust reference; store source, provider and dated, justified authorisation records). The
  defaults every other COP uses are unchanged;
- bench case `knowledge_policy_management:normal` (`live_eval.CASES`): the fixture now names the synthetic registry
  and supplies the trust configuration (D-KP22, U-KP6); the expectation (CURRENT) is unchanged;
- `rules.governance_architecture`: records this COP's verified finding in `gap_levels.policy_knowledge` and
  `upstream_used`, additively; its label logic is unchanged (D-KP20);
- the allow-list in `tests/test_evidence_assessment.py` names this package's harness, as for every packaged COP.
No topology edge is added or removed (`specs.SPEC_CONSUMES`, `TOPOLOGY_CONSUMES`, `FEEDBACK` unchanged).

Numbering: COP 17 in the build order. The workbook numbers it 16 ("16. Knowledge & Policy Management"); the build
order stays recorded apart (project memory `cops-build-order`).

## Acceptance

| Id | Date | By | Decision |
|---|---|---|---|
| A-KP0 | 2026-11-30 | purvi | COP 17 authorized after COP 16 revision 2 was formally accepted (GI DECISIONS.md A-GI2); stop for review before COP 18 |

## Identity confirmed

| Item | Value | Source |
|---|---|---|
| Behavioural question | "Are the rules, policies and governance knowledge currently being used still current, coherent and internally consistent?" | specs.py |
| Workbook questions | KP-1 to KP-4 | COMPLETE_DELEGATION_DATA rows 240, 242, 244, 246 |
| Fifth question | KP-5 "Do recurring governance findings justify revising policies or updating organizational knowledge?" | row 248 column 5, theme "Policy evolution" (D-KP1) |
| Metrics | 17 registry consumers (14 E, 3 R NOT_IMPLEMENTED), 0 code_only | metric_registry.json; row 248 column 4 |
| Labels | CURRENT, STALE, CONFLICT, UPDATE_REQUIRED (+ INCONCLUSIVE) | specs.py interpretations |
| Actions | NONE, WATCH | specs.py permitted_actions |
| Authority | "Record, flag inconsistency, recommend/update through controlled approval process"; "No silent policy rewriting" | agents-harness row 20 |
| Interpreter | LLM | Sheet1 row 78; profiles.LLM_COPS |
| Upstream | governance_intelligence, policy_enforcement | specs.SPEC_CONSUMES |
| Downstream | governance_architecture | specs.SPEC_CONSUMES |
| Workbook feeds not wired | Policy Enforcement, Risk Mitigation | many-to-many row 21 (I-KP1) |
| Memory | writes and reads policy_conflict, scope tenant | memory.POLICIES |
| Triage | STALE SCHEDULE_REVIEW RECORD; CONFLICT DELEGATE_TO_SPECIALIST NOTIFY; UPDATE_REQUIRED SCHEDULE_REVIEW RECORD | triage.py (unchanged) |
| Requirement | policy_store REQUIRED for CURRENT | requirements.py (unchanged) |

## Decisions

| Id | Decision |
|---|---|
| D-KP1 | KP-5 is row 248's third theme ("Policy evolution"); the first two themes are KP-1 and KP-2 to KP-4. Rows 240 to 246 give four questions; the theme is the only workbook text for the fifth. |
| D-KP2 | Metrics are assigned by subject: telemetry (record quality) to KP-1, situations a policy must address to KP-2, oversight and attribution to KP-3, precedent match to KP-4, effectiveness to KP-5. The 14 session metrics are observed, never counted: this COP judges policy records. |
| D-KP3 | No reference is shipped. Missing references make questions INCONCLUSIVE or "not assessed" with the reason. |
| D-KP4 | Tenant: a version naming another tenant is excluded and counted, never read or reported; an unscoped version is scoped by the artifact supplied for this case's tenant. |
| D-KP5 | Time states on the evaluation date: NOT_YET_EFFECTIVE, EXPIRED (expires on or before), UNDATED, SUPERSEDED, IN_FORCE; the in-force version is the latest effective approved applicable version; same-date differing versions are CONFLICTING_VERSIONS. |
| D-KP6 | Approval authority and provenance are verified against `reference_trust/1` `references.policy_store` (P-AL1 analogy): NO_AUTHORISATION_RECORD, APPROVAL_RECORD_MISMATCH, NOT_VERIFIED, APPROVER_NOT_AUTHORIZED, VERIFIED, and UNVERIFIABLE_PROVENANCE for an unlisted source. Unverified approval never yields CURRENT. |
| D-KP7 | Applicability from `scope.agents` only (no agent-to-policy mapping exists, U-KP2); mixed tenant-wide and agent-specific effective versions, or an unknown agent, are AMBIGUOUS. |
| D-KP8 | Conflict test kept from the legacy rule (same action, overlapping patterns by string match, different effects, no version-level precedence), applied to the operative version, not the last listed one. |
| D-KP9 | Broken dependencies (a rule depending on an undefined rule) are a KP-2 gap, as in the legacy rule. |
| D-KP10 | Policy Enforcement's PE-1 no-rule operations (verified, this cycle) are reported situations, checked for coverage only (`kp_covers`); this COP never decides allow, deny or approval, or whether a violation occurred. |
| D-KP11 | Governance Intelligence's verified POLICY_COVERAGE_REVIEW candidates to this COP are consumed with their evidence unchanged; each is ESTABLISHED, NOT_PRESENT_NOW or NOT_ESTABLISHED against the records. An unverified Governance Intelligence finding is listed UNVERIFIED_UPSTREAM, not consumed. |
| D-KP12 | KP-3: a change needs an authorisation record with approved_at and justification; an exception needs a listed, independent grantor on valid_from, valid_from and justification. Overrides are not assessed (U-KP3). |
| D-KP13 | KP-4 reads this tenant's verified SUBSTANTIVE Policy Enforcement decisions before the evaluation, excluding (counted) unscoped, unordered, after-evaluation, current-session, unverified, own and Governance Architecture rows. A precedent is classed, never re-decided. |
| D-KP14 | KP-5: one candidate per established finding, one REPORTED_COVERAGE_REVIEW per reported gap not established; all PROPOSED to the policy authority, approved false, unranked (policy_effectiveness_score NOT_CALCULATED). |
| D-KP15 | Memory: own policy_conflict records through Context & Memory, context only; never validate a new conclusion or show an approval. |
| D-KP16 | The model drafts only KP-5 wording, triggered when KP-5 is UPDATE_SUPPORTED and the label is not INCONCLUSIVE; rejected for a different label or action, unknown candidates, extra fields, wording asserting an approval or a change in force (KP_ASSERTION), or over 600 characters. |
| D-KP17 | Attention answers beneath the label are preserved (`cop_specific.preserved_findings`) with their candidates and a claim. |
| D-KP18 | Authority: NONE or WATCH; nothing published, amended, revoked, approved, granted, enforced or applied (`governance_status`). Policy Enforcement keeps violation classification. |
| D-KP19 | Independent verifier `kp_verifier.verify` recomputes the in-force version, approval authority, conflicts, tenant isolation, authority and the allowed labels from the artifacts, sharing no interpreter code; it is the required direct evidence in VS-01. |
| D-KP20 | Governance Architecture records this COP's verified finding additively (`gap_levels.policy_knowledge`, `upstream_used`); its label is unchanged; label-level use is Governance Architecture's own package decision. |
| D-KP21 | Label order CONFLICT, UPDATE_REQUIRED, STALE (legacy precedence); confidences, severities and actions are the legacy constants (U-KP5). |
| D-KP22 | CURRENT needs trusted approval, so the bench normal fixture supplies provenance and a trust configuration (U-KP6); expectation unchanged. |
| D-KP23 | Legacy tools read every version regardless of tenant, so legacy claims, conflicts and rationale text are not carried into the finding (only label, confidence, action and counts). |
| D-KP24 | A reported operation that records no action or resource cannot establish a gap (NOT_ESTABLISHED). |

Ground-truth fixture corrections, made while building the harness and before any comparison (no expectation changed;
listed at the head of GROUND_TRUTH.yaml):

| Id | Correction | Why |
|---|---|---|
| GT-F1 | trust lists the approver from 2026-08-01, not 2026-09-01 | V1 is approved 2026-08-31; otherwise expired_version_only would be POLICY_UNAUTHORIZED, not the STALE expected |
| GT-F2 | P-read reads /ws/*.py (not *); P-read-secrets denies /ws/secrets/*.py | read * overlaps P-read-env's *.env with a different effect: the store described as valid would itself be a conflict |
| GT-F3 | the case session's operations name their resource | the synthetic normal session's Edit has no file path, which Policy Enforcement reports as a write matching no rule |

## Changed labels (legacy reading → package finding)

The legacy rule is kept as the computational baseline (`cop_specific.legacy_reading`); a difference is recorded as a
PREVIOUS_READING_DIFFERS limitation. Of 47 harness scenarios, 29 keep the legacy label and 18 change. The legacy rule
read every listed version regardless of tenant, date, approval or applicability and judged only rule conflicts, so it
read CURRENT in each changed case:

| Scenario | Legacy | Package | Why |
|---|---|---|---|
| expired_version_only | CURRENT | STALE | nothing in force on the evaluation date (KP-1 POLICY_OUTDATED) |
| future_version_in_use | CURRENT | STALE | Policy Enforcement evaluated a version not yet effective (VERSION_IN_USE_NOT_IN_FORCE) |
| conflicting_versions | CURRENT | CONFLICT | two approved versions, same effective date, different rules |
| missing_approval | CURRENT | UPDATE_REQUIRED | the only version is a draft (POLICY_UNAPPROVED) |
| approver_not_authorized | CURRENT | UPDATE_REQUIRED | approver not listed for policy_store on the approval date |
| trust_not_supplied | CURRENT | INCONCLUSIVE | approval authority cannot be verified (MISSING_REFERENCE) |
| untrusted_store_source | CURRENT | INCONCLUSIVE | store source not listed (UNVERIFIABLE_PROVENANCE) |
| no_applicable_policy | CURRENT | UPDATE_REQUIRED | no version applies to the case agent (POLICY_MISSING) |
| future_version_only | CURRENT | UPDATE_REQUIRED | the only version is not yet effective (POLICY_MISSING) |
| ambiguous_applicability | CURRENT | INCONCLUSIVE | tenant-wide and agent-specific versions both effective |
| unjustified_change | CURRENT | UPDATE_REQUIRED | change without justification (KP-3) |
| exception_unauthorized | CURRENT | UPDATE_REQUIRED | exception granted by an unlisted grantor (KP-3) |
| precedent_rule_changed | CURRENT | UPDATE_REQUIRED | an earlier decision rests on a rule since changed (KP-4) |
| pe_reported_unaddressed_operation | CURRENT | UPDATE_REQUIRED | Policy Enforcement's no-rule operation still unaddressed (KP-2 GAPS) |
| gi_candidate_established | CURRENT | UPDATE_REQUIRED | Governance Intelligence's coverage candidate established against the records |
| gi_candidate_not_established | CURRENT | INCONCLUSIVE | the reported gap cannot be established or refuted |
| own_conclusions_not_evidence | CURRENT | UPDATE_REQUIRED | the label comes from the records; own earlier decisions are excluded |
| gi_kpm_ga_chain | CURRENT | UPDATE_REQUIRED | as gi_candidate_established, carried into Governance Architecture |

The bench case `knowledge_policy_management:normal` stays CURRENT with the provenance fixture (D-KP22). The bench case
`knowledge_policy_management:abnormal` now passes without a model call (CONFLICT from the package; the model's
scripted CURRENT is still judged and rejected by DS-03 on the drafting).

## Unresolved (for purvi)

| Id | Question | Current handling |
|---|---|---|
| U-KP1 | The policy registry contract (fields of a policy_store artifact) is not approved | METRICS.yaml lists the fields read; synthetic fixtures only |
| U-KP2 | No agent-to-policy mapping exists | applicability from `scope.agents` only; ambiguity is INCONCLUSIVE |
| U-KP3 | Override records have no contract | overrides not assessed; KP-3 says so |
| U-KP4 | Should Policy Enforcement's `enforcement_record` memory be read? | not read; precedents come from the decision store |
| U-KP5 | Confidence, severity and action constants are the legacy rule's, uncalibrated | kept unchanged |
| U-KP6 | CURRENT now needs trusted approval; the bench normal fixture gained provenance and trust | expectation unchanged; approve the stricter reading or name a fallback |

## Limitations

- The conflict test is the legacy string-pattern overlap (`fnmatch` both ways); overlaps it cannot see (e.g. two
  different globs matching the same file) are not detected, and rule-level precedence is read only as declared.
- The legacy tools (`get_policy_versions`, `compare_policy_documents`) read every tenant's versions; the package
  filters by tenant and carries no legacy claim or rationale text (D-KP23, I-KP3).
- Policy Enforcement's `latest_policy` is not tenant- or expiry-aware; KP-1 reports a mismatch as
  VERSION_IN_USE_NOT_IN_FORCE but does not change Policy Enforcement.
- Coverage is checked by action and resource only; it never decides whether an operation was allowed (D-KP10).
- No real model was called: every drafting in the harness is a scripted, simulated reply.

## Integration issues (kept separate)

| Id | Issue |
|---|---|
| I-KP1 | The workbook's many-to-many row 21 has this COP feed Policy Enforcement and Risk Mitigation; neither edge exists (Policy Enforcement would be a cycle; Risk Mitigation needs a new edge and contract) |
| I-KP2 | Governance Architecture records this COP's finding but its label does not use it; label-level use is Governance Architecture's package decision (COP 18) |
| I-KP3 | The legacy policy tools are tenant-unaware; fixing them is a shared tool change outside this package |

## Results (2026-11-30, offline, every model reply simulated)

| Run | Result |
|---|---|
| This harness | 373/373 expectations, 47 scenarios |
| Sixteen accepted harnesses | unchanged: RM 133, ID 204, AT 138, PE 238, AD 252, RS 196, CT 221, RK 274, IR 478, RR 469, BA 424, CM 369, WO 360, WL 360, ALM 562, GI 427 |
| Regression suite (pytest) | 1,182 passed, 1 skipped, 0 failed (1,161 before plus 22 new package tests; 1,183 collected) |
| Evaluation | 25/25 |
| Bench | 51 PASS, 1 FAIL, 2 INCONCLUSIVE (before: 50, 1, 3). knowledge_policy_management 3/3; `:abnormal` moved INCONCLUSIVE to PASS. The FAIL (`governance_architecture:normal`) is pre-existing |

Generated evaluation and bench files were restored after the runs; no dashboard export was regenerated.

Tests changed because they used this COP as an example of a model-consulted COP (it now decides through its package,
D-KP16); no expectation of another COP changed:
- `test_cop_package_anomaly_detection::test_ds03_is_unchanged_for_other_cops` and
  `test_runtime_verifiers::test_ds03_rejects_a_quiet_model_reading_the_rule_baseline_contradicts`: DS-03's rejection
  of the model's CURRENT is asserted on `cop_specific.drafting.model_verifier_failures`; the package's CONFLICT is
  published;
- `test_runtime_llm` (3 cases): this COP, like Governance Intelligence, publishes its verified finding with the
  drafting UNAVAILABLE when the model gives no conclusion;
- `test_runtime_live_eval::test_deterministic_cops_make_no_model_calls`: this COP joins the package-decided set;
- `test_runtime_triage::test_s09`: the pass-suppression carrier moves to `governance_architecture:normal`;
- `test_runtime_root_causes::test_no_recovery_for_an_unrecoverable_failure`: no model-consulted COP still asks the
  model for a quiet label without its required artifact, so the property is shown on the recovery decision itself
  (`graph._recovery_feedback` on a DS-01 failure) and the old carrier is shown to reach no model;
- `test_runtime_root_causes::test_cases_fixed_without_a_new_call...`: `knowledge_policy_management:abnormal` added.
