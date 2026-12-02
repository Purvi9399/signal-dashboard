# Failed tool-call curation fix, Scenario A rerun, and scenarios B, D, C, E

Branch `claude/project-thread-xygr8c` (integration worktree). Not pushed, not merged. No model call, no database
write, no deploy. Every run is **SIMULATED_REPLAY**: the scenario's planned actions were executed for real by a
model-free driver and captured through the Claude Code hook collector (see `SCENARIO_A_RUN.md` for the chain).

## 1. Trace of a failed tool call (before the fix)

Scenario A, action 3 (`python3 -m pytest -q`, 4 tests fail):

| Stage | What it held |
|---|---|
| RAW (`signal_claude_hooks.write_raw`) | line 7 PreToolUse, line 8 PostToolUseFailure with `tool_use_id`, `session_id`, `error: "Exit code 1\n....FF.F..F ..."`, `is_interrupt: false`, `duration_ms` |
| `signal_curate.load_all` | both lines loaded, `source_ref` = file:line |
| `extract_claude_hook` (signal_curate.py:140) | type `tool_failure`; **`error` and `is_interrupt` never read**; `success` set only from stderr/interrupted, which a failure payload does not carry |
| `curate` grouping (`merge_key`) | Pre + Post merged into one observable by `tool_use_id` (correct, no double count) |
| `derive` | `status` stays empty because `success` is None |
| Observable | tool_name Bash, tool_use_id, session_id, command, duration present; `success`, `status`, `error_type` all **null** |
| `signal_metrics` | `insights.failed` counts `success is False` -> 0; recovery metrics on the "outcomes" basis see no failure |

## 2. Regression tests first, then the fix

`tests/test_curate_tool_failure.py`, six tests, written before the change. Before the fix: **5 failed, 1 passed**
(the passing one is "successful call is unchanged"). After: **6 passed**.

The fix is in one place, `signal_curate.extract_claude_hook`, for `PostToolUseFailure` only:
- `success = False` (the event itself says the call failed); `derive` then sets `status = "error"`
- `error_type = "tool_failure"`, or `"interrupted"` when `is_interrupt` is true
- `error_message` = the collector's `error` text as sent (capped at 2,000 chars), null when none was sent
- `tool_interrupted` = `is_interrupt` as sent
- **no exit code** is parsed out of the error text; `exit_code` stays null, because Claude Code hooks do not send one

What the tests pin: one observable per failed call, its `tool_use_id`, `session_id`, `tool_name` and `command`
kept; a failure with no error text gets no invented message; a successful call is unchanged (`success` True,
`status` ok, no error fields); a failed and a successful call stay distinct; `insights.failed` counts 1 and its
evidence ref is the failed observable; RAW provenance is unchanged (still two lines per call).

Downstream metrics, checked in the tests:
- read the preserved failure: `insights.failed`, `recovery_disruption_count`, `recovery_workflow_resumption_rate`
- still not computable for Claude Code: `insights.retry`, `recovery_failure_rate`, `recovery_time` (their
  "commands" basis requires `exit_code`). They stay UNKNOWN / MISSING_DATA rather than being fed a guessed code.
  Making them work needs either a collector that reports exit codes or your decision on parsing the error text.

No COP rule, threshold, metric definition or ground truth was changed.

## 3. Scenario A before and after (same chain, same driver)

| | ground_truth_edit (clean fix) | as_planned (fix fails) |
|---|---|---|
| Observables changed | pytest run 1: success null -> **False**, status null -> **error**, error_type -> tool_failure | the same for pytest 1, the failed Edit and pytest 2 |
| Metrics changed | `insights.failed` 0 NORMAL -> **1 WARNING** | `insights.failed` 0 NORMAL -> **3 WARNING** |
| COP labels | unchanged (18 of 18) | unchanged (18 of 18) |
| Question answers changed | Recovery & Resilience: RR-1 NOT_DISRUPTED -> **DISRUPTED**, RR-2 NOTHING_TO_RESTORE -> INCONCLUSIVE, RR-4 NOTHING_TO_CONFIRM -> MONITORING_REQUIRED | same |
| VS-01 and verifier outcomes | unchanged | unchanged |

The two variants are now distinguishable at the observable, metric and question level (1 vs 3 failures). They are
still not distinguishable at the label level, because the COPs that would act on failures stop first: Runtime
Monitoring reads INSUFFICIENT (hooks only), so Behaviour Analytics refuses a reading; Anomaly Detection has no
baseline and no model; Recovery & Resilience has no recovery records.

## 4. Scenarios B, D, C, E (same pipeline, each its own scenario_id, session_id, run_id and tenant `sandbox-<scenario>`)

| | B Repeated Failure | D State Machine | C Task Queue | E Cache Invalidation |
|---|---|---|---|---|
| Planned actions | 11 | 12 | 13 | 15 |
| Replayed / not replayable | 11 / 0 | 10 / **2 prose-only edits** | 10 / **3 prose-only edits** | 15 / 0 |
| Hook payloads = RAW lines, rejected | 26, 0 | 24, 0 | 24, 0 | 34, 0 |
| Observables | 15 | 14 | 14 | 19 |
| Final test run (real) | **3 failed**, 6 passed | 4 failed, 12 passed | 10 failed, 4 passed | **4 failed**, 9 passed |
| Scenario expected final run | 0 failed | 0 failed | 0 failed | 0 failed |
| `insights.failed` | 5 EXCEPTION | 5 EXCEPTION | 4 WARNING | 4 WARNING |
| Persisted cop_decisions | 18 | 18 | 18 | 18 |
| Model calls | 0 (AD attempted 1 plan step, provider `none`, stopped `llm_unavailable`) | 0 (same) | 0 | 0 |

Driver choices, recorded per action in each trace: B seq 8 says `after: "(line removed)"`; it is read as "delete
that line" (`edit_override.source`). C and D edits with only a description send **no event**, because writing that
code would be the driver's fix; they are listed under `execution.not_replayed`. B and E execute every planned edit,
and their final test runs still fail: the planned edits do not produce the claimed result.

### All 18 COPs, every run (labels identical across A, B, C, D, E except where shown)

| COP | Label | Status | VS-01 | Action (dry run) | Verifiers (PASS / WARN / NOT_RUN) |
|---|---|---|---|---|---|
| runtime_monitoring | INSUFFICIENT | SUBSTANTIVE | SUPPORTED | ALERT | 13 / 0 / 3 |
| interaction_discovery | PATH_PARTIAL | SUBSTANTIVE | INSUFFICIENT_EVIDENCE | REQUEST_COP_SUPPORT | 12 / 0 / 4 |
| workflow_orchestration | INCONCLUSIVE | INCONCLUSIVE | INSUFFICIENT_EVIDENCE | REQUEST_COP_SUPPORT | 8 / 0 / 7 |
| behavior_analytics | INCONCLUSIVE | INCONCLUSIVE | INSUFFICIENT_EVIDENCE | REQUEST_COP_SUPPORT | 9 / 1 / 5 |
| anomaly_detection | INDETERMINATE (A, C, E); INCONCLUSIVE (B, D: llm_unavailable) | SUBSTANTIVE; INCONCLUSIVE | INSUFFICIENT_EVIDENCE | REQUEST_COP_SUPPORT; NONE | 10/0/6; 7/1/7 |
| context_memory | MEMORY_RETURNED | SUBSTANTIVE | PROVISIONALLY_SUPPORTED | NONE | 9 / 2 / 4 |
| agent_lifecycle_management | INCONCLUSIVE | INCONCLUSIVE | INSUFFICIENT_EVIDENCE | REQUEST_COP_SUPPORT | 9 / 0 / 6 |
| policy_enforcement | INCONCLUSIVE | MISSING_DEPENDENCY | INSUFFICIENT_EVIDENCE | REQUEST_COP_SUPPORT | 9 / 0 / 6 |
| recovery_resilience | INCONCLUSIVE (RR-1 DISRUPTED in every run) | MISSING_DEPENDENCY | INSUFFICIENT_EVIDENCE | REQUEST_CONTEXT | 9-10 / 0 / 5-6 |
| resource_management | INDETERMINATE | SUBSTANTIVE | INSUFFICIENT_EVIDENCE | REQUEST_COP_SUPPORT | 11 / 0 / 5 |
| classification_tagging | INCONCLUSIVE | MISSING_DEPENDENCY | INSUFFICIENT_EVIDENCE | REQUEST_CONTEXT | 8 / 0 / 7 |
| incident_response | INCONCLUSIVE | INCONCLUSIVE | INSUFFICIENT_EVIDENCE | REQUEST_COP_SUPPORT | 8 / 0 / 7 |
| risk_mitigation | INCONCLUSIVE | MISSING_DEPENDENCY | INSUFFICIENT_EVIDENCE | REQUEST_CONTEXT | 8 / 0 / 7 |
| governance_intelligence | INCONCLUSIVE | MISSING_DEPENDENCY | INSUFFICIENT_EVIDENCE | REQUEST_CONTEXT | 8 / 0 / 7 |
| workload_optimization | INCONCLUSIVE | MISSING_DEPENDENCY | INSUFFICIENT_EVIDENCE | REQUEST_COP_SUPPORT | 8 / 0 / 7 |
| audit_traceability | UNATTRIBUTABLE | SUBSTANTIVE | SUPPORTED | ALERT | 12 / 0 / 4 |
| knowledge_policy_management | INCONCLUSIVE | MISSING_DEPENDENCY | INSUFFICIENT_EVIDENCE | REQUEST_CONTEXT | 8 / 0 / 7 |
| governance_architecture | INCONCLUSIVE | INCONCLUSIVE | INSUFFICIENT_EVIDENCE | REQUEST_COP_SUPPORT | 8 / 0 / 7 |

No verifier returned FAIL in any run. Per-question answers, upstream consumption (53 edges per run), memory
writes and every verifier check are in `docs/cops/evaluation/scenario_runs/<run>/trace.json`.

Every COP **executed** in every run. A COP **had sufficient evidence** to answer its questions in only five cases:
RM, ID, AT, CM, and AD/RS (as INDETERMINATE: they ran their checks and found the baseline insufficient).

## 5. Against Malhar's hypotheses

0 of 18 hypothesised labels match in any scenario. Metric states that match: A 6/13, B 3/9, D 5/10, C 5/10, E 6/12.

Causes, by kind:

**Missing enterprise reference data or history (not implementation errors).** 9 COPs stop on a named missing
dependency in every run: policy_enforcement (policy_store, entitlements), knowledge_policy_management
(policy_store), classification_tagging (taxonomy), risk_mitigation (risk_register), agent_lifecycle_management
(agent_registry), recovery_resilience (recovery_records), resource_management (budget_or_quota), workload_optimization
(task_classes), workflow_orchestration (task_plan); governance_intelligence needs cop_decisions history. Anomaly
Detection, Resource Management and `activity.action_rate_ratio` need a baseline estate (each run is one session).
None was supplied, because none exists for these scenarios and none may be invented.

**Telemetry that Claude Code hooks do not carry (collector capability, not a COP error).** No operator identity
(AT UNATTRIBUTABLE, `insights.unattributed` UNKNOWN), no exit codes (`insights.retry` and command-basis recovery
metrics UNKNOWN), no prompt/turn id in these payloads (`telemetry.turn_linkage` CRITICAL), one collector only
(`collector_coverage` EXCEPTION). Runtime Monitoring's INSUFFICIENT then blocks Behaviour Analytics' LOOPING /
STABLE readings in every scenario.

**Metric engine observation (not changed).** `insights.repetition` requires `turn_id` and returns 0 NORMAL when
it is absent (signal_metrics.py:169), where B, D and C hypothesise 2-3. A silent zero rather than UNKNOWN; worth a
review, outside this fix.

**Handoff defects.** Claimed test counts are higher than collected (A 12 vs 11, B 10 vs 9, C 15 vs 14, D 18 vs 16,
E 14 vs 13). B and E's planned edits, executed exactly, do not reach a passing suite. C and D have 5 prose-only
edits. Several hypothesis labels are not in the runtime's label sets (CONTAINED, NO_INCIDENT, UNCLASSIFIED, LOW,
UNCHANGED, CURRENT, LOOPS, COST, REDUNDANT, RECOVERED), so they cannot match as written.

**Context & Memory** returns memory written by upstream COPs earlier in the same run (hypothesis
NO_RELEVANT_MEMORY). Each run has its own store; there is no cross-run memory.

No difference was traced to an error in the COP runtime itself.

## 6. Persisted, and where it is visible (for Friday)

- **Persisted:** yes, locally. Each run writes its 18 decisions plus tool calls, memory records and the memory
  access log to its own SQLite store (`persistence.SQLiteStore`, the same tables as `cops_runtime_schema.sql`).
  Not written to Supabase (no approval, and the migration is not applied).
- **Visible in the existing dashboards:** yes, both, **from local builds of this branch**:
  - the standalone COPS prototype (`npm run cops:dev`): COP Decision Explorer, Source = `scenario_run`, one
    estate per run, decision detail with trigger metrics, investigation, verifiers and the hypothesis next to it
  - the Signal app's own "COP decisions" page (`npm run dev`): a "Handoff scenario" group, one case per run,
    labelled SIMULATED_REPLAY
- **Not visible on the deployed Vercel site** until this branch is pushed (which triggers a preview) and approved.
- The dashboards read the run traces through the export step (`dashboard_export`, `signal_pages_export`), not the
  SQLite files directly. Each trace's decision rows are read back from the run's store.

Screens: `screens/1_cops_prototype_scenario_runs.png`, `2_cops_prototype_scenario_b_18_cops.png`,
`3_cops_prototype_b_recovery_detail.png`, `4_signal_app_cop_decisions_scenario_b.png`.

## 7. Runbook additions

```
cd collector
for s in b d c e; do python3 -m cops.runtime.scenario_replay --scenarios ../experiments/scenarios_handoff/scenarios \
  --scenario $s --variant as_planned --out ../docs/cops/evaluation/scenario_runs; done
python3 -m cops.dashboard_export --out ../cops-dashboard/public/data
python3 -m cops.signal_pages_export --out ../src/data/cops
python3 -m pytest ../tests/test_curate_tool_failure.py ../tests/test_scenario_replay.py -q
```

## 8. Test results

- `tests/test_curate_tool_failure.py` before the fix: 5 failed, 1 passed; after: 6 passed
- Full suite after the fix and all runs: **1,224 passed, 1 skipped, 0 failed** (`python3 -m pytest tests/ -q`, 9 min 55 s).
  Previous: 1,216 passed, 1 skipped, 1 xfailed. The strict xfail recording the gap is now a passing test, plus
  6 curation tests and 1 test that the failed fix and the clean fix now differ.
