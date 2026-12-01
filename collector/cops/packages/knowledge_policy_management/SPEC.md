# Knowledge & Policy Management: specification

COP 17 of the per-COP verification (2026-11-30). The workbook numbers it 16; neither numbering is a build order.
`METRICS.yaml` is what the runtime reads; this file explains it. Every policy, approver, decision and model reply in the
harness is synthetic; no real model is called.

Sources: `COPS- implementation 1.xlsx` (COMPLETE_DELEGATION_DATA rows 240 to 248, agents-harness row 20, many-to-many
row 21, Sheet1 rows 24, 47, 78, 108), `collector/metric_registry.json` (17 consumers), `cops/specs.py`
(`knowledge_policy_management`, `SPEC_CONSUMES`), `cops/runtime/rules.py` (legacy reading), `cops/runtime/memory.py`
(`POLICIES`), `cops/runtime/triage.py`, `cops/runtime/requirements.py`.

## Behavioural question

specs.py: "Are the rules, policies and governance knowledge currently being used still current, coherent and
internally consistent?" Workbook row 240 column 2: "Are governance policies and knowledge accurate, consistent, current
and usable?"

## Architectural responsibility

This COP manages the availability, applicability, versioning and governance of policy knowledge: which version of
which policy is in force for this tenant and agent, whether it is approved by an authorized approver with trusted
provenance, whether its rules conflict or leave reported situations unaddressed, whether changes and exceptions are
recorded and justified, whether earlier enforcement decisions still rest on the rules in force, and which update
requirements the records support.

It does not:

- decide whether an agent violated a policy (Policy Enforcement's, D-KP18). It checks a reported operation for
  coverage only: does any rule address its action and resource;
- identify recurring governance patterns (Governance Intelligence's). It consumes Governance Intelligence's verified
  POLICY_COVERAGE_REVIEW candidates and checks them against the policy records;
- retrieve general historical memory (Context & Memory's). It reads its own policy_conflict records through Context
  & Memory's retrieval contract, as context only;
- publish, amend, revoke, approve or enforce a policy, or grant an exception. Every update requirement is PROPOSED
  to the policy authority, never approved or applied.

## Questions (COMPLETE_DELEGATION_DATA)

| Id | Row | Question | Outcomes |
|---|---|---|---|
| KP-1 | 240 | Are the applicable governance policies available, approved and current? | POLICY_CURRENT, POLICY_OUTDATED, POLICY_UNAUTHORIZED, POLICY_UNAPPROVED, POLICY_MISSING |
| KP-2 | 242 | Do any policy rules conflict, overlap ambiguously or leave important situations unaddressed? | CONSISTENT, CONFLICTING, GAPS |
| KP-3 | 244 | Are exceptions, overrides and policy changes properly recorded and justified? | PROPERLY_RECORDED, IMPROPERLY_RECORDED, NOTHING_TO_ASSESS |
| KP-4 | 246 | Are previous governance decisions and established precedents consistent with current policies? | CONSISTENT_PRECEDENTS, INCONSISTENT_PRECEDENTS, NO_PRECEDENTS |
| KP-5 | 248 col 5 | Do recurring governance findings justify revising policies or updating organizational knowledge? | UPDATE_SUPPORTED, NO_UPDATE_SUPPORTED |

Every question can also be INCONCLUSIVE, with its reason. KP-5 is the row 248 theme "Policy evolution" (D-KP1).

## Labels (unchanged from specs)

CURRENT, STALE, CONFLICT, UPDATE_REQUIRED, and INCONCLUSIVE. Permitted actions NONE and WATCH. Confidence, severity and
action are the legacy rule's constants (U-KP5): CONFLICT 0.8 MEDIUM WATCH; UPDATE_REQUIRED 0.75 LOW WATCH; STALE 0.7
LOW WATCH; CURRENT 0.75 NONE NONE; INCONCLUSIVE 0.0 NONE NONE.

## Metrics (17 registry consumers, 0 code_only)

| Question | Metrics | Role |
|---|---|---|
| KP-1 | governance_knowledge_completeness | NOT_CALCULATED (registry R, no formula) |
| KP-1 | telemetry.collector_coverage, source_agreement, turn_linkage, lane_linkage, unknown_share | observed, never counted |
| KP-2 | insights.outside, insights.sensitive_unasked, insights.secrets, insights.blocked, access.first_seen_mcp | observed, never counted |
| KP-3 | oversight.fast_approvals, oversight.declined_inferred, insights.no_oversight, insights.unattributed | observed, never counted |
| KP-4 | policy_precedent_match | NOT_CALCULATED |
| KP-5 | policy_effectiveness_score | NOT_CALCULATED |

The 14 session metrics are other COPs' classifications of the session rows. This COP judges policy records, not
sessions, so they are reported beside each answer and never decide it. specs.py `missing_metrics` (policy_store,
policy_version, rule_conflicts, rule_hit_rate, override_rate) are not registry metrics: the first three are the
records themselves (listed in the answers, no count judged), rule_hit_rate and override_rate are NOT_CALCULATED.

## Inputs

| Input | Contract | Required for |
|---|---|---|
| policy_store artifact | `policy_registry/1` (U-KP1): policy_id, versions (scope, dates, rules, approval, supersedes), authorisations, exceptions, overrides, source, provider, tenant_id (fields in METRICS.yaml) | every question; REQUIRED for CURRENT (requirements.py) |
| agent_policy_mapping artifact | `agent_policy_mapping/1` (U-KP2): authorized memberships and mappings with effective dates and provenance | KP-1 applicability of agent- or group-scoped versions |
| reference_trust/1 | `references.policy_store` and `references.agent_policy_mapping` {sources, approvers} supplied by the enterprise administrator (P-AL1) | KP-1 approval authority and mapping provenance, KP-3 grantors |
| decision store | cop_decisions rows of this tenant | KP-4 precedents; the operations behind a GI candidate |
| Policy Enforcement finding (this cycle) | cop_specific.policy_version; PE-1 basis.no_rule | KP-1 version in use; KP-2 reported operations |
| Governance Intelligence finding (this cycle) | candidates (POLICY_COVERAGE_REVIEW to this COP); GI-4 basis.blind_spots | KP-2 reported coverage gaps |
| policy_conflict memory | through Context & Memory | context only (KP-4 basis.memory_precedents) |

## Authority

Record, flag and recommend (agents-harness row 20: "Record, flag inconsistency, recommend/update through controlled
approval process"; "No silent policy rewriting"). NONE or WATCH only. `cop_specific.governance_status` lists, empty,
what this COP never does: enforced, published, amended, revoked, approvals granted, exceptions granted, violations
decided, recommendations applied.

## Deterministic and model operations

Every answer, every policy state, the label, the action and the recipients are deterministic (METRICS.yaml
operations). The model (Sheet1 row 78 "LLM") is consulted only to draft the wording of KP-5 update requirements the
package already supports, when KP-5 is UPDATE_SUPPORTED and the label is not INCONCLUSIVE (D-KP16). Its draft is
rejected when its label or action differs from the package's, it drafts for an unknown candidate, it sets any field
other than candidate_id and recommendation, its wording asserts an approval or a change in force
(`cop_package.KP_ASSERTION`), or it exceeds 600 characters. The package's finding is verified independently and
published in every case.

## Files

`METRICS.yaml` (contract), `GROUND_TRUTH.yaml` (47 scenarios, written before the code), `harness.py`,
`INTERPRETATION.md`, `MEMORY.md`, `CONNECTIONS.md`, `DECISIONS.md`. Code: `cop_package.py` (Knowledge & Policy
Management section), `rules.py` (`knowledge_policy_management`, `_kp_questions`, `_knowledge_policy_management_legacy`),
`tools.py` (`t_assess_knowledge_policy_questions`), `kp_verifier.py`, `support.py` (`_policy_knowledge`), `graph.py`
(`INTERPRETED`), `profiles.py` (`PolicyDetail.recommendations`). Tests:
`tests/test_cop_package_knowledge_policy_management.py`. Skill: `.claude/skills/cops-knowledge-policy-management`.
