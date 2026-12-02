# Live product integration: architecture (Block 1)

Status: Block 1 implemented locally on branch `claude/project-thread-xygr8c-live` (unpushed).
Scope: Scenario A only, local API, one new page in the existing React/Vite dashboard. Nothing deployed.

Every statement below about existing code was checked against the files named. Where something is a
proposal it says so.

## 1. Audit of what exists today

### 1.1 Frontend (`src/`)

| Item | Where | Data source | Live? |
|---|---|---|---|
| Entry | `index.html` → `src/main.jsx` → `src/App.jsx` | – | – |
| Navigation | `App.jsx` `NAV` array, state-based (no router) | – | – |
| Overview | `src/pages/Overview.jsx` | Supabase `observables` via PostgREST, fetched once in `App.jsx` with `VITE_SUPABASE_URL`/`VITE_SUPABASE_KEY` (anon key, read only) | Read at page load |
| Session analysis | `src/pages/Sessions.jsx` | same rows | Read at page load |
| Insights | `src/pages/Insights.jsx` | same rows | Read at page load |
| Session observability | `src/pages/SessionObservability.jsx` | same rows | Read at page load |
| Metrics ↔ COPs | `src/pages/CopsNetwork.jsx` | static JSON `src/data/cops/*` built by `collector/cops/signal_pages_export.py` | Static, rebuilt by hand |
| COP decisions | `src/pages/CopsDecisions.jsx` | static JSON `src/data/cops/*` | Static |
| (orphaned) | `src/pages/Signal.jsx`, `src/pages/CopInvestigations.jsx` | not imported by `App.jsx` | – |
| **Live sandbox (new)** | `src/pages/LiveSandbox.jsx` | `collector/cops/live_api.py` over `/api` | Live, per run |

There is a second Vite app, `cops-dashboard/` (the COPS prototype), reading static JSON from
`cops-dashboard/public/data/*` built by `collector/cops/dashboard_export.py`. Static as well.

Before Block 1 no page called any backend other than Supabase PostgREST. `vite.config.js` had no proxy.

### 1.2 Backend entry points (`collector/`)

| Component | File | What it really does |
|---|---|---|
| Claude Code hook collector | `collector/signal_claude_hooks.py` | Reads one hook payload from stdin, appends `{received_at, payload}` to `$SIGNAL_SESSION_DIR/<date>-claude-RAW.jsonl` |
| Curation | `collector/signal_curate.py` (`load_all`, `curate`, `extract_claude_hook`) | RAW → observables rows. Includes the PostToolUseFailure fix (commit f81a541) |
| Metrics | `collector/signal_metrics.py` (`compute`) | observables → metric events, in memory |
| COP runtime | `collector/cops/runtime/evaluation.py` `make_runtime`, `collector/cops/runtime/graph.py` `run_case` | 18 COPs in topological order, LangGraph, verifiers, memory |
| Persistence | `collector/cops/runtime/persistence.py` `SQLiteStore`, `SupabaseRuntimeWriter` | SQLite file store; a PostgREST writer that is not wired to any running service |
| Scenario driver | `collector/cops/runtime/scenario_replay.py` `run_scenario` | Malhar's A–E: plays planned actions for real in a temp copy, sends hook payloads to the hook collector, then curates, computes metrics and runs the 18 COPs |
| Redis live window | `collector/signal_live_api.py` (port 8787) | Reads Redis stream `signal:live`. Not called by any page in `src/` |
| **Run API (new)** | `collector/cops/live_api.py` (port 8790) | Queues a scenario run, records stage callbacks, serves the run's outputs |

### 1.3 The Malhar A–E path

`experiments/scenarios_handoff/scenarios/` (copy of `scenarios-handoff.zip`) → `scenario_replay.load_scenario`
splits ground truth, plan, expected telemetry, hypotheses and enterprise reference. Hypotheses are read
only by `compare()` after all COPs have decided. Reports: `docs/cops/scenarios/SCENARIO_A_RUN.md`,
`docs/cops/scenarios/CURATION_FIX_AND_SCENARIOS_B_E.md`.

`main` has a different, parallel `scenarios/` pipeline (emit_events + legacy `run_cops_validation`). It is
not used here and main is not an ancestor of this branch.

### 1.4 Storage

| Store | Used by | State |
|---|---|---|
| Supabase `observables` (+ 9 other observability tables) | dashboard pages 1–4, read only | Live, production project. Not written by this work |
| Supabase `metric_events`, `cop_decisions` | designed in `collector/cops_schema.sql`; D-0007 applied the schema 2026-11-25 | Nothing in this branch writes them |
| Supabase COP runtime tables (`cop_llm_invocations`, …) | `collector/cops_runtime_schema.sql`; migration written on `feat/cops-continuous-pipeline` | **Not applied** |
| SQLite | `SQLiteStore` per run; `.sandbox_runs/runs.sqlite` run registry | Local disk |
| Redis | `signal_live_api.py` only | Not used by the COP chain |

### 1.5 GCP

No Dockerfile, no `cloudbuild.yaml`, no `app.yaml`, no Terraform, no service account config in the
repository. `collector/docker-compose.yml` only runs an OpenTelemetry collector. No Vercel config file
either (Vercel builds from repo defaults). **Nothing GCP-related exists yet.**

## 2. Current data flow (Block 1, local)

```
Browser: src/pages/LiveSandbox.jsx
  │  POST /api/runs {scenario:"a"}  (Vite dev/preview proxy → 127.0.0.1:8790)
  ▼
collector/cops/live_api.py
  Registry  (.sandbox_runs/runs.sqlite: runs, stage_events)      run_id = run_<UTC>_<8 hex>
  Worker    (one thread, one run at a time)
  │  SR.run_scenario(SCENARIOS_DIR, "a", …, run_id, run_dir, progress=callback)
  ▼
collector/cops/runtime/scenario_replay.py
  load_scenario ─► execute: real Read/Edit/Bash in a temp copy
                      │ hook payloads (SessionStart … PreToolUse/PostToolUse/PostToolUseFailure … SessionEnd)
                      ▼
                   collector/signal_claude_hooks.py  (unchanged, subprocess, stdin)
                      ▼  .sandbox_runs/<run_id>/raw/<date>-claude-RAW.jsonl
  curate ──► signal_curate.load_all + curate  ─►  observables.jsonl (+ observable → RAW line provenance)
  run_cops ─► evaluation.make_runtime (signal_metrics.compute) ─► metrics.jsonl
            ─► graph.run_case (18 COPs, dry_run, UnavailableProvider, verifiers, memory)
            ─► SQLiteStore(.sandbox_runs/<run_id>/cops.sqlite)
  trace.json (execution log, ingest counts, provenance, records, hypothesis comparison)
  │
  ▼
GET /api/runs/{id}[/stages|/events|/observables|/metrics|/cops|/cops/{cop}|/memory|/trace]
```

Stage names and the moments they change are the driver's own callbacks: `load_scenario`,
`agent_execution` (with one `ACTION` event per executed tool call), `curation`, `metrics`,
`cop_evaluation`, and `persist_trace` (the API's own step after the driver returns). The API never
advances a stage on a timer.

Per-COP progress inside `cop_evaluation` is **not** reported: `graph.run_case` runs the 18 COPs as one
call. Adding it needs a callback in `graph.py` (touches the accepted COP branch's runtime; deferred).

## 3. What is reused, what is new, what is disconnected

Reused unchanged: hook collector, curation (with f81a541), metrics, `make_runtime`, `run_case`, all 18 COP
packages, verifiers, memory, `SQLiteStore`, `decision_id`, `run_detail`.

Changed (small):
- `scenario_replay.run_scenario` takes `run_id`, `run_dir`, `progress`; writes `metrics.jsonl`. Default CLI
  behaviour and run ids unchanged.
- `App.jsx`: one NAV entry and one branch. `vite.config.js`: `/api` proxy for dev and preview.

New: `collector/cops/live_api.py`, `src/pages/LiveSandbox.jsx`, `tests/test_live_api.py`, these docs.

Still disconnected:
- Live sandbox runs are not written to Supabase; pages 1–4 do not show them.
- `dashboard_export` / `signal_pages_export` include only the committed CLI runs under
  `docs/cops/evaluation/scenario_runs/`, not sandbox runs.
- `signal_live_api.py` / Redis are not connected to anything in the COP chain.
- The deployed site (Vercel) has no `/api`; the Live sandbox page shows "run API is not reachable" there.

## 4. Kinds of execution (and how each is labelled)

| Kind | What acts | Label | Available now |
|---|---|---|---|
| Scripted replay | `scenario_replay` driver performs the planned tool calls for real; no model chooses anything | `run_kind = SIMULATED_REPLAY` on every run and in `trace.json` | Yes |
| Real coding agent | `claude -p` (or another tool) in a sandbox with the hook collector installed | would be `AGENT_RUN` | No. Needs purvi's approval, an API key in the environment, and the isolation in the GCP plan |
| COP model step | `graph.run_case` with a live provider (`COPS_LLM_LIVE=1`, `COPS_LLM_DATA_APPROVED=1`) | per COP `model.mode` = `live` / `scripted` / `no_model_call`, read from `cop_llm_invocations` | Off. Every Block 1 run reports `no_model_call` for all 18 |

## 5. Durations measured locally

Scenario A, ground_truth_edit, this container: 5–6 s end to end (`agent_execution` ~2 s incl. the real
pytest runs; `cop_evaluation` ~3 s). A real `claude -p` agent would take minutes and the live COP model
steps would add model latency (vision doc §10: ~7–8 min for a full 18-COP live run). The API is
asynchronous for that reason: POST returns `202` with the run id immediately.

## 6. Service and worker boundaries (target)

- **API** (stateless, short requests): create run, read run state and outputs.
- **Worker** (long, isolated): one run per execution; owns the workspace, the hook RAW file and the COP
  run. In Block 1 both are in one process with a thread; the boundary is the `Worker.execute(run_id)`
  call and the registry row, so it can move into a Cloud Run job without changing the driver.
- **Store**: run registry + run outputs. Block 1: local SQLite and files. Target: see `GCP_DEPLOYMENT_PLAN.md`.

## 7. Auth and sandbox isolation

Block 1: API binds to `127.0.0.1`; optional bearer token `SIGNAL_API_TOKEN`; only Scenario A is
accepted; run ids are validated by regex before any path is built; the workspace is a fresh temp copy of
the scenario's source files, removed after execution. The scripted driver only runs the scenario's own
`pytest` commands. A real agent run must not share this process: see the GCP plan (separate job,
no credentials except its own model key, egress limited).

## 8. Duplicate prevention

- `run_id` is new per request (`run_<UTC second>_<8 hex>`); the session id is `uuid5(NS, run_id)`, so
  hook events, observables, decision ids (`decision_id(run_id, session_id, cop)`) and memory never
  collide across runs. Tested: `test_repeated_runs_are_distinct_and_never_mix`.
- `Idempotency-Key` header: a repeated POST with the same key returns the existing run (`200`) and does
  not start another. Tested.
- Curation dedups within a run by `signal_curate`'s own `dedup_key`; a failed tool call is counted once
  (`insights.failed` = 1). Tested.
- A run left `QUEUED`/`RUNNING` by a stopped process is marked `FAILED` with an `interrupted` reason on
  restart, not resumed silently. Tested.
- The page clears everything shown when a different run is selected and ignores late responses for a
  previous run id, so a rerun never shows the earlier run's data.

## 9. Provenance contract

Every COP decision served by `/api/runs/{id}/cops/{cop}` carries `provenance`, resolved by the API:

```
finding:<id>  → the upstream COP decision in the same run that produced it
tool:<id>     → cop_tool_calls row (same decision_id)
metric:<id>   → the metric event of this run (value, state, basis)
                 → observable:<uuid> refs the metric recorded
                     → observables.jsonl row → RAW file:line refs (hook payload)
```

Only `insights.failed` currently records per-observable refs in `signal_metrics`; session-level metrics
(e.g. `telemetry.turn_linkage`) record none, and the API says so (`observable_refs_recorded: false` and a
note) instead of linking them to observables they were not computed from.

## 10. Proposed information architecture (not implemented beyond Live sandbox)

| Page | Purpose | Data source | Status |
|---|---|---|---|
| Enterprise Overview | Estate summary across agents/tools | Supabase observables (today's Overview + Insights) + persisted `cop_decisions` once written to Supabase | Exists in part (Overview, Insights); COP layer missing |
| Agent Explorer | One agent/session, its activity and COP findings | Supabase observables (Sessions, Session observability) + per-session decisions | Exists in part |
| **Live Sandbox** | Select scenario → Run → watch stages → open evidence | `live_api.py` | **Implemented for Scenario A** |
| Pipeline Explorer | Collector → observable → metric → COP mapping for a run or the catalogue | `src/data/cops/*` (Metrics ↔ COPs) today; per-run from `live_api` `/metrics`, `/observables` | Catalogue view exists; per-run view is the sandbox tabs |
| COP Investigation | One COP decision: questions, verifiers, evidence chain, action, memory | `live_api` `/cops/{cop}` for sandbox runs; static `src/data/cops` for committed runs | Sandbox COP detail implemented; COP decisions page static |

Orphaned `Signal.jsx` and `CopInvestigations.jsx` should be removed or merged during the full redesign
(not done in Block 1).

## 11. Implemented vs missing (end of Block 1)

Implemented and tested:
- Scenario A started through `POST /api/runs`, unique run id, `QUEUED/RUNNING/COMPLETED/FAILED`,
  stage-level status from the driver's own callbacks, per-tool-call `ACTION` events.
- Runs the existing chain: unchanged hook collector → `signal_curate` (PostToolUseFailure fix active:
  failed call has `success=false`, `error_type=tool_failure`, `insights.failed=1`) → `signal_metrics` →
  18 COPs via `graph.run_case` → run-local `SQLiteStore`.
- 18 COP rows with labels, decision status, verifier checks, VS-01, questions, action/downstream, memory,
  per-COP model mode; labels equal the committed CLI run of the same driver.
- Evidence traceable: observable → RAW file:line (byte-identical record checked); metric → observable;
  COP claim → metric / upstream finding / tool call.
- Repeated runs distinct (run, session, decision ids, events); idempotency key; interrupted runs marked
  FAILED; optional bearer token; Scenario B–E refused.
- Live sandbox page in `src/App.jsx` navigation (white background, black text).

Missing / not done in Block 1:
- Per-COP progress inside `cop_evaluation` (needs a callback in `graph.py`).
- Sandbox runs are not in Supabase and not visible on Overview/Sessions/Insights or the static COP pages.
- Real coding-agent run (`claude -p`) and live COP model steps (need approval + API key).
- Scenarios B–E in the API (driver supports them; disabled by design).
- Any GCP resource, Dockerfile, runner job entry point; Supabase sandbox tables (D-0006 sign-off).
- Full IA redesign (Enterprise Overview, Agent Explorer, Pipeline Explorer, COP Investigation).
- The deployed Vercel site has no `/api`; the page reports the API as unreachable there.

## 12. Run it locally

```bash
# terminal 1: run API (runs land in ./.sandbox_runs, git-ignored)
cd collector && python -m cops.live_api            # http://127.0.0.1:8790
# terminal 2: dashboard with /api proxied to the API
npm install && npm run dev                          # open "Live sandbox", press Run
# or without the UI
curl -s -XPOST localhost:8790/api/runs -d '{"scenario":"a"}'
curl -s localhost:8790/api/runs/<run_id>/cops
# tests
python -m pytest tests/test_live_api.py -q
```
Requires `collector/requirements-cops-runtime.txt` and `pytest`.
