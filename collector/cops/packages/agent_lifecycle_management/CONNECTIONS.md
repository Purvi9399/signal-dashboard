# Agent Lifecycle Management: connections

## Upstream (current cycle, unchanged edges)

| COP | Edge | What is read | How it counts |
|---|---|---|---|
| Runtime Monitoring | `specs.SPEC_CONSUMES` | the verified evidence status | the confidence scale (evidence_conf / 0.9); a verified INSUFFICIENT withholds UNCHANGED (TELEMETRY_INSUFFICIENT) |
| Interaction Discovery | `specs.SPEC_CONSUMES` | a verified NEW_ROUTE finding: ID-3's new routes and new MCP servers | the connectivity change input (ID's CONNECTIONS.md): recorded in AL-3 `basis.connectivity.interaction_discovery` and in upstream_used, `counted: false`. It rests on the same mcp_server rows as AL-2's comparison and access.first_seen_mcp, so it never decides or changes an answer. Any other ID finding is not used |

Interaction Discovery consumes Runtime Monitoring only, so there is no cycle.

## Downstream (unchanged)

| COP | What it reads | Effect |
|---|---|---|
| Policy Enforcement | nothing (its CONNECTIONS.md: "not read by this package"; VS-01 counts it as context) | none |
| Classification & Tagging | the verified finding, as context (its CONNECTIONS.md) | none on its label |

`recipients` is empty. The workbook's coordination entries (Interaction Discovery, Runtime Monitoring, Audit &
Traceability, Governance Architecture; many-to-many row 22) are not wired: Interaction Discovery and Runtime
Monitoring are this COP's inputs (a cycle), Audit & Traceability does not consume it, and Governance Architecture is
not built.

## Topology document

`docs/cops/cops_topology.json` is the diagram, not the runtime graph, and is unchanged.

## Memory

Through Context & Memory's retrieval contract only (MEMORY.md).
