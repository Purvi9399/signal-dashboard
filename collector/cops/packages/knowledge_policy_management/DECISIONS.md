# Knowledge & Policy Management: decisions

Proposed on 2026-11-30 for purvi's review; conditionally accepted the same day (A-KP1); revision 2 (U-KP1 to U-KP6,
D-KP12 corrected) formally accepted on 2026-12-01 (A-KP2). Nothing here changes another COP's label names, behavioural question,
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
- the allow-list in `tests/test_evidence_assessment.py` names this package's harness, as for every packaged COP;
- revision 2: `synthetic.agent_policy_mapping` and `synthetic.reference_trust(agent_policy_mapping=False)`, optional
  synthetic fixtures (defaults unchanged), and the question tool passes the `agent_policy_mapping` artifact.
No topology edge is added or removed (`specs.SPEC_CONSUMES`, `TOPOLOGY_CONSUMES`, `FEEDBACK` unchanged).

Numbering: COP 17 in the build order. The workbook numbers it 16 ("16. Knowledge & Policy Management"); the build
order stays recorded apart (project memory `cops-build-order`).

## Acceptance

| Id | Date | By | Decision |
|---|---|---|---|
| A-KP0 | 2026-11-30 | purvi | COP 17 authorized after COP 16 revision 2 was formally accepted (GI DECISIONS.md A-GI2); stop for review before COP 18 |
| A-KP1 | 2026-11-30 | purvi | COP 17 conditionally accepted; U-KP1 to U-KP6 decided and the D-KP12 correction requested (revision 2, below); stop for final acceptance before COP 18 |
| A-KP2 | 2026-12-01 | purvi | Revision 2 FORMALLY ACCEPTED: harness 535/535 across 69 scenarios; regression 1,189 passed, 1 skipped, 0 failed; evaluation 25/25; bench 51 PASS, 1 FAIL, 2 INCONCLUSIVE. D-KP28 accepted: override verification checks records only; no override effects are applied. All 17 preceding COPs accepted; COP 18 (Governance Architecture) authorized |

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
| D-KP12 | KP-3 (corrected in revision 2): a change needs an authorisation record with approved_at and justification. An exception needs granted_by (a policy_store approver listed on valid_from, independent, not the principal), a valid_from and a justification. Its validity period runs from valid_from (inclusive) to valid_to or valid_until (exclusive), as a version's expires: on the evaluation date it is NOT_YET_VALID, VALID, EXPIRED or OPEN_ENDED (no end); an end on or before the start is INVALID_PERIOD, a record problem. Overrides: U-KP3, D-KP27. |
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
| D-KP25 | Revision 2, U-KP1 (`policy_registry/1`): one registry artifact is assessed as one policy; versions naming more than one policy_id make KP-1 INCONCLUSIVE (MULTIPLE_POLICIES). A version named in the `supersedes` of an approved, effective, applicable version is SUPERSEDED whatever its date, so a declared same-date reissue is not CONFLICTING_VERSIONS. A declared supersession that names a version the registry does not hold or a later-effective one is SUPERSESSION_MISMATCH: KP-1 INCONCLUSIVE (CONFLICTING_SOURCES) when it decides the version in force, and a KP-3 record problem. A version without approval supersedes nothing; without a declaration the date order stands. |
| D-KP26 | Revision 2, U-KP2 (`agent_policy_mapping/1`): a tenant-wide version applies as before; a version scoped to agents or groups applies only through the mapping. Entries are read only for this tenant, in effect on the evaluation date (start inclusive, end exclusive) and authorized by an authorizer listed in `reference_trust/1 references.agent_policy_mapping` on authorized_at, independent and not the agent. APPLIES (the version applies when its scope lists the agent or one of its verified groups) and DOES_NOT_APPLY are the only resolutions; MAPPING_NOT_SUPPLIED, MAPPING_NOT_VERIFIED, NO_POLICY_IDENTITY, UNKNOWN_AGENT, NOT_MAPPED and CONFLICTING_MAPPINGS stay AMBIGUOUS (KP-1 INCONCLUSIVE). The agent's identity alone never establishes applicability. |
| D-KP27 | Revision 2, U-KP3: override records (override_id, subject, policy_id, rule, scope, granted_by, granted_at, justification, valid_from, valid_until, revocation) are checked as records only under KP-3: completeness, a valid period, a grantor and any revoker listed for policy_store on the date, independent and not the subject, a complete revocation inside the period; state NOT_YET_VALID, VALID, EXPIRED or REVOKED. Without trust KP-3 is INCONCLUSIVE. Override interpretation is not activated: no override changes a rule, coverage, conflict, precedent or version (`effect_applied` false), and this COP grants none. Another tenant's override is excluded and counted. |
| D-KP28 | Revision 2: the independent verifier restates the mapping resolution, supersession, multiple policy identities and the records of exceptions, overrides and declared supersessions (a `records` check); an improper record allows only UPDATE_REQUIRED (or CONFLICT). The harness check `independent_check_supports` calls the verifier directly when the published finding states no proposition for VS-01 (INCONCLUSIVE). |

Ground-truth fixture corrections, made while building the harness and before any comparison (no expectation changed;
listed at the head of GROUND_TRUTH.yaml):

| Id | Correction | Why |
|---|---|---|
| GT-F1 | trust lists the approver from 2026-08-01, not 2026-09-01 | V1 is approved 2026-08-31; otherwise expired_version_only would be POLICY_UNAUTHORIZED, not the STALE expected |
| GT-F2 | P-read reads /ws/*.py (not *); P-read-secrets denies /ws/secrets/*.py | read * overlaps P-read-env's *.env with a different effect: the store described as valid would itself be a conflict |
| GT-F3 | the case session's operations name their resource | the synthetic normal session's Edit has no file path, which Policy Enforcement reports as a write matching no rule |
| GT-F4 | revision 2: no_applicable_policy supplies a verified mapping in which pol-access applies to agent A | under U-KP2 a version scoped to agent B alone no longer says the policy does not apply to A; with the mapping the expected POLICY_MISSING holds |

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

## Decided in revision 2 (purvi, 2026-11-30)

| Id | Decision | Implemented |
|---|---|---|
| U-KP1 | Approve a versioned, tenant-scoped policy registry contract supplied and authorized by the enterprise policy administrator (identity, version, scope, effective and expiry dates, rules, provenance, approval records, supersession); do not fabricate enterprise references | `policy_registry/1` in METRICS.yaml; D-KP25; synthetic registries only |
| U-KP2 | Approve a separate, versioned agent-to-policy mapping contract (authorized identity and group mappings, effective dates, provenance); keep INCONCLUSIVE for unresolved applicability; identity alone does not establish applicability | `agent_policy_mapping/1`; D-KP26; `kp_mapping`, verifier `_applicability` |
| U-KP3 | Approve an override record contract; do not activate override interpretation or grant override authority without enterprise-approved semantics and records | D-KP27: records checked, never interpreted or granted |
| U-KP4 | No separate enforcement_record memory path; verified tenant-scoped decision-store precedents; memory is context and cannot establish authorization | unchanged (D-KP13, D-KP15) |
| U-KP5 | Keep the legacy confidence, severity and action constants, explicitly uncalibrated | unchanged; the UNCALIBRATED_CONFIDENCE limitation stays on every finding |
| U-KP6 | Approve the stricter CURRENT (verified approval and trusted provenance); the synthetic bench fixture is accepted; its identities are fixtures, not enterprise defaults | unchanged (D-KP6, D-KP22) |
| D-KP12 | Correct the duplicate valid_from and make exception validity boundaries explicit | D-KP12 corrected; `_kp_validity` |

No question remains open from the first review.

## Limitations

- The conflict test is the legacy string-pattern overlap (`fnmatch` both ways); overlaps it cannot see (e.g. two
  different globs matching the same file) are not detected, and rule-level precedence is read only as declared.
- The legacy tools (`get_policy_versions`, `compare_policy_documents`) read every tenant's versions; the package
  filters by tenant and carries no legacy claim or rationale text (D-KP23, I-KP3).
- Policy Enforcement's `latest_policy` is not tenant- or expiry-aware; KP-1 reports a mismatch as
  VERSION_IN_USE_NOT_IN_FORCE but does not change Policy Enforcement.
- Coverage is checked by action and resource only; it never decides whether an operation was allowed (D-KP10).
- No real model was called: every drafting in the harness is a scripted, simulated reply.
- One registry artifact is one policy (D-KP25): a registry holding several policies is INCONCLUSIVE, not assessed
  per policy.
- Override records are checked as records only; their effect on what a policy permits is not interpreted (U-KP3).
- No enterprise registry, mapping, override record or trust configuration exists in this repository; every one in
  the harness is a synthetic fixture.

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

## Revision 2 results (2026-12-01, offline, every model reply simulated)

Ground truth for revision 2 (22 scenarios, GT-F4) was committed and pushed (939ef3c) before the revision's code.

| Run | Result |
|---|---|
| This harness | 535/535 expectations, 69 scenarios (47 first build, 22 revision 2) |
| Sixteen accepted harnesses | unchanged: RM 133, ID 204, AT 138, PE 238, AD 252, RS 196, CT 221, RK 274, IR 478, RR 469, BA 424, CM 369, WO 360, WL 360, ALM 562, GI 427 |
| Package and verifier tests | 28 passed (`tests/test_cop_package_knowledge_policy_management.py`, 6 new for revision 2) |
| Regression suite (pytest) | 1,189 passed, 1 skipped, 0 failed |
| Evaluation | 25/25 |
| Bench | 51 PASS, 1 FAIL, 2 INCONCLUSIVE, unchanged; knowledge_policy_management 3/3. The FAIL (`governance_architecture:normal`) is pre-existing and kept separate; its expectation is unchanged |

Labels: every first-build scenario keeps its expected label (no_applicable_policy through the GT-F4 fixture). Of the
22 revision-2 scenarios, 8 read CURRENT, 7 INCONCLUSIVE (mapping missing, conflicting, expired, untrusted or with an
unauthorized authorizer; multiple policy identities; overrides without trust) and 7 UPDATE_REQUIRED (supersession
contradicting dates, mapping says the policy does not apply, approver authorization expired, unauthorized revocation,
expired grantor authorization, incomplete override, invalid exception period); the legacy rule reads CURRENT in all
22. Generated evaluation and bench files were restored; no dashboard export was regenerated.
