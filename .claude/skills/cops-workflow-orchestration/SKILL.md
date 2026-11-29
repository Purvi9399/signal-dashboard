---
name: cops-workflow-orchestration
description: Maintain or extend the Workflow Orchestration COP package (collector/cops/packages/workflow_orchestration) in signal-dashboard; use when changing its questions, metrics, task-plan contract, milestone or dependency logic, stall recount, delegation counting, the model trigger or read-back, the Interaction Discovery input, workflow_failure memory, downstream consumption, harness or ground truth.
---

# Workflow Orchestration COP package

These are maintenance instructions for Claude Code. They are not the runtime's source of truth. The runtime reads
`collector/cops/packages/workflow_orchestration/METRICS.yaml`, validated by `cop_package.validate`.

This is COP 13 in the build order. The workbook and `docs/cops/cop_catalogue.json` number it 1. Never infer build
order from that numbering.

## Where things are

- **Contract:** `METRICS.yaml` holds:
  - the five questions WO-1 to WO-5 (workbook COMPLETE_DELEGATION_DATA rows 25 to 33; metrics row 35);
  - the 17-metric mapping (9 judged, 5 reported with NO_THRESHOLD, 3 NOT_CALCULATED) and `not_calculated`
    (intended_state);
  - `task_plan` (the provisional plan contract), `upstream`, `labels`, `interpretations`, `severity`,
    `confidence`, `responses`, `model_role`, `deviation_states` and `operations`.
- **Explanations:** `SPEC.md`, `INTERPRETATION.md`, `MEMORY.md`, `CONNECTIONS.md` and `DECISIONS.md`.
- **Ground truth:** `GROUND_TRUTH.yaml` (40 scenarios). The harness is `harness.py`.
- **Answers and label:** `collector/cops/runtime/cop_package.py`, Workflow Orchestration section: `wo_plan`,
  `wo_milestones`, `wo_order`, `_wo1` to `_wo5`, `observe_workflow_orchestration`,
  `assess_workflow_orchestration`, `wo_label`, `decide_workflow_orchestration`, `_wo_limitations`,
  `interpreted_workflow_orchestration`, `_wo_approval_pending`, and the premise `wo_legitimacy`. The independent
  verifier is `collector/cops/runtime/wo_verifier.py`; it must never import or call the interpreter (U-WO11).
- **Rule:** `rules.workflow_orchestration` computes the legacy reading (`_workflow_orchestration_legacy`, kept in
  `cop_specific.legacy_reading`), then `_wo_questions` applies the package's decision, or leaves the legacy reading
  as the baseline when the model must interpret.
- **Tool:** `tools.t_assess_workflow_questions`, last in `DETERMINISTIC_TOOLS["workflow_orchestration"]`.
- **Model read-back:** `graph.INTERPRETED["workflow_orchestration"]`.
- **Verification profile:** `runtime/support.py` `_workflow` (D-WO16).
- **Edge:** `specs.TOPOLOGY_CONSUMES["workflow_orchestration"] = ("interaction_discovery",)`; documented in
  `docs/cops/cops_topology.json`.

## Rules that must hold

1. Dependencies come only from the plan's `depends_on`. Never infer a dependency, a handoff or a branch from event
   order, proximity or text.
2. A novel route, an extra tool call or a delay is never a deviation, a drift lead or a stall. Only a declared
   prerequisite missed or reversed is an unexpected branch, and an approved change (approver named) covers it.
3. Stalls and retries are counted over distinct, undisputed events. `signal_metrics` is unchanged; the central
   deduplication (U-BA1, I-WO2) is a separate decision.
4. WO-5 counts only delegations Interaction Discovery's verified finding records (parent_agent_id). Inferred and
   unlinked lanes are listed, never counted.
5. The model is consulted only when WO-2 or WO-3 waits for interpretation and no deterministic question decided
   STALLED, UNEXPECTED_BRANCH or EXCESSIVE_DELEGATION. Its label is read back only into the question that accepts
   it; the label is recomputed; anything else is INCONCLUSIVE with the rejected candidate kept.
6. Memory is read through Context & Memory's retrieval contract and is context only. Never ask Context & Memory to
   detect drift, context loss or contradictions.
7. Actions stay NONE, WATCH or ALERT. The package never proposes INSTRUCT, cancels a task or enforces anything.
8. Never edit GROUND_TRUTH.yaml to match an output. A correction is marked in the harness and in DECISIONS.md
   (C-WO1, C-WO2). `superseded:` is only for purvi-approved semantics.
9. Do not regenerate deployment-facing dashboard exports for a package change (I-WO1).

## Checks to run after a change

```
cd collector && python3 -m cops.packages.workflow_orchestration.harness
python3 -m pytest tests/test_cop_package_workflow_orchestration.py tests/test_cop_influence.py -q
```

Then every accepted COP harness, the full suite, the evaluation and the bench, sequentially. After the evaluation
and bench, restore `docs/cops/evaluation/RESULTS.md`, `results.json` and `test_bench_results.json` with git checkout.
No real model is called without purvi's explicit approval; scripted replies are labelled SIMULATED.
