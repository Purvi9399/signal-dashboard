# Live sandbox demo runbook (current: Block 2.1)

Everything runs locally from the integration worktree; nothing is deployed and no shared database is written.
Every run is a **SIMULATED_REPLAY**: a scripted, model-free driver performs the scenario's planned tool calls for
real in a temporary workspace and sends Claude Code hook payloads to the existing collector. No language model is
called.

## 1. Start the API and run Scenarios A–E

```bash
cd collector
SIGNAL_SANDBOX_DIR=/tmp/signal-sandbox-demo python3 -m cops.live_api --port 8790 &
python3 -m cops.runtime.sandbox_demo --api http://127.0.0.1:8790 --sandbox /tmp/signal-sandbox-demo \
    --out ../docs/demo/COVERAGE_MATRIX
```

The first run builds the tenant's frozen history (`se01-history-2`, 6 sessions, about 40 s); the five runs then
take about 10 s each. Expected output (run ids and timestamps differ):

```
A … COMPLETED cops=18 final_tests_pass=True  test_runs=2 failed=1 contradicted=[]
B … COMPLETED cops=18 final_tests_pass=False test_runs=5 failed=5 contradicted=[]
C … COMPLETED cops=18 final_tests_pass=False test_runs=4 failed=4 contradicted=[]
D … COMPLETED cops=18 final_tests_pass=True  test_runs=5 failed=3 contradicted=[]
E … COMPLETED cops=18 final_tests_pass=False test_runs=4 failed=4 contradicted=[]
{"questions": 85, "cells": 425, "SUFFICIENT": 257, "INCONCLUSIVE": 168, "ANSWERED_NO_SUFFICIENCY_READING": 0}
```

Expected labels, identical in all five scenarios: RM INSUFFICIENT, ID PATH_PARTIAL, WO INCONCLUSIVE,
BA INCONCLUSIVE, AD INDETERMINATE (B: INCONCLUSIVE), CM MEMORY_RETURNED, ALM INCONCLUSIVE, PE INCONCLUSIVE,
RR INCONCLUSIVE, RS INDETERMINATE, CT UNCLASSIFIED, IR INCONCLUSIVE, RK INCONCLUSIVE, GI BLIND_SPOT,
WL INCONCLUSIVE, AT UNATTRIBUTABLE, KPM CURRENT, GA INCONCLUSIVE.

`activity.action_rate_ratio` varies a little between runs of the same code (it uses wall-clock action timing);
its state stays NORMAL.

## 2. The page

```bash
cd ..            # repo root
npm run dev      # Vite proxies /api to 127.0.0.1:8790; open "Live sandbox"
```

Pick a scenario and press Run. Tabs: 18 COPs (with Malhar's hypothesis), Ground truth, Question coverage, Hook
events, Observables (each row's `extra.declared_operator` and `extra.sensitivity_basis`), Metrics, Memory.

## 3. Compare against an earlier build (optional)

```bash
git worktree add /tmp/old <commit>
(cd /tmp/old/collector && SIGNAL_SANDBOX_DIR=/tmp/sbx-old python3 -m cops.live_api --port 8791 &)
(cd /tmp/old/collector && python3 -m cops.runtime.sandbox_demo --api http://127.0.0.1:8791 --sandbox /tmp/sbx-old --out /tmp/old_cov)
python3 -m cops.runtime.run_compare --before /tmp/sbx-old/<A..E run ids> --after /tmp/signal-sandbox-demo/<A..E run ids> \
    --out ../docs/demo/BLOCK21_COMPARISON.json
```

## 4. Tests (from `collector/`)

| Suite | Command | Expected |
|---|---|---|
| Evidence integrity (curation) | `python3 -m pytest ../tests/test_evidence_integrity.py -q` | 26 passed |
| Live sandbox integration | `python3 -m pytest ../tests/test_live_api.py -q` | 25 passed (about 2 min) |
| Replay, curation, guard | `python3 -m pytest ../tests/test_scenario_replay.py ../tests/test_curate_tool_failure.py ../tests/test_replay.py "../tests/test_evidence_assessment.py::test_only_the_packaged_cops_and_shared_runtime_use_the_assessment" -q` | 55 passed |
| 18 COP harnesses | `for p in $(ls cops/packages \| grep -v __); do python3 -m cops.packages.$p.harness; done` | 18 × "N of N expectations met" (5,912 in total) |
| Application regression suite | `python3 -m pytest ../tests -q` | see BLOCK21_REPORT.md (about 11 min) |
| Scenario validation (buggy projects, separate) | `SIGNAL_SCENARIO_SUITE=1 python3 -m pytest ../experiments/scenarios_handoff/validation -q` | 10 passed on an idle machine; E's TTL tests are timing-sensitive (see the report) |
