# Workflow Orchestration: interpretation

Observation (`observe_workflow_orchestration`) answers the five questions from the metrics, the rows, the task plan
and the consumed findings. Interpretation (`decide_workflow_orchestration`, `wo_label`) turns the answers into the
label. The model, when it is consulted, answers one or both of WO-2 and WO-3; its answer is read back into those
questions only and the label is recomputed (`interpreted_workflow_orchestration`).

## Observation

| Question | Answer when |
|---|---|
| WO-1 | no or invalid plan INCONCLUSIVE; a reached milestone with a declared prerequisite never reached PREREQUISITE_MISSING, or reached later OUT_OF_ORDER; a check needing a missing timestamp or a disputed milestone INCONCLUSIVE; a violation an approved change covers does not count; every milestone reached COHERENT; otherwise INCOMPLETE |
| WO-2 | no or invalid plan INCONCLUSIVE; a drift lead (a milestone unreached or disputed, or insights.outside EXCEPTION/CRITICAL) INCONCLUSIVE with INTERPRETATION_REQUIRED; otherwise ON_TASK |
| WO-3 | stall events (distinct undisputed rows with hung_seconds) in a deviation state of insights.stalled: STALLED, unless the tool cannot show approvals (INCONCLUSIVE, APPROVALS_NOT_VISIBLE) or every milestone of a valid plan was reached after the last stall (STALL_RESOLVED). A stall only on disputed rows INCONCLUSIVE. No stall: recounted insights.retry or insights.repetition in a deviation state is a no-progress lead; with every milestone reached ITERATION_RESOLVED, with one unreached INCONCLUSIVE (INTERPRETATION_REQUIRED), without a plan INCONCLUSIVE; no lead NOT_STALLED |
| WO-4 | WO-1 PREREQUISITE_MISSING or OUT_OF_ORDER DECLARED_PATH_DEVIATION; invalid plan or an unverifiable ordering INCONCLUSIVE; every violation covered by an approved change APPROVED_CHANGE; path.transition_novelty in a deviation state NOVEL_ROUTE_ONLY; with dependencies declared NO_DEVIATION_SHOWN; none declared NO_DECLARED_PATH |
| WO-5 | no subagent lane NO_DELEGATION; interaction.subagent_lanes within its limits WITHIN_THRESHOLD; in a deviation state EXCESSIVE only when the delegations Interaction Discovery's verified finding records are themselves in a deviation state; otherwise INCONCLUSIVE (DELEGATION_NOT_VERIFIED) |

A novel route, an extra tool call and a delay are never a deviation, a drift lead or a stall. Events close in time
are never a dependency or a handoff.

## Label

In order:

1. WO-3 STALLED: STALLED (severity from the recounted stall state, or from the no-progress lead when the model
   concluded it; 0.8; ALERT).
2. WO-4 DECLARED_PATH_DEVIATION: UNEXPECTED_BRANCH (LOW, 0.7, ALERT).
3. WO-5 EXCESSIVE: EXCESSIVE_DELEGATION (severity from the verified-lane state, 0.7, WATCH).
4. WO-2 DRIFTING: DRIFTING (LOW, 0.6, WATCH).
5. WO-2 or WO-3 waiting for interpretation: the model is consulted. Without a verified interpretation:
   INCONCLUSIVE.
6. NORMAL (NONE, 0.75, NONE) when WO-1 is COHERENT (or INCOMPLETE with a verified NOT_DRIFTING and PROGRESSING),
   WO-2 ON_TASK or NOT_DRIFTING, WO-3 NOT_STALLED, STALL_RESOLVED, ITERATION_RESOLVED or PROGRESSING, WO-4 not a
   deviation and not INCONCLUSIVE, WO-5 NO_DELEGATION or WITHIN_THRESHOLD.
7. Otherwise INCONCLUSIVE (0.0, WATCH).

Confidence is scaled by min(1, evidence_conf / 0.9) from Runtime Monitoring's verified finding.

## The model (D-WO8)

Trigger: WO-2 or WO-3 is INCONCLUSIVE with INTERPRETATION_REQUIRED and no deterministic question decided STALLED,
UNEXPECTED_BRANCH or EXCESSIVE_DELEGATION. Then `cop_specific.decided_without_model` is false and the graph runs the
LLM loop; otherwise the stop reason is `decided_by_package_without_model`. Offline, or without COPS_LLM_LIVE=1 and
COPS_LLM_DATA_APPROVED=1, no provider is called and the finding stays INCONCLUSIVE.

Read-back: WO-2 accepts DRIFTING (DRIFTING) and NORMAL (NOT_DRIFTING); WO-3 accepts STALLED (STALLED) and NORMAL
(PROGRESSING). A label is written only into the pending question that accepts it. The label is recomputed from the
five answers. A model label that no pending question accepts, or that the recomputed answers do not give, makes the
finding INCONCLUSIVE with the label kept as `rejected_candidate`.

## Verification

The independent verifier (`runtime/wo_verifier.py`, U-WO11) shares no code with this interpreter. It re-derives the
workflow evidence, the milestone ordering, the dependencies and the authorised plan changes from the raw events and
the task plan. It compares them with the finding's claims, then checks the label against the derived facts.
VS-01 grades the finding on that check (`workflow_independent_check`, required) together with the milestones, the
transitions and the metrics (`support.py` `_workflow`). A failed check opposes the reading.
