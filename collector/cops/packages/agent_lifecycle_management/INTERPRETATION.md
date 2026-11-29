# Agent Lifecycle Management: interpretation

Observation (`observe_agent_lifecycle_management`) answers the four questions from the rows, the metrics, the
agent_registry artifact, this operator's earlier sessions and the consumed findings. Interpretation
(`decide_agent_lifecycle_management`, `al_label`) turns the answers into the label. No model is called (D-AL11).

## Observation

The registry (`al_registry`, revision 2, purvi 2026-11-29, U-AL1): MISSING (none); UNTRUSTED when it is not a record
with an agents list or an entry has no agent (MALFORMED), or when its agent_registry/1 provenance is not verified
against the trust configuration `reference_trust` (`al_trust`, `al_verify_reference`: NO_PROVENANCE,
INCOMPLETE_CONTRACT, UNSUPPORTED_VERSION, NOT_APPROVED, TRUST_NOT_CONFIGURED, TRUST_NOT_VALID, SOURCE_NOT_TRUSTED,
APPROVER_NOT_AUTHORIZED, APPROVER_NOT_INDEPENDENT, SELF_APPROVAL, OUTSIDE_EFFECTIVE_PERIOD); CONFLICTING (two entries
for the agent that differ); NOT_REGISTERED (no entry) or REGISTERED. Only a verified registry can approve a value,
show an agent absent or clear it UNCHANGED.

Each approved change of the agent is verified (`al_verify_change`, U-AL2): its approver is listed in the trust
configuration as a change approver for agent_registry (for the field, when fields are listed) on its approval date,
is an independent reviewer and not the agent, and the approval is dated on or before the session. Otherwise it is
unverified (NOT_ATTRIBUTED, NOT_DATED, AFTER_SESSION, APPROVER_NOT_AUTHORIZED, APPROVER_NOT_INDEPENDENT,
SELF_APPROVAL, TRUST_NOT_CONFIGURED, TRUST_NOT_VALID): it approves nothing.

The lifecycle transition policy (`al_lifecycle_policy`, U-AL3): MISSING, UNTRUSTED (provenance not verified, approver
not listed as enterprise_administrator, or the contract incomplete) or VALID. A VALID policy is recorded and never
activated.

The configuration (`al_configuration`), per dimension: the values in the session's undisputed rows, the values in
this operator's earlier sessions, the new values (for MCP servers access.first_seen_mcp's new_servers), and for each
value whether it is approved (in the entry's declared list, or a verified approved change for this agent),
unapproved (outside a declared list, no approved change at all), unchanged but unlisted (no declared list, seen
before) or undetermined (no declared list, no verified approval, new or without history; or named only by an
unverified approval: the missing authorization is not evidence of drift, U-AL2). An empty declared list is an
allowlist; an absent one is not declared (U-AL4). The same is computed with the disputed
rows included.

| Question | Answer when |
|---|---|
| AL-1 | no operator INCONCLUSIVE (MISSING_DATA operator); no registry MISSING_REFERENCE; an invalid or unverified registry UNTRUSTED_REFERENCE; differing entries CONFLICTING_SOURCES; no entry NOT_REGISTERED; an entry org_id or team_id the session contradicts ORGANIZATION_MISMATCH; otherwise REGISTERED |
| AL-2 | AL-1 has no entry to compare with: INCONCLUSIVE (the reason of AL-1, or MISSING_REFERENCE agent_registry entry). The disputed rows change the answer: CONFLICTING_SOURCES. An unapproved value of mcp_servers, model or permission_mode UNAPPROVED_CONFIGURATION; an undetermined value INCONCLUSIVE (MISSING_REFERENCE approved_<list>, or UNVERIFIED_APPROVAL approved_changes); a new approved value APPROVED_CHANGE; otherwise WITHIN_APPROVED |
| AL-3 | as AL-2, for tool_version and machine (UNAPPROVED_ENVIRONMENT). Neither captured: INCONCLUSIVE (FIELD_NOT_CAPTURED). Connectivity (MCP servers added, Interaction Discovery's verified NEW_ROUTE) is recorded here and judged under AL-2 |
| AL-4 | always INCONCLUSIVE: no policy MISSING_REFERENCE lifecycle_transition_policy; an unverified or incomplete one UNTRUSTED_REFERENCE; a valid one POLICY_NOT_ACTIVATED (U-AL3). The entry's lifecycle_state, last_review and review_interval reported |

A permission change, a version change, a new machine, a new server or a new route is never by itself a drift: only a
value outside what the registry approves is.

## Label

In order:

1. AL-1 NOT_REGISTERED: NEW (MEDIUM, 0.85, ALERT).
2. AL-1 ORGANIZATION_MISMATCH, AL-2 UNAPPROVED_CONFIGURATION or AL-3 UNAPPROVED_ENVIRONMENT: DRIFTED (MEDIUM, 0.85,
   ALERT).
3. AL-1 not REGISTERED, or AL-2 or AL-3 INCONCLUSIVE for a reason other than FIELD_NOT_CAPTURED: INCONCLUSIVE (0.0,
   WATCH).
4. AL-2 or AL-3 APPROVED_CHANGE: CHANGED (LOW, 0.8, WATCH).
5. Runtime Monitoring verified INSUFFICIENT, or the entry records a lifecycle_state: INCONCLUSIVE.
6. Otherwise UNCHANGED (NONE, 0.85, NONE), qualified by `unchanged_scope`.

Confidence is scaled by min(1, evidence_conf / 0.9). INACTIVE and RETIRED are unreachable (METRICS.yaml unreachable).

## Verification

The independent verifier (`runtime/al_verifier.py`) shares no code with this interpreter. It re-derives the operator,
the registry entry, each dimension's values, the earlier values, the unapproved and the new values from the raw rows
and the agent_registry artifact, compares them with the finding's claims (`identity`, `registry_entry`,
`unapproved`, `new_values`) and checks the label against them (`label_consistency`). VS-01 grades the finding on that
check (`lifecycle_independent_check`, required) with the registry record, access.first_seen_mcp and memory
(`support._lifecycle`). Interaction Discovery is not a VS-01 component: it is correlated with AL-2 (D-AL14). A failed check opposes the reading.
