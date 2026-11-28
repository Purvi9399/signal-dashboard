# Workflow Orchestration: connections

## Upstream (current cycle)

| COP | Edge | What is read | How it counts |
|---|---|---|---|
| Runtime Monitoring | `specs.SPEC_CONSUMES` | the verified evidence status | the confidence scale (evidence_conf / 0.9); nothing else |
| Interaction Discovery | `specs.TOPOLOGY_CONSUMES` (D-WO9, new) | the verified finding's ID-2 basis links | WO-5 counts lanes whose link is RECORDED (parent_agent_id). INFERRED, INFERRED_AGAINST_TIME_ORDER and UNLINKED lanes are listed, never counted. Without a verified finding WO-5 cannot show excess (DELEGATION_NOT_VERIFIED) |

Interaction Discovery consumes Runtime Monitoring only, so the new edge forms no cycle. There is no feedback edge
into or out of this COP.

## Downstream (unchanged contracts)

| COP | What it reads | Effect |
|---|---|---|
| Behavior Analytics | a verified DRIFTING or UNEXPECTED_BRANCH (BA METRICS.yaml upstream altered) | BA-4 CONTEXT_ALTERED, label DRIFTING when BA-1 shows no pattern. STALLED and EXCESSIVE_DELEGATION are context to BA; BA measures the stall itself (STALL_NOT_LABELLED), so it is never counted twice. An INCONCLUSIVE reading is not verified and alters nothing |
| Incident Response | every label (IR METRICS.yaml upstream context) | context only: listed with its entities, never a ground |

Further recipients the workbook names (Anomaly Detection, Workload Optimization) and Incident Response as an input
are proposals, not wired (P-WO1, P-WO2).

## Memory

Through Context & Memory's retrieval contract only (MEMORY.md).
