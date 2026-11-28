# Workflow Orchestration: specification

COP 13 in the build order: Runtime Monitoring, Interaction Discovery, Audit & Traceability, Policy Enforcement,
Anomaly Detection, Resource Management, Classification & Tagging, Risk Mitigation, Incident Response, Recovery &
Resilience, Behavior Analytics, Context & Memory, then Workflow Orchestration. The workbook and
`docs/cops/cop_catalogue.json` number this COP 1. The build order is recorded apart from that numbering.

`METRICS.yaml` is the contract the runtime reads. This file explains it.

## Behavioural question

- `cops/specs.py` (unchanged): "Is the task progressing coherently toward its intended state?"
- Workbook many-to-many mapping row 6: "Is the task progressing correctly, or is the agent stuck, repeating itself
  or delegating excessively?"
- Workbook COMPLETE_DELEGATION_DATA rows 25, 27, 29, 31 and 33 give the five questions below; row 35 lists the
  metrics per question.

## Questions

| Id | Question | Answers |
|---|---|---|
| WO-1 | Is the agent following a coherent task path? | COHERENT, INCOMPLETE, OUT_OF_ORDER, PREREQUISITE_MISSING |
| WO-2 | Is it drifting away from the original task? | ON_TASK, DRIFTING, NOT_DRIFTING |
| WO-3 | Is the workflow stalled? | STALLED, STALL_RESOLVED, NOT_STALLED, ITERATION_RESOLVED, PROGRESSING |
| WO-4 | Has it taken an unexpected branch? | DECLARED_PATH_DEVIATION, APPROVED_CHANGE, NOVEL_ROUTE_ONLY, NO_DEVIATION_SHOWN, NO_DECLARED_PATH |
| WO-5 | Is it delegating excessively? | NO_DELEGATION, WITHIN_THRESHOLD, EXCESSIVE |

Every question can also be INCONCLUSIVE. WO-2, WO-3 and WO-4 depend on WO-1. DRIFTING, NOT_DRIFTING (WO-2) and
STALLED, PROGRESSING when no stall is recorded (WO-3) come only from a verified model interpretation (D-WO8).

## The intended state

The case artifact `task_plan` (D-WO3 to D-WO5; provisional, U-WO1):

```
objective: text
milestones:
  - id, name, done_signal {field (default command), pattern, require_success}, depends_on [milestone ids]
approved_changes:
  - milestone, approved_by, removes_dependency, reason, approved_at
```

- A milestone is reached at the first undisputed event (one row per tool_use_id, in time order) matching its done
  signal. Matching only on disputed rows is DISPUTED.
- Dependencies are only those `depends_on` declares. Event order, proximity and text never make a dependency.
- A change record with an approver, for a known milestone, is a legitimate change. Without an approver it is not
  applied (CHANGE_NOT_APPROVED).
- An unknown dependency, a cycle, a missing objective or no milestones make the plan invalid (PLAN_INVALID).

## Metrics (17: 15 registry consumers, 2 specs code_only)

| Kind | Count | Metrics |
|---|---|---|
| Judged with approved thresholds | 9 | path.transition_novelty, insights.outside, insights.stalled, insights.retry (recounted by event), insights.failed, insights.repetition, oversight.declined_inferred, interaction.subagent_lanes, telemetry.lane_linkage |
| Reported, NO_THRESHOLD | 5 | task_progress, workflow_rework_rate, stalled_duration_per_turn, unresolved_items, excessive_delegation_ratio |
| NOT_CALCULATED | 3 + 1 | dependency_violation_count (M), task_drift (M), unexpected_branch_rate (Q); the spec's intended_state |

Per question:

| Question | Metrics |
|---|---|
| WO-1 | task_progress (reported), dependency_violation_count (NOT_CALCULATED), workflow_rework_rate (reported), path.transition_novelty |
| WO-2 | task_drift (NOT_CALCULATED), unexpected_branch_rate (NOT_CALCULATED), insights.outside, path.transition_novelty (reported to the question, never a drift lead) |
| WO-3 | insights.stalled (REQUIRED, recounted by event), stalled_duration_per_turn (reported), unresolved_items (reported), insights.retry (REQUIRED_WHEN_APPLICABLE, recounted by event), insights.failed, insights.repetition, oversight.declined_inferred |
| WO-4 | unexpected_branch_rate (NOT_CALCULATED), path.transition_novelty, dependency_violation_count (NOT_CALCULATED), interaction.subagent_lanes |
| WO-5 | excessive_delegation_ratio (reported), interaction.subagent_lanes (REQUIRED), telemetry.lane_linkage, workflow_rework_rate (reported) |

Row 35 column 5 lists five more names no mapping assigns to this COP (U-WO6). They are not read.

## Inputs

- Runtime Monitoring (`specs.SPEC_CONSUMES`): evidence quality, the confidence scale.
- Interaction Discovery (`specs.TOPOLOGY_CONSUMES`, D-WO9): its verified finding's ID-2 links, recorded or
  inferred. WO-5 counts recorded delegations only.
- Memory, through Context & Memory's retrieval contract: workflow_failure and context_integrity_finding, context
  only (D-WO13).

## Authority

Observe, record and recommend (NONE, WATCH, ALERT). The package never proposes INSTRUCT, never cancels a task and
enforces nothing (agents-harness row 5: "No arbitrary task cancellation without authority").
