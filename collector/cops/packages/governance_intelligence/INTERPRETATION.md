# Governance Intelligence: interpretation

Observation first, then the answers, then the label. The answers rest only on what is listed in their basis; the
label is derived only from the answers (D-GI15). Nothing here re-decides another COP's decision.

## 1. The ledger (observation)

`cop_package.gi_ledger` reads the decision store rows and classes each one. A row is eligible when:

| Check | Excluded as |
|---|---|
| tenant_id equals the case tenant | another tenant: never read, never reported (only a count of zero is possible) |
| tenant_id present | UNSCOPED |
| decided_at present | UNORDERED |
| decided_at not after the evaluation time (case.computed_at) | AFTER_EVALUATION |
| session is not the case session (that session is read from the current cycle) | CURRENT_SESSION |
| COP is not this COP | OWN_DECISION (a previous governance conclusion is never evidence for a new one) |
| COP is not Knowledge & Policy Management or Governance Architecture | DOWNSTREAM_CYCLE (they read this COP) |
| a concern label has status SUBSTANTIVE | INCONSISTENT_ROW |

No window is applied: every eligible decision is read and the earliest and latest decided_at are reported (U-GI2).
Free text (rationale, notes, instructions, unknown fields) is never read; only cop, session_id, run_id, tenant_id,
interpretation, decision_status, verified, decided_at, evidence_refs, upstream_decisions and the finding's claims,
basis and answers.

Each eligible row is classed by its producer's own vocabulary (METRICS.yaml `vocabulary`):

| Class | Meaning | Counts toward |
|---|---|---|
| concern | the producer's attention label (e.g. PE VIOLATION, IR INCIDENT, RK MATERIAL) | GI-1, GI-2 when verified |
| quiet | the producer's quiet label | nothing (coverage only) |
| undecided | INCONCLUSIVE, INDETERMINATE, UNCERTAIN, INSUFFICIENT_EVIDENCE | GI-4 |
| evidence_quality | Runtime Monitoring DEGRADED or INSUFFICIENT | GI-4 (INSUFFICIENT), GI-3 series |
| change | an approved change (Agent Lifecycle Management CHANGED) | nothing: an approved change is not a concern |
| context | Classification & Tagging and Context & Memory labels | nothing |

A concern counts only when verified and SUBSTANTIVE. A SUBSTANTIVE unverified concern is UNVERIFIED (listed). A row
REJECTED_BY_VERIFIER is REJECTED (listed; neither a concern nor an undecided reading). Several rows of one COP for one
session with the same label are one reading (REPEATED_REPRESENTATION); with different verified labels the reading is
DISPUTED and not counted.

## 2. Events and patterns (aggregation)

`cop_package.gi_events` groups the verified concern readings of one session into events. Two readings are one event
when they share a source item (an observable, metric or proposed operation, as `cop_package.rk_source_items` reads
them) or when one cites the other's finding (claims `finding:<id>`, or upstream_decisions). Within an event, the
reading of the earliest producer in `specs.topological_order` is the root; the others are correlated readings
(`counted: false`). So a VIOLATION, the INCIDENT that cites it and the MATERIAL risk that cites the INCIDENT are one
event with root Policy Enforcement VIOLATION, and Anomaly Detection and Behavior Analytics reading the same row are
one event.

An event is not counted when:
- it shares an observable with an event of another session (REPLAYED_EVENT: one event represented twice);
- no reading in it names a source item (INDEPENDENCE_NOT_SHOWN: independence cannot be shown);
- every observable it cites rests on rows the collectors dispute (DISPUTED_EVIDENCE).

`cop_package.gi_patterns` groups events by root (cop, label). A pattern's counted occurrences are its counted events,
one per session. Several COPs interpreting the same evidence therefore give one occurrence, never several.

## 3. The answers

GI-1 (patterns):
- RECURRING_PATTERN: some pattern has counted occurrences in two or more sessions (U-GI1);
- ISOLATED_FINDINGS: counted concerns exist, none recurs;
- NO_VERIFIED_CONCERN: no counted concern;
- INCONCLUSIVE: no store (MISSING_DEPENDENCY); no eligible row of another session (INSUFFICIENT_HISTORY); or
  RECURRING_PATTERN would follow only if disputed readings, disputed evidence, unverified observations or events whose
  independence is not shown were counted (CONFLICTING_SOURCES, UNVERIFIED_OBSERVATION, INDEPENDENCE_NOT_SHOWN). Such
  material is listed, never counted.

GI-2 (concentration), only for recurring patterns (revision 2, purvi U-GI4, D-GI22, D-GI23):
- Agent: the identity the collectors recorded on the session's undisputed rows (operator_email, else
  operator_username). It is used only when those rows name exactly one identity and no verified Agent Lifecycle
  Management decision for that session answers AL-1 NOT_REGISTERED or ORGANIZATION_MISMATCH. Two identities, or a
  contradicting ALM decision, is CONFLICTING_SOURCES; no identity or a session not fetched is MISSING_DATA. A counted
  session that is not attributable makes GI-2 INCONCLUSIVE.
- Team: only from an `agent_team_mapping/1` reference verified against `reference_trust/1` (its agent_team_mapping
  entry lists the mapping's source and provider and its approver with role enterprise_administrator, effective on
  approved_at; the approver an independent reviewer; the evaluation date inside the mapping's effective period),
  the rule Agent Lifecycle Management applies to its registry. The rows' team_id is never a team attribution.
  Without a verified mapping the team dimension is not assessed (`team_reference` MISSING, or UNTRUSTED with its
  problems) and no team concentration is claimed. No mapping is shipped; none is invented.
CONCENTRATED when every counted session of a recurring pattern belongs to one attributed agent, or one mapped team,
and the eligible history holds another agent (mapped team) to compare with; DISTRIBUTED when no assessed dimension
concentrates; NO_RECURRING_CONCERN when GI-1 is not RECURRING_PATTERN. INCONCLUSIVE also when only one agent is in the
history and no verified mapping gives another team (NOT_COMPARABLE: legitimate variation cannot be told from
concentration). CONCENTRATED does not establish that the variation is illegitimate (`legitimacy: NOT_ESTABLISHED`).
Workflows and resources are not assessed: no workflow identifier or resource ownership record exists (U-GI4).

GI-3 (trend): always INCONCLUSIVE (MISSING_REFERENCE trend_method, U-GI3). The basis lists the verified readings in
decided_at order per class (incident, risk, policy, evidence_quality, governance) so a reviewer can see the series;
no direction is stated.

GI-4 (blind spots): a blind spot is
- undecidable: one COP undecided for the same missing requirement (missing dependency or reason) in two or more
  sessions;
- evidence_quality: Runtime Monitoring verified INSUFFICIENT in two or more sessions;
- policy_coverage: Policy Enforcement with no applicable policy in two or more sessions (missing policy_store or
  entitlements, or a PE answer POLICY_PARTIALLY_APPLIES, BOUNDARY_NOT_DEFINED or NEW_ROUTES_UNDECIDED). Read by PE's
  contract: a missing entitlement record counts only where it applies; where PE-1's basis states no MCP server was
  used, the `entitlements` entry the legacy tool always lists is not a gap (D-GI21).
BLIND_SPOT or COVERED; INCONCLUSIVE as GI-1 for a missing store or history. One undecided session is not a blind spot.

GI-5 (improvements): one candidate per supported finding (METRICS.yaml `improvements`): COVERAGE_REVIEW to Governance
Architecture (a blind spot), POLICY_COVERAGE_REVIEW to Knowledge & Policy Management (a policy coverage blind spot),
RECURRING_CONCERN_REVIEW and ENTITY_REVIEW to the governance owner. IMPROVEMENTS_SUPPORTED with a candidate, else
NONE_SUPPORTED; INCONCLUSIVE when GI-1 and GI-4 both are. Each candidate cites the pattern or blind spot it rests on.

## 4. The label

In this order: GI-1 and GI-4 INCONCLUSIVE -> INCONCLUSIVE; GI-4 BLIND_SPOT -> BLIND_SPOT; GI-2 CONCENTRATED ->
CONCENTRATED; GI-1 RECURRING_PATTERN -> RECURRING; GI-1 or GI-4 INCONCLUSIVE -> INCONCLUSIVE; otherwise NO_PATTERN.
The other attention findings stay in the answers (a BLIND_SPOT finding still records a recurring pattern,
`also_recurring`).

Preservation (purvi U-GI9, D-GI24): the label order is kept (BLIND_SPOT over CONCENTRATED over RECURRING), but a
verified recurring pattern beneath BLIND_SPOT or CONCENTRATED, and a concentration beneath BLIND_SPOT, is never
dropped: it stays in its question's answer, in a claim of the finding (its counted sessions), in
`cop_specific.preserved_concerns` with the decision and finding ids it rests on and its own GI-5 candidate (persisted
in cop_decisions, so downstream COPs and later cycles read it), and in the memory payload. The independent verifier
opposes a finding that drops one (check recurring_preserved).

NO_PATTERN is qualified in `cop_specific.no_pattern_scope`: the answers, the sessions, tenants and COPs read, the
excluded rows by reason, GI-3 not assessed, workflows and resources not assessed and the NOT_CALCULATED metrics. It
never claims that governance is sound.

## 5. Current cycle

The case session's own readings come from the current cycle, not from the store: Incident Response and Recovery &
Resilience findings (verified concerns count, undecided readings feed GI-4, the same classes as above) and
Classification & Tagging (context only). A current-cycle finding's root is resolved from the upstream decisions it
cites, as that finding records them, so an INCIDENT that cites a VIOLATION adds one occurrence of the VIOLATION
pattern and not a second pattern.

## 6. The model

Only when GI-5 is IMPROVEMENTS_SUPPORTED and the label is not INCONCLUSIVE. The model drafts wording for the
package's candidates. `interpreted_governance_intelligence` reads back only detail.recommendations for known
candidate ids, at most 600 characters each, and only when the model's label and action equal the package's.
Otherwise the drafting is DRAFTING_REJECTED (or DRAFTING_UNAVAILABLE without a provider) and the package's finding is
published on its own. The independent verifier checks the package's answers either way.
