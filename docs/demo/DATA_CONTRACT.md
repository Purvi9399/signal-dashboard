# Live sandbox: data contract (Block 1)

Server: `collector/cops/live_api.py`. All responses are JSON with `Cache-Control: no-store`.
Auth: if `SIGNAL_API_TOKEN` is set, every request needs `Authorization: Bearer <token>`, else `401`.

## Identifiers

| Id | Form | Source |
|---|---|---|
| `run_id` | `run_YYYYMMDDTHHMMSSZ_<8 hex>` | API, new per accepted request |
| `session_id` | UUID5 of `run_id` | `scenario_replay.execute` |
| `tool_use_id` | `toolu_replay_<24 hex>` (UUID5 of run_id:seq) | driver, sent in hook payloads |
| `observable_id` | UUID | `signal_curate` |
| `metric_event_id` | UUID5 | `signal_metrics` |
| `decision_id` | UUID5 of (run_id, session_id, cop) | `cops.runtime.decision_record.decision_id` |
| `tenant_id` | `sandbox-scenario_a` | driver |

## Run lifecycle

`QUEUED` → `RUNNING` → `COMPLETED` | `FAILED`. Stages, each `PENDING` → `RUNNING` → `COMPLETED` | `FAILED`:
`load_scenario`, `agent_execution`, `curation`, `metrics`, `cop_evaluation`, `persist_trace`.
A stage's `detail` is exactly what the driver passed to its callback.

## Endpoints

| Method + path | Returns | Not yet produced |
|---|---|---|
| `GET /api/health` | `{ok, scenarios_dir, run_kind, driver_version}` | – |
| `GET /api/scenarios` | `[{key, scenario_id, name, actions, enabled, variants, reason}]` (A–E enabled since Block 2; each row also carries the synthetic `ticket`) | – |
| `POST /api/runs` body `{scenario:"a", variant?: "ground_truth_edit"\|"as_planned"}`, header `Idempotency-Key` optional | `202` new run row; `200` existing run for a repeated key; `400` disabled scenario or bad variant | – |
| `GET /api/runs` | run rows, newest first (max 50) | – |
| `GET /api/runs/{id}` | run row (below) | `404` unknown |
| `GET /api/runs/{id}/stages?after=<seq>` | append-only stage events `[{seq, at, stage, state, detail}]`, `state` includes `ACTION` per executed tool call | `[]` |
| `GET /api/runs/{id}/events` | RAW hook lines `[{ref:"raw/<file>:<line>", received_at, hook_event_name, tool_name, tool_use_id, session_id, record}]` | `409` |
| `GET /api/runs/{id}/observables` | curated rows (all `signal_curate` fields) + `source_refs` (RAW refs; `null` until the trace is written) | `409` |
| `GET /api/runs/{id}/metrics` | metric events `{metric_event_id, metric_id, value, state, thresholds, features, evidence_refs, required_fields, basis, basis_present, source, computed_at}` | `409` |
| `GET /api/runs/{id}/cops` | 18 rows `{cop, decision_id, label, decision_status, severity, verified, action, execution_status, verifier_summary, vs01, model, hypothesis, order}` (`hypothesis` is Malhar's expected label, shown beside the actual one, never used to set it) in run order, read from the run's `cop_decisions` | `409` |
| `GET /api/runs/{id}/cops/{cop}` | `{decision (full cop_decisions row), questions, vs01, missing_evidence, missing_dependencies, upstream_used, memory_write, tool_calls, llm_invocations, model, provenance}` | `409`; `404` if completed and no such COP |
| `GET /api/runs/{id}/memory` | `{records: cop_memory_records (+ written_by_this_run), access_log: this case only}` | `409` |
| `GET /api/enterprise` | the synthetic enterprise: tenant, version, digest, each reference with consumers/version/approver, unexpressed policies, tickets (Block 2) | – |
| `GET /api/runs/{id}/references` | the reference artifacts this run was given (`artifacts.json`) | `409` |
| `GET /api/runs/{id}/ground_truth` | `scenario_ground_truth.evaluate`: `{coding, governance[checks], contradicted, p_cost_hypothesis}` (Block 2) | `409` |
| `GET /api/runs/{id}/coverage` | this run's question-level cells from `coverage_matrix.run_cells` (Block 2) | `409` |
| `GET /api/runs/{id}/trace` | the driver's `trace.json` | `409` |

`409` body: `{error: "not produced by this run yet", status, stages}`. An empty list is never used to
mean "not produced".

### Run row

```json
{"run_id": "run_20261202T184401Z_7e15818f", "scenario": "a", "scenario_id": "scenario_a",
 "variant": "ground_truth_edit", "run_kind": "SIMULATED_REPLAY", "status": "COMPLETED",
 "created_at": "…Z", "started_at": "…Z", "finished_at": "…Z", "error": null,
 "session_id": "c66e087f-…", "tenant_id": "sandbox-scenario_a",
 "stages": {"curation": {"state": "COMPLETED", "started_at": "…", "finished_at": "…",
                         "detail": {"raw_lines": 14, "observables": 9, …}}, …}}
```

### `model` (per COP)

Block 2: a COP whose only recorded invocations are UnavailableProvider refusals (`provider: none`, `error: unavailable…`) is `no_model_call` with `provider_unavailable: n`; no model was called.


Derived only from that decision's `cop_llm_invocations` rows:
- `no_model_call`: no invocation recorded (Block 1: all 18, dry run with `UnavailableProvider`)
- `scripted`: invocations with `simulated = true`
- `live`: invocations with `simulated = false`, with `providers`

### `provenance` node

```json
{"ref": "metric:insights.failed", "kind": "metric", "resolved": true, "metric_event_id": "…",
 "value": 1, "state": "WARNING", "basis": "outcomes", "observable_refs_recorded": true,
 "observables": [{"observable_id": "…", "observable_type": "tool_request",
                  "raw_refs": ["raw/20261202-claude-RAW.jsonl:7", "raw/20261202-claude-RAW.jsonl:8"]}]}
```
(Shape as produced for `insights.failed` in a Scenario A run. In Scenario A no COP claim cites
`insights.failed` directly, so the metric → observable → RAW chain is reached through `/metrics` and
`/observables`; COP claims cite session-level metrics, `finding:` and `tool:` refs.)

Other kinds: `finding` (→ `{cop, decision_id, label}` in the same run), `tool` (→ `tool_call` row).
Unknown kinds are returned with `resolved: null` and a reason.

## UNKNOWN / INCONCLUSIVE

Values are passed through as persisted: metric `state: UNKNOWN`, COP `label: INCONCLUSIVE`,
`decision_status: MISSING_DEPENDENCY`, verifier `NOT_RUN`. The API and page do not map them to anything else.

## Files per run (`$SIGNAL_SANDBOX_DIR/<run_id>/`)

`raw/<date>-claude-RAW.jsonl`, `observables.jsonl`, `metrics.jsonl`, `cops.sqlite`
(`cop_decisions`, `cop_llm_invocations`, `cop_tool_calls`, `cop_memory_records`, `cop_memory_access_log`;
same columns as `collector/cops_runtime_schema.sql`), `trace.json`. Registry: `$SIGNAL_SANDBOX_DIR/runs.sqlite`.

## Block 2 additions

- Stage `tenant_history` runs first: builds (once, under a lock) or verifies by digest the tenant's frozen history (`sandbox_history`), then stage `enterprise_reference` records the reference version, digest and artifact names given to the COPs.
- Per run, `$SIGNAL_SANDBOX_DIR/<run_id>/` also holds `artifacts.json` (references) and `source_events.jsonl` (history + this run's keyed RAW events). `cops.sqlite` starts as a copy of the tenant's `history.sqlite`; all reads that describe "this run" filter by `run_id`/`case_id`.
- History lives in `$SIGNAL_SANDBOX_DIR/enterprise/synthetic-enterprise-01/` (`history.sqlite`, `observables.jsonl`, `source_events.jsonl`, `manifest.json` with digest). Live runs never write back to it.

## Block 2.1 additions

- RAW hook line: `{received_at, payload, signal_decision?, collector_context?: {operator, operator_source: "SIGNAL_OPERATOR"|"USER", attestation: "declared"}}`. `payload` is exactly what Claude Code sent.
- Observable `extra.declared_operator`: `{value, original_field, source: "collector_environment", collector: "local_hooks", attestation: "declared", attributable: false, session_id, raw_ref}`. Never copied into `operator_email/username/id`.
- Observable `extra.sensitivity_basis` (tool calls): `{classification: CREDENTIAL_VALUE|SENSITIVE_RESOURCE|CONTENT_MENTION_ONLY|NONE, resource_tier, credential_values[], content_mentions[], content_keys[]}`. `sensitivity_tier` is 3 for a sensitive resource or a credential value; a content mention alone does not raise it.
- Trace `execution.operator_provenance`: who declared the operator passed to the collector, and `attributable: false`.
- Sandbox history version `se01-history-2`; a history built by another version is rebuilt on the next run.
