# Governance Intelligence: connections

## Upstream, current cycle (`specs.SPEC_CONSUMES`, unchanged edges)

| COP | What is read | How it counts |
|---|---|---|
| Incident Response | its verified finding for the case session | a verified INCIDENT or WATCH is the case session's reading; its root is the upstream decision it cites (an INCIDENT on a VIOLATION adds an occurrence of the VIOLATION pattern, not a second pattern); an undecided reading feeds GI-4 |
| Recovery & Resilience | its verified finding for the case session | the same; PARTIAL_RECOVERY, FAILED_RECOVERY and IRREVERSIBLE are concerns, INCONCLUSIVE is undecided |
| Classification & Tagging | its verified finding | context only: the label is recorded, never a concern, never an occurrence |

Each is read by its own contract (its CONNECTIONS.md and label vocabulary); none is reinterpreted. A downstream
reading that cites another is correlated with it and never counted as independent confirmation.

## Upstream, earlier cycles (the decision store)

The decisions every accepted COP published for earlier sessions of this tenant (INTERPRETATION.md section 1). This is
previous-cycle evidence read from storage; it is not a graph edge and adds none. This COP's own decisions and those of
its consumers (Knowledge & Policy Management, Governance Architecture) are not read, so there is no cycle through
storage either.

## Downstream (`specs.SPEC_CONSUMES`, unchanged edges)

| COP | What it reads | Effect |
|---|---|---|
| Governance Architecture | the verified finding (legacy rule: `verified(upstream, "governance_intelligence", "BLIND_SPOT")`) | with a verified BLIND_SPOT, a gap is STRUCTURAL_CHANGE_RECOMMENDED; without it, GAP. Demonstrated in the harness (downstream_governance_architecture) |
| Knowledge & Policy Management | nothing yet: its legacy rule reads no Governance Intelligence finding | none on its label (harness downstream_knowledge_policy). This COP names it as the recipient of POLICY_COVERAGE_REVIEW candidates; reading them is for the Knowledge & Policy Management package (I-GI2) |

`recipients` (triage) is unchanged: BLIND_SPOT requests COP support from Governance Architecture.

The workbook (many-to-many row 16) also names Risk Mitigation as a recipient. It is not wired: it is not in
`specs.SPEC_CONSUMES`, adding it would change the accepted Risk Mitigation package's inputs, and Risk Mitigation's
decisions are evidence this COP reads in later cycles, so a Risk Mitigation reading built on this COP's conclusion
would come back to this COP as if it were independent evidence. It stays a proposal for purvi (I-GI3).

## Topology

Unchanged: `specs.SPEC_CONSUMES`, `TOPOLOGY_CONSUMES` and `FEEDBACK` are not edited, the graph stays acyclic
(harness topology). `docs/cops/cops_topology.json` is the diagram and is unchanged.

## Enterprise reference data (revision 2)

| Artifact | Use |
|---|---|
| `agent_team_mapping/1` | team attribution for GI-2, only when verified against `reference_trust/1` (D-GI22) |
| `reference_trust/1` | the trust configuration Agent Lifecycle Management already reads (P-AL1); its `agent_team_mapping` entry names the trusted source and the enterprise administrator who approves the mapping |

Agent Lifecycle Management's verified AL-1 answer, read from the decision store, can contradict a session's identity
(D-GI23). That is earlier-cycle evidence read from storage, not a new edge.

## Downstream: preserved concerns

Downstream COPs and later cycles read `cop_specific.preserved_concerns` from the persisted finding: a verified
recurring pattern beneath a BLIND_SPOT is never lost to label precedence (D-GI24). Governance Architecture's legacy
rule reads only the label; reading the preserved concerns belongs to its own package.

## Memory

Through Context & Memory's retrieval contract only (MEMORY.md).
