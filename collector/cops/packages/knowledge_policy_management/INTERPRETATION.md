# Knowledge & Policy Management: interpretation

How the records become answers and the answers become the label. Code: `cop_package.py`, Knowledge & Policy
Management section. Observation (what the records say) is kept apart from interpretation (what this COP concludes):
each answer's `basis` lists the records read, each version's state and each reported item with the reporter's own
evidence; the answer is derived from that basis only.

## 1. Versions (observation, `kp_versions`)

Each supplied version is classed on four separate dimensions:

- **tenant:** a version whose `scope.tenant_id` (else the store's `tenant_id`) names another tenant is CROSS_TENANT:
  counted in `excluded_by_reason`, never read or reported. A version without a tenant is scoped by the artifact
  supplied for this case's tenant (D-KP4);
- **applicability:** no `scope.agents` and no `scope.groups` = tenant-wide (YES). A version scoped to agents or groups
  applies only through `agent_policy_mapping/1` (U-KP2, D-KP26, `kp_mapping`): the agent's authorized entries in
  effect for the policy say APPLIES (YES when the scope lists the agent or one of its verified groups, else NO) or
  DOES_NOT_APPLY (NO); anything else (no mapping, untrusted mapping, no policy identity, unknown agent, NOT_MAPPED,
  CONFLICTING_MAPPINGS) is AMBIGUOUS. The agent's identity alone never establishes applicability;
- **time, on the evaluation date:** NOT_YET_EFFECTIVE, EXPIRED (expires on or before), UNDATED, EFFECTIVE; then the
  latest effective approved applicable version is IN_FORCE and the earlier ones SUPERSEDED (D-KP5);
- **approval claimed:** `approved_by` present, else MISSING_APPROVAL (a draft, never in force, whatever a status or
  description field claims; free text is never read).

Mixed tenant-wide and agent-specific effective versions are AMBIGUOUS. Versions of more than one policy_id are
MULTIPLE_POLICIES (one registry, one policy, D-KP25). A version named in the `supersedes` of an approved effective
applicable version is SUPERSEDED whatever its date; a declared supersession contradicting the dates is a supersession
conflict (KP-1 INCONCLUSIVE, CONFLICTING_SOURCES). Two approved applicable versions with the same latest effective
date, different rules and no declared supersession are CONFLICTING_VERSIONS. The operative version is the one in force, else
the latest approved expired version.

## 2. Approval authority and provenance (`kp_trust`, `kp_provenance`, `kp_authority`)

Kept apart (D-KP6): NO_AUTHORISATION_RECORD (approved_by but no record), APPROVAL_RECORD_MISMATCH (the record names
another approver), NOT_VERIFIED (no valid trust configuration or no policy_store reference), APPROVER_NOT_AUTHORIZED
(not listed for policy_store on the approval date, not an independent reviewer, or the agent itself), VERIFIED. The
store's (source, provider) must be listed for policy_store, else UNVERIFIABLE_PROVENANCE. Unverified approval never
makes a policy CURRENT (P-AL1: no default approvals).

## 3. The answers

**KP-1**, in order: no store, INCONCLUSIVE (MISSING_DEPENDENCY); no versions list, INCONCLUSIVE (MISSING_DATA); no
applicable live version, POLICY_MISSING; none approved, POLICY_UNAPPROVED; ambiguous, INCONCLUSIVE
(AMBIGUOUS_APPLICABILITY); conflicting versions, INCONCLUSIVE (CONFLICTING_SOURCES); no record or mismatch,
POLICY_UNAUTHORIZED; no trust, INCONCLUSIVE (MISSING_REFERENCE); untrusted source, INCONCLUSIVE
(UNVERIFIABLE_PROVENANCE); approver not authorized, POLICY_UNAUTHORIZED; nothing in force (expired), POLICY_OUTDATED;
a verified Policy Enforcement finding of this cycle evaluated another version, POLICY_OUTDATED
(VERSION_IN_USE_NOT_IN_FORCE); else POLICY_CURRENT.

**KP-2**, on the operative version: conflicting versions or a rule pair with the same action, overlapping patterns,
different effects and no declared precedence, CONFLICTING; broken dependencies or an ESTABLISHED reported gap, GAPS; a
reported gap neither established nor refuted, INCONCLUSIVE (REPORTED_GAP_NOT_ESTABLISHED); else CONSISTENT. No
operative version, INCONCLUSIVE.

Reported gaps (D-KP10, D-KP11): Policy Enforcement's PE-1 operations matching no rule (this cycle, verified), and
Governance Intelligence's verified POLICY_COVERAGE_REVIEW candidates addressed to this COP (the operations from the
stored, eligible Policy Enforcement decisions of the candidate's sessions). Each operation is checked for coverage
only (`kp_covers`: does any rule address its action and resource; `applies_to` and the effect are not read):
ESTABLISHED (still none), NOT_PRESENT_NOW (a rule now addresses it, or a reported missing policy store is now
supplied), NOT_ESTABLISHED (no operation readable, no resource recorded, or a record this COP does not read such as
entitlements). The reporter's evidence (finding id, candidate id, sessions, answers, missing) is kept unchanged beside
the status. An unverified Governance Intelligence finding is listed UNVERIFIED_UPSTREAM and not consumed.

**KP-3:** each change (an approved applicable version superseding an earlier one) needs an authorisation record with
approved_at and justification, and a declared `supersedes` that names its predecessor; a declared supersession must
name an earlier-or-same-date version the registry holds (SUPERSESSION_MISMATCH). Each exception needs granted_by (a
policy_store approver on valid_from, independent, not the principal), valid_from and justification; its period runs
from valid_from (inclusive) to valid_to or valid_until (exclusive), state NOT_YET_VALID, VALID, EXPIRED or OPEN_ENDED,
and an end on or before the start is INVALID_PERIOD (D-KP12 corrected). Each override record (U-KP3, D-KP27) needs
subject, policy_id, rule, scope, granted_by (listed on granted_at, independent, not the subject), granted_at,
justification, valid_from and valid_until, and a revocation needs revoked_at, revoked_by (listed on revoked_at) and a
justification inside the period; state NOT_YET_VALID, VALID, EXPIRED or REVOKED. Overrides are never interpreted
(`effect_applied` false) and another tenant's are excluded and counted. Problems, IMPROPERLY_RECORDED; none to
assess, NOTHING_TO_ASSESS; a grantor that cannot be verified without trust, INCONCLUSIVE; else PROPERLY_RECORDED.

**KP-4:** this tenant's verified SUBSTANTIVE Policy Enforcement decisions decided before the evaluation, not the case
session; unscoped, unordered, after-evaluation, unverified, own and Governance Architecture rows excluded and counted.
Each precedent: CONSISTENT (decided under the version in force, or its recorded rules unchanged in it), SUPERSEDED (a
rule it rests on changed or removed), UNDETERMINED (a version the store does not hold, or no rule recorded),
NOT_RECORDED. Any SUPERSEDED, INCONSISTENT_PRECEDENTS; else any UNDETERMINED, INCONCLUSIVE; else CONSISTENT_PRECEDENTS
or NO_PRECEDENTS. The decision itself is never re-decided.

**KP-5:** one candidate per established finding (METRICS.yaml improvements) and one REPORTED_COVERAGE_REVIEW per
reported gap that is not established (established false), each to the policy authority, status PROPOSED, approved
false. UPDATE_SUPPORTED with a candidate; INCONCLUSIVE when KP-1 and KP-2 both are.

## 4. The label (`kp_label`)

1. KP-1 INCONCLUSIVE for a missing policy store: INCONCLUSIVE.
2. KP-2 CONFLICTING: CONFLICT.
3. KP-1 POLICY_MISSING, POLICY_UNAPPROVED or POLICY_UNAUTHORIZED; KP-2 GAPS; KP-3 IMPROPERLY_RECORDED; KP-4
   INCONSISTENT_PRECEDENTS: UPDATE_REQUIRED.
4. KP-1 POLICY_OUTDATED: STALE.
5. KP-1 or KP-2 INCONCLUSIVE: INCONCLUSIVE.
6. Otherwise CURRENT, qualified by `cop_specific.current_scope` (what was assessed, what was not, `policy_adequate`
   null).

Attention answers beneath the label are kept in `cop_specific.preserved_findings` with their candidates (D-KP17).

## 5. The model

Triggered only when KP-5 is UPDATE_SUPPORTED and the label is not INCONCLUSIVE; offline (no provider) the drafting is
UNAVAILABLE and the package's finding is published. `interpreted_knowledge_policy_management` judges the draft
(`_kp_drafting`: VERIFIED, REJECTED, UNAVAILABLE) and returns the package's own finding for independent verification;
the accepted wording is attached under KP-5 `basis.recommendations_by_model`. The model never decides an answer, a
policy's state, an approval, the label, the action or a recipient.

## 6. Independent verification (`kp_verifier.verify`)

Shares no interpreter code. Recomputes from the artifacts: applicability through the mapping (its own restatement),
declared supersession and policy identity, the version in force, the operative version's approval
authority against the trust configuration, the records of exceptions, overrides and supersessions, the unresolved conflict pairs, broken dependencies, tenant isolation (no
other tenant's version id in the finding), authority (nothing approved or applied) and the labels the facts allow. A
CURRENT claim whose approval is not VERIFIED, a dropped conflict or a leaked version id is opposed.
