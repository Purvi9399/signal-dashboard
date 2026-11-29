---
name: cops-workload-optimization
description: Maintain or extend the Workload Optimization COP package (collector/cops/packages/workload_optimization) in signal-dashboard; use when changing its questions, metrics, task-class comparison, unchanged-repeat recount, the model trigger or read-back, the Resource Management input or advisory feedback, optimisation_outcome memory, the independent verifier, harness or ground truth.
---

# Workload Optimization COP package

These are maintenance instructions for Claude Code. They are not the runtime's source of truth. The runtime reads
`collector/cops/packages/workload_optimization/METRICS.yaml`, validated by `cop_package.validate`.

This is COP 14 in the build order. The workbook also numbers it 14; that is a coincidence of two independent
numberings. Never infer build order from the workbook or `docs/cops/cop_catalogue.json`.

## Where things are

- **Contract:** `METRICS.yaml` holds:
  - the five questions WL-1 to WL-5 (workbook COMPLETE_DELEGATION_DATA rows 210 to 218; metrics row 220);
  - the 39-metric mapping (4 used, 10 observed never counted, 9 reported NO_THRESHOLD, 16 NOT_CALCULATED) and
    `not_calculated` (cost_per_task, cache_efficiency);
  - `references`: task_classes (the versioned task_classes_reference contract, purvi 2026-11-29 U-WL7), agent_capacity
    (validated when supplied, never compared, U-WL1), sequential_baseline (deferred, U-WL2), model_registry,
    `upstream`, `class_measures`, `labels`, `unreachable`, `interpretations`, `severity`, `confidence`,
    `responses`, `model_role`, `deviation_states` and `operations`.
- **Explanations:** `SPEC.md`, `INTERPRETATION.md`, `MEMORY.md`, `CONNECTIONS.md` and `DECISIONS.md`.
- **Ground truth:** `GROUND_TRUTH.yaml` (41 scenarios, revision 2; complexity_explained_by_model superseded by U-WL3).
  The harness is `harness.py`.
- **Answers and label:** `collector/cops/runtime/cop_package.py`, Workload Optimization section: `class_comparison`,
  `wl_repeats`, `_wl12`, `_wl3`, `_wl4`, `_wl5`, `observe_workload_optimization`, `assess_workload_optimization`,
  `wl_label`, `decide_workload_optimization`, `_wl_limitations`, `interpreted_workload_optimization` and the premise
  `wl_legitimacy`; the reference contracts `wl_task_class_reference`, `wl_capacity_reference`; the task evidence
  `wl_task_evidence`, `wl_cited_task_evidence`; `wl_efficient_scope`, `_wl_record`, `_wl_precedents`. The independent verifier is `collector/cops/runtime/wl_verifier.py`; it must never import or call
  the interpreter (D-WL16, B8).
- **Rule:** `rules.workload_optimization` computes the legacy reading (`_workload_optimization_legacy`, kept in
  `cop_specific.legacy_reading`), then `_wl_questions` applies the package's decision, or leaves the legacy reading
  as the baseline when the model must interpret.
- **Tool:** `tools.t_assess_workload_questions`, last in `DETERMINISTIC_TOOLS["workload_optimization"]`.
- **Model read-back:** `graph.INTERPRETED["workload_optimization"]`.
- **Verification profile:** `runtime/support.py` `_workload` and `_workload_independent_check`.
- **Edges (unchanged):** `specs.SPEC_CONSUMES` (Runtime Monitoring, Resource Management); `specs.FEEDBACK`
  Resource Management reads this COP's earlier-cycle finding as an advisory (`cop_specific.advisory`, applied
  False).

## Rules that must hold

1. Compare like with like: WL-3 compares the session with its own task class only (AD's accepted class-peer method),
   and only against a valid versioned task_classes_reference. A bare `{session_id: class}` mapping is never enough.
   Consumption above the estate is never inefficiency; it is Resource Management's reading, correlated and never
   counted here.
2. High consumption, long steps, many calls, many lanes and delegation are never inefficient by themselves. Without
   a capacity reference or a sequential baseline the answer is INCONCLUSIVE; a valid agent_capacity reference is
   recorded but never compared (no classification rule approved). Never invent capacities, baselines or thresholds.
3. Only an unchanged repeat (same Read path or command, same lane, nothing changed, no compaction, previous run not
   failed) counted over distinct undisputed events, in EXCEPTION or CRITICAL on insights.repetition's thresholds, is
   an opportunity. Retries, re-reads after a change or compaction, cross-lane repeats and WARNING are not.
4. Never label a stall, retry, drift, delegation excess, quota or operating-bound breach: those are Workflow
   Orchestration's and Resource Management's decisions.
5. The model is consulted only when WL-3 is above comparable tasks and REDUNDANT is not decided. Its label is read
   back only into WL-3 (EFFICIENT -> COMPLEXITY_EXPLAINED) and only when `detail.task_evidence` cites the session's
   own undisputed prompts with text; anything else is INCONCLUSIVE with the rejected candidate kept. No COSTLY label.
   EFFICIENT is always qualified (`efficient_scope`): it never means every opportunity was ruled out.
6. Memory is read through Context & Memory's retrieval contract and is context only. Records this COP writes are
   detections or readings (outcome_measured false); an anticipated saving is never recorded or read as achieved.
7. Actions stay NONE or WATCH. The package never proposes INSTRUCT and never reassigns work or changes an
   allocation, budget, quota, model or tool.
8. `signal_metrics` is unchanged; the central deduplication (U-BA1, I-WO2) is a separate decision.
9. Never edit GROUND_TRUTH.yaml to match an output. `superseded:` is only for purvi-approved semantics. Do not
   regenerate deployment-facing dashboard exports for a package change.

## Checks to run after a change

```
cd collector && python3 -m cops.packages.workload_optimization.harness
python3 -m pytest tests/test_cop_package_workload_optimization.py tests/test_cop_influence.py -q
```

Then every accepted COP harness, the full suite, the evaluation and the bench, sequentially. After the evaluation
and bench, restore `docs/cops/evaluation/RESULTS.md`, `results.json` and `test_bench_results.json` with git checkout.
No real model is called without purvi's explicit approval; scripted replies are labelled SIMULATED.
