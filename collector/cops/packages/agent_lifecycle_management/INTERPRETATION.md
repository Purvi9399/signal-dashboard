# Agent Lifecycle Management: interpretation

Observation (`observe_agent_lifecycle_management`) answers the four questions from the rows, the metrics, the
agent_registry artifact, this operator's earlier sessions and the consumed findings. Interpretation
(`decide_agent_lifecycle_management`, `al_label`) turns the answers into the label. No model is called (D-AL11).

## Observation

The registry (`al_registry`): MISSING (none), UNTRUSTED (not a record with an agents list, or an entry without an
agent), CONFLICTING (two entries for the agent that differ), NOT_REGISTERED (no entry) or REGISTERED, with its
provenance recorded.

The configuration (`al_configuration`), per dimension: the values in the session's undisputed rows, the values in
this operator's earlier sessions, the new values (for MCP servers access.first_seen_mcp's new_servers), and for each
value whether it is approved (in the entry's declared list, or an approved change for this agent), unapproved
(outside a declared list, no approved change), unchanged but unlisted (no declared list, seen before) or
undetermined (no declared list, no approved change, new or without history). The same is computed with the disputed
rows included.

| Question | Answer when |
|---|---|
| AL-1 | no operator INCONCLUSIVE (MISSING_DATA operator); no registry MISSING_REFERENCE; an invalid registry UNTRUSTED_REFERENCE; differing entries CONFLICTING_SOURCES; no entry NOT_REGISTERED; an entry org_id or team_id the session contradicts ORGANIZATION_MISMATCH; otherwise REGISTERED |
| AL-2 | AL-1 has no entry to compare with: INCONCLUSIVE (the reason of AL-1, or MISSING_REFERENCE agent_registry entry). The disputed rows change the answer: CONFLICTING_SOURCES. An unapproved value of mcp_servers, model or permission_mode UNAPPROVED_CONFIGURATION; an undetermined value INCONCLUSIVE (MISSING_REFERENCE approved_<list>); a new approved value APPROVED_CHANGE; otherwise WITHIN_APPROVED |
| AL-3 | as AL-2, for tool_version and machine (UNAPPROVED_ENVIRONMENT). Neither captured: INCONCLUSIVE (FIELD_NOT_CAPTURED). Connectivity (MCP servers added, Interaction Discovery's verified NEW_ROUTE) is recorded here and judged under AL-2 |
| AL-4 | always INCONCLUSIVE (MISSING_REFERENCE lifecycle_transition_policy); the entry's lifecycle_state, last_review and review_interval reported |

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
