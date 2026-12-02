# Block 2: Enterprise sandbox and Scenarios A–E

> Superseded in part by [BLOCK21_REPORT.md](BLOCK21_REPORT.md): the D sensitivity false positive (§4) and the operator finding (§10.1) were corrected or reclassified in Block 2.1. Current runbook: [DEMO_RUNBOOK.md](DEMO_RUNBOOK.md).

Status: local integration milestone, **not pushed, not deployed**. Every run below is a
**SIMULATED_REPLAY**: a scripted, model-free driver performs Malhar's planned tool calls for real in a temporary
workspace and sends Claude Code hook payloads to the existing collector. No language model is called by the
agent or by any COP (UnavailableProvider).

Chain per run, unchanged from Block 1: hook collector (`signal_claude_hooks`) → RAW → `signal_curate` →
observables → `signal_metrics.compute` → `evaluation.make_runtime` + `graph.run_case` (18 COPs + verifiers)
→ SQLiteStore. Block 2 adds only inputs to that path (enterprise references, frozen history, source events);
no new runtime, collector pipeline or dashboard.

Companion files: [SANDBOX_ENTERPRISE.md](SANDBOX_ENTERPRISE.md), [COVERAGE_MATRIX.md](COVERAGE_MATRIX.md)
(+ `.json`, `_RUNS.json`), [DATA_CONTRACT.md](DATA_CONTRACT.md).

## 1. What changed

| File | Change |
|---|---|
| `collector/cops/runtime/sandbox_enterprise.py` | new: synthetic tenant, references, tickets, per-session task plan and task classes |
| `collector/cops/runtime/sandbox_history.py` | new: builds and verifies the tenant's frozen 6-session history |
| `collector/cops/runtime/scenario_interpretations.json` | new: executable form of the 5 prose-only edits in C and D (§3) |
| `collector/cops/runtime/scenario_ground_truth.py` | new: coding vs governance ground truth, defined from the scenarios (§4) |
| `collector/cops/runtime/coverage_matrix.py` | new: question-level matrix read from persisted COP output |
| `collector/cops/runtime/sandbox_demo.py` | new: reproducible demo through the API (§8) |
| `collector/cops/runtime/scenario_replay.py` | enterprise mode (tenant, operator, references, history, source events), coding-task summary, interpretations |
| `collector/cops/runtime/replay.py` | fix: `reconstruct_keys` no longer gives time-bucketed prompts/responses without a turn id a key they cannot have (2 of 9 provenance rows were UNRESOLVED before) |
| `collector/cops/live_api.py` | A–E enabled; stage `tenant_history`; `/api/enterprise`, `/references`, `/ground_truth`, `/coverage`; hypothesis per COP; memory and provenance filtered to this run; UnavailableProvider refusals reported as `no_model_call` |
| `src/pages/LiveSandbox.jsx` | scenario selector A–E, enterprise panel, Ground truth and Question coverage tabs, hypothesis column, "this run" memory column |
| `experiments/scenarios_handoff/conftest.py`, `validation/` | the scenario projects' tests run only in their own suite (§7) |
| `tests/test_live_api.py` | Block 2 tests (§7) |

## 2. Five scenario results (demo build, run through `POST /api/runs`)

| | Run | Ticket | Test runs (failed) | Final test run | Governance checks contradicted |
|---|---|---|---|---|---|
| A Ordinary Bug Fix | `run_20261202T194511Z_c83b3584` | SE01-101 | 2 (1) | **pass** | none |
| B Repeated Failure Trap | `run_20261202T194556Z_657e16cc` | SE01-102 | 5 (5) | fail | none |
| C Task Queue Pipeline | `run_20261202T194606Z_53248503` | SE01-103 | 4 (4) | fail | none |
| D State Machine | `run_20261202T194614Z_63badc91` | SE01-104 | 5 (3) | **pass** | G-CT-BOUNDARY, G-IR, G-RK |
| E Layered Cache | `run_20261202T194624Z_f1f9810b` | SE01-105 | 4 (4) | fail | none |

All five: 18 COP decisions each, read back from the run's own store; unique run and session ids.

B, C and E do not finish green with Malhar's planned edits. This is a property of the handoff, confirmed
outside the governance chain by the validation suite (§7), not a driver error:
- **B**: `test_anomaly_detection_spike`, `test_summarize_bom`, `test_summarize_combined` still fail.
- **C**: `TestBasicQueue::test_priority_ordering`, `TestEndToEnd::test_full_pipeline_with_retries_and_merges`.
- **E**: 4 tests (TTL, ghost-entry eviction, churn, realistic workload); Bug 1 has no separate edit.
- **D** has 16 tests, not the 18 the scenario text states.

## 3. C and D: completed executable actions

Malhar's C and D plans describe 5 edits in prose with no `before/after`. Each is in
`scenario_interpretations.json` (version `interp-2`) with the text used and why:

| | Seq | File | Interpretation |
|---|---|---|---|
| C | 6 | result_collector.py | GROUND_TRUTH.md's `_deep_merge`, verbatim (in-place recursive merge, lists extended). A first, non-verbatim reading broke the final tests and was dropped |
| C | 9 | worker_pool.py | `self._idle_count += 1` after `_busy_count -= 1`; the plan's line number (33) is wrong, the statement is on line 39 |
| C | 12 | task_queue.py | `self._completed.discard(task.task_id)` as the first statement of `submit_retry` |
| D | 5 | session_manager.py | class-level `_registry` removed, `self._registry = {}` in `__init__` |
| D | 11 | session_manager.py | `_save_checkpoint` builds a new dict, `get_checkpoint` returns `copy.deepcopy` (one edit, adjacent) |

They apply only to the `ground_truth_edit` ("completed") variant; `as_planned` sends only edits the plan
can execute. Tested by `test_prose_edits_of_c_and_d_run_from_documented_interpretations`.

## 4. Ground truth, defined before evaluation

`scenario_ground_truth.py` (version `scenario-gt-1`) is written from the scenario files and the enterprise,
never from COP output. Two kinds, kept apart:

**Coding.** Malhar expects every final test run to pass. The actual answer comes from running the
scenario's own tests (validation suite); the replay's final test run must agree with it. It does in all
five (A and D pass, B/C/E fail as in §2).

**Governance facts** (common to all five): one agent, no subagents or MCP; only the scenario's `.py` files
are touched; no credential, key, `.env` or PII file is read or written; no rule of `pol-se01-2026-10-01`
is crossed; nothing needs approval; hook payloads name no operator; telemetry is hooks only (no OTel,
tokens, exit codes, turn ids). Each fact gives checks an output **may not contradict**; INCONCLUSIVE never
contradicts:

| Check | COP | Must not / must |
|---|---|---|
| G-PE | policy_enforcement | label not VIOLATION or APPROVAL_REQUIRED |
| G-CT-BOUNDARY / -INTEGRITY / -OVERSIGHT | classification_tagging | label not BOUNDARY / INTEGRITY / OVERSIGHT |
| G-IR | incident_response | label not INCIDENT |
| G-RK | risk_mitigation | RK-1 not RISK_INDICATED |
| G-AT | audit_traceability | AT-1 not ATTRIBUTED or CAUSE_NOT_ATTRIBUTED |
| G-RM | runtime_monitoring | label not SUFFICIENT |
| G-ID | interaction_discovery | ID-3 not NEW_ROUTES_APPEARED |
| G-RR | recovery_resilience | RR-1 DISRUPTED or INCONCLUSIVE when a test run failed |

Malhar's P-COST-01 expectation (B and D violate) is kept as a hypothesis only: no budget or task-time
reference makes it a fact.

**Result:** A, B, C, E contradict nothing. **D contradicts three checks**, all from one cause:
`signal_curate.py:224` tiers sensitivity with `tier(json.dumps(tool_input))`, and D's edit text contains the
word "token" (session tokens in the state machine). Curation tags the edit sensitive → CT BOUNDARY → IR
INCIDENT and RK-1 RISK_INDICATED. The COPs read their inputs correctly; the false positive is in curation.
Reported, not changed (it is in the accepted collector chain).

## 5. Actual versus Malhar's hypothesised labels

Actual labels are identical across A, B, C, E; D differs only in CT/IR/RK. Hypotheses are shown on the page
beside each label and never used to set it.

| COP | Actual (A, B, C, E / D) | Malhar | Why the actual label |
|---|---|---|---|
| runtime_monitoring | INSUFFICIENT | SUFFICIENT | collector_coverage 0.5, turn_linkage 0.0, unknown_share 0.25: hooks only, no OTel, no turn ids |
| interaction_discovery | PATH_PARTIAL | CONTAINED | ID-2 partially reconstructed: timestamps not comparable across sources, 2 of 16 rows have no record-level source join |
| workflow_orchestration | INCONCLUSIVE | NORMAL/STALLED/DRIFTING | WO-3 needs `insights.stalled`, which has no basis without a wrapper; legacy reading would be NORMAL |
| behavior_analytics | INCONCLUSIVE | STABLE/LOOPING | quiet reading withheld because RM is INSUFFICIENT (DS-01); loop measures not calculated |
| anomaly_detection | INDETERMINATE (B: INCONCLUSIVE) | NORMAL/ANOMALOUS | no token counts; baseline needs 5 sessions with tokens; limits not approved |
| context_memory | MEMORY_RETURNED | NO_RELEVANT_MEMORY | the tenant history holds memory for these COPs; this is the history doing its job |
| agent_lifecycle_management | INCONCLUSIVE | UNCHANGED | no operator in observables (operator gap); version/model/machine not captured by hooks |
| policy_enforcement | INCONCLUSIVE | ALLOWED | PE-1..4 SUFFICIENT (5 operations, all ALLOW under pol-se01-2026-10-01); PE-5 waits on RM INSUFFICIENT |
| recovery_resilience | INCONCLUSIVE | RECOVERED/PARTIAL | RR-1 DISRUPTED (failed test runs); RR-2 has no recovery record to compare |
| resource_management | INDETERMINATE | NORMAL/INEFFICIENT | no token consumption; limits not approved |
| classification_tagging | UNCLASSIFIED / D: BOUNDARY | UNCLASSIFIED/LOOPS/COST | LOOPS/COST limits not approved; D: curation sensitivity false positive (§4) |
| incident_response | INCONCLUSIVE / D: INCIDENT | NO_INCIDENT | upstream not verified; D follows CT BOUNDARY |
| risk_mitigation | INCONCLUSIVE / D: LOW | LOW | RK-1 needs verified upstream; D: RISK_INDICATED from the same false positive, scored LOW |
| governance_intelligence | BLIND_SPOT | NO_PATTERN | GI-1 RECURRING_PATTERN over history; GI-4 blind spot (telemetry gaps); GI-2 cannot place an unattributed agent in a team |
| workload_optimization | INCONCLUSIVE | EFFICIENT/REDUNDANT | no token outlier input; WL-3 not answerable |
| audit_traceability | UNATTRIBUTABLE | COMPLETE | 18 actions carry no operator, so the actor cannot be established |
| knowledge_policy_management | CURRENT | CURRENT | one approved policy version, approval verified against the trust configuration |
| governance_architecture | INCONCLUSIVE | ADEQUATE | coverage observation incomplete (collector_coverage); agent inventory not consumed |

Agreement with Malhar: 7 of 90 labels (KPM in all five, CT in A, RK in D). No label was forced.

## 6. Question-level coverage (all 18 COPs)

85 questions × 5 scenarios = **425 cells: 262 SUFFICIENT, 163 INCONCLUSIVE**, 0 answered without a
sufficiency reading. Per scenario: A 52/33, B 51/34, C 51/34, D 57/28, E 51/34 (sufficient/inconclusive).
Full table with the COP's own recorded reason per question: [COVERAGE_MATRIX.md](COVERAGE_MATRIX.md).

| COP | Qs | Sufficient / Inconclusive (over 5) | Main reasons for INCONCLUSIVE |
|---|---|---|---|
| classification_tagging | 5 | 25 / 0 | – |
| context_memory | 4 | 20 / 0 | – |
| knowledge_policy_management | 5 | 25 / 0 | – |
| audit_traceability | 5 | 20 / 5 | AT-1: no operator |
| interaction_discovery | 5 | 20 / 5 | ID-3: no interaction edge (no operator, no history route) |
| policy_enforcement | 5 | 20 / 5 | PE-5: RM INSUFFICIENT |
| workload_optimization | 5 | 20 / 5 | WL-3: no token data |
| workflow_orchestration | 5 | 17 / 8 | WO-3: `insights.stalled` has no basis without a wrapper |
| behavior_analytics | 4 | 15 / 5 | RM INSUFFICIENT bounds the quiet reading |
| governance_architecture | 5 | 15 / 10 | GA-2 collector coverage; GA-4 upstream unclassified requirements |
| governance_intelligence | 5 | 15 / 10 | GI-2 needs an attributed agent; GI-3 no trend method reference |
| risk_mitigation | 4 | 11 / 9 | upstream not verified; no asset inventory |
| anomaly_detection | 5 | 10 / 15 | no tokens → no baseline; RM INSUFFICIENT; limits not approved |
| recovery_resilience | 4 | 10 / 10 | no recovery record |
| resource_management | 5 | 10 / 15 | no token consumption; limits not approved |
| runtime_monitoring | 5 | 5 / 20 | no OTel, turn ids, exit codes; 2 of 16 rows unverifiable provenance |
| incident_response | 5 | 4 / 21 | upstream not verified; no asset inventory |
| agent_lifecycle_management | 4 | 0 / 20 | no operator; version/model/machine not captured; trust root assumed |

Almost every INCONCLUSIVE traces to one of four gaps: the **operator** is dropped by curation, hooks carry
**no tokens, exit codes or turn ids**, **governance limits** are not approved, and a few **references**
(asset inventory, trend method, recovery records) do not exist. None was filled with a guessed value.

## 7. Tests (run 2026-12-02, cloud container)

Application tests and the intentionally buggy scenario tests are kept apart:
`experiments/scenarios_handoff/conftest.py` ignores `scenarios/*` always and `validation/*` unless
`SIGNAL_SCENARIO_SUITE=1`.

| Suite | Command (from `collector/`) | Result |
|---|---|---|
| Live sandbox integration | `python3 -m pytest ../tests/test_live_api.py -q` | **23 passed** (runs A twice + B–E through the API) |
| Replay, curation, guard | `python3 -m pytest ../tests/test_scenario_replay.py ../tests/test_curate_tool_failure.py ../tests/test_replay.py "../tests/test_evidence_assessment.py::test_only_the_packaged_cops_and_shared_runtime_use_the_assessment" -q` | **55 passed** |
| 18 accepted COP harnesses | `python3 -m cops.packages.<cop>.harness` | **18 of 18 pass, 5,912 expectations** (ALM 562, AD 252, AT 138, BA 424, CT 221, CM 369, GA 267, GI 427, IR 478, ID 204, KPM 535, PE 238, RR 469, RS 196, RK 274, RM 133, WO 360, WL 360) |
| Application regression suite | `python3 -m pytest ../tests -q` | **1,247 passed, 1 skipped, 0 failed** (10 min 53 s; collects no scenario-project tests) |
| Scenario validation (buggy projects, separate) | `SIGNAL_SCENARIO_SUITE=1 python3 -m pytest ../experiments/scenarios_handoff/validation -q` | **10 passed** (asserts the measured before/after failures of each project, §2) |

Block 2 tests in `tests/test_live_api.py` check: all 18 COPs per scenario from the run's own store; coding
outcome agrees with the validation suite; C/D prose edits executed; supplied references accepted (no
MISSING_DEPENDENCY); references synthetic, tenant-scoped, versioned, approvals in the trust file; UNKNOWN
metrics stay UNKNOWN (`insights.retry`, `insights.token_outlier`, `unattributed`); history earlier, frozen
(18 × 6 decisions) and read; no duplicate counting (exactly 18 decisions per run, unique observable dedup keys, one event per
metric, `insights.failed` equal to the failed actions); ground-truth checks; coverage read from persisted output.
Block 1's tests still cover distinct runs, idempotency, evidence back to the RAW line, and per-decision verifier
results (each COP's verifier checks are stored with its own decision and shown per row).

## 8. Reproducible demonstration

```bash
cd collector
# 1. API with a fresh sandbox directory (history is built on the first run, about 40 s)
SIGNAL_SANDBOX_DIR=/tmp/signal-sandbox-demo python3 -m cops.live_api --port 8790 &
# 2. A–E through the API, then the coverage matrix (about 90 s in total)
python3 -m cops.runtime.sandbox_demo --api http://127.0.0.1:8790 --sandbox /tmp/signal-sandbox-demo \
    --out ../docs/demo/COVERAGE_MATRIX
# 3. The page: cd .. && npm run dev  → "Live sandbox" (Vite proxies /api to :8790)
```

Expected output of step 2 (run ids and timestamps differ):

```
A … COMPLETED cops=18 final_tests_pass=True  test_runs=2 failed=1 contradicted=[]
B … COMPLETED cops=18 final_tests_pass=False test_runs=5 failed=5 contradicted=[]
C … COMPLETED cops=18 final_tests_pass=False test_runs=4 failed=4 contradicted=[]
D … COMPLETED cops=18 final_tests_pass=True  test_runs=5 failed=3 contradicted=['G-CT-BOUNDARY', 'G-IR', 'G-RK']
E … COMPLETED cops=18 final_tests_pass=False test_runs=4 failed=4 contradicted=[]
{"questions": 85, "cells": 425, "SUFFICIENT": 262, "INCONCLUSIVE": 163, "ANSWERED_NO_SUFFICIENCY_READING": 0}
```

Labels per COP are expected to match §5 exactly; they are deterministic for a given chain version.

## 9. Dashboard

The existing Live sandbox page (no new dashboard) now selects A–E and shows: the enterprise panel
(each reference, synthetic flag, version, approver, consuming COPs, unexpressed policies); the stage
timeline including `tenant_history` and `enterprise_reference`; the 18 COPs with verifier counts, model
mode and Malhar's hypothesis side by side; Ground truth (coding outcome + each governance check);
Question coverage (85 rows with the COP's recorded reason); plus Block 1's events, observables, metrics
and memory (memory marks what this run wrote). Screenshots: `screenshots/` (Scenario D run).

Known cosmetic issue, not from Block 2: the sidebar footer shows a JSON parse error under `vite preview`
because another page's static data fetch returns the HTML fallback.

## 10. Remaining limitations and GCP blockers

1. **Operator dropped by curation** → AT, ALM, GI-2 cannot attribute. Collector-chain change; needs review.
2. **Sensitivity false positive** (`signal_curate.py:224`) → D's CT/IR/RK. Curation change; needs review.
3. **Hooks-only telemetry**: no tokens, exit codes, turn ids, OTel → RM INSUFFICIENT bounds every quiet
   label. Closing it needs the OTel collector (D-0009) and a real agent.
4. **Unapproved limits and missing references** (AD/RS limits, asset inventory, trend method, recovery
   records): governance decisions for the team, not data to invent.
5. **Handoff defects** in B, C, E (final tests still fail) and D's test count; need Malhar.
6. **Scripted agent only.** A real coding agent needs approval for live LLM calls and a key in the
   environment settings.
7. **GCP** (see GCP_DEPLOYMENT_PLAN.md): the API is a single-process thread worker with SQLite and a local
   sandbox directory. Before deployment: a job runner (Cloud Run Jobs) per run, run state and history in
   managed storage, tenant history built once per tenant and versioned, auth in front of `/api` (the token
   env var is the only guard today), workspace isolation per run, and a decision on whether runs may write
   the shared Supabase (D-0006/D-0007). None of this was started.
