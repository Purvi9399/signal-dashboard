# GCP deployment plan (not deployed)

Status: plan only. Nothing in GCP was created. Vercel production, the domain
(`projectsignal.codingagents.site`), DNS, the production Supabase project and existing credentials were not touched.

Repository today: no Dockerfile, no Cloud Build/Run config, no Terraform. Everything below is new work.

## 1. Recommendation in one paragraph

Serve the React/Vite build as static files (Cloud Storage + HTTPS load balancer with Cloud CDN, or Firebase
Hosting), put the run API on **Cloud Run (service)**, execute each run as a **Cloud Run job execution**, keep
**Supabase** as the system of record for run state and outputs (new tables, needs team sign-off per D-0006),
keep RAW/trace artefacts in **Cloud Storage**, and leave Redis out until a feature needs it.

## 2. Frontend: static hosting vs Cloud Run

| Option | For | Against |
|---|---|---|
| **Static (GCS + LB + CDN, or Firebase Hosting)** — recommended | The app is a pure Vite build with no SSR; cheapest; CDN; `/api/*` routed to Cloud Run by the LB URL map (or Firebase rewrites) so the page's relative `/api` calls keep working | LB has a fixed monthly cost (Firebase Hosting avoids it) |
| Cloud Run serving the build (nginx) | One platform for everything | Pays for container time to serve static files; cold starts on first page view |

Build: `npm ci && npm run build` → `dist/`. `VITE_SUPABASE_URL`/`VITE_SUPABASE_KEY` (anon) are build-time
values, as on Vercel today; `VITE_SIGNAL_API_BASE` stays empty when `/api` is same-origin.

## 3. API and runs

### 3.1 Does the runner work on Cloud Run?

Checked against what the runner needs:

| Need | Cloud Run | Note |
|---|---|---|
| Python 3.11+, `langgraph`, `langgraph-checkpoint-sqlite`, `pydantic` (`collector/requirements-cops-runtime.txt`) | Yes | Container image |
| Subprocess `python signal_claude_hooks.py` per hook payload | Yes | Same image |
| `pytest` inside the scenario workspace (Scenario A runs it) | Yes | Add `pytest` to the image |
| Writable temp dir for workspace, RAW, `cops.sqlite` | Yes (in-memory `/tmp`) | Counts against memory; ephemeral, so outputs must be copied out at the end of the run |
| 5–6 s per scripted Scenario A run; minutes for a real agent; ~7–8 min for live COP model steps | Service requests time out at max 60 min; jobs up to 24 h | Long work belongs in a job, not the request |
| One run per process (the driver writes per-run files; `SQLiteStore` is a local file) | Job task = one run | No shared local state between instances |

So: **API = Cloud Run service** (create run, read state), **runner = Cloud Run job**, one execution per
run, started by the API via the Cloud Run Admin API (`jobs.run` with `run_id` as an override env var).
The in-process `Worker` thread in `live_api.py` is replaced by that call; `scenario_replay.run_scenario` is
unchanged.

### 3.2 Persistence (no SQLite file in a stateless container)

The local `runs.sqlite` and per-run `cops.sqlite` are **not** carried to GCP as files. Target:

| Data | Store | Writer |
|---|---|---|
| Run registry + stage events | Supabase tables `sandbox_runs`, `sandbox_run_stages` (new; needs D-0006 sign-off) | API creates; job updates stages through the same `progress` callback |
| COP decisions, invocations, tool calls, memory | Supabase `cop_decisions` (exists) + runtime tables from `collector/cops_runtime_schema.sql` (migration written on `feat/cops-continuous-pipeline`, **not applied**) via the existing `SupabaseRuntimeWriter` | job, at the end of `cop_evaluation` |
| Observables, metric events | Supabase `observables` (exists, production) and `metric_events` (exists) — **only with a sandbox tenant/flag and team sign-off**, otherwise a separate sandbox Supabase project | job |
| RAW hook file, `trace.json` | Cloud Storage `gs://<bucket>/runs/<run_id>/` | job |

Recommended first step: a **separate Supabase project for the sandbox** (or a schema) so demo runs never
mix with production telemetry; decide before deploy.

Within a job the runtime can keep using `SQLiteStore` on `/tmp` and copy rows to Supabase at the end, or
use the Supabase writer directly; both reuse existing code.

### 3.3 Redis

Not needed for Block 1: stage updates are rows polled by the page. Redis (Memorystore) would only be
justified by (a) push updates at scale (SSE fan-out) or (b) the existing `signal_live_api.py` Redis window.
Memorystore needs a VPC connector and has a fixed hourly cost; defer.

## 4. Real coding-agent runs: isolation

Scripted replay only executes the scenario's own `pytest`. A real agent (`claude -p`, Codex, …) executes
arbitrary model-chosen commands, so it must run:
- in its own Cloud Run job execution (gVisor sandbox), never in the API service;
- with a dedicated service account that has **no** IAM roles except writing its own `runs/<run_id>/` prefix
  (or nothing at all, with outputs returned by the orchestrating step);
- with only the model API key it needs, from Secret Manager, never the Supabase service-role key;
- with egress restricted (Direct VPC egress + firewall / Cloud NAT allowlist to the model API host);
- with CPU/memory/timeout limits and a per-run cost cap.

Real-agent runs also need purvi's approval (standing rule: no real LLM calls without explicit approval).

## 5. Secrets and service accounts

| Secret | Where | Used by |
|---|---|---|
| Supabase anon key | build-time env for the static build (already public in the browser today) | frontend |
| Supabase service-role key (sandbox project) | Secret Manager | runner job only |
| `SIGNAL_API_TOKEN` or IAP | Secret Manager / IAP | API |
| Model API key (only if approved) | Secret Manager | real-agent / live-COP job only |

Service accounts: `signal-api` (run jobs, read run state), `signal-runner` (write sandbox Supabase + its
GCS prefix), `signal-agent` (real agent; minimal). No keys committed; nothing copied from Vercel.

## 6. Network and access

- API behind the same LB as the static site (`/api/*`), or Identity-Aware Proxy for a closed demo.
- Cloud Run ingress: internal + load balancer.
- Rate-limit `POST /api/runs` (Cloud Armor rule) and keep one concurrent run per scenario per user.

## 7. Build and deploy commands (for staging, when approved)

```bash
# images
gcloud builds submit --tag REGION-docker.pkg.dev/PROJECT/signal/api:$(git rev-parse --short HEAD) .
# API service
gcloud run deploy signal-api --image …/api:TAG --region REGION --service-account signal-api@… \
  --ingress internal-and-cloud-load-balancing --set-secrets SIGNAL_API_TOKEN=signal-api-token:latest
# runner job
gcloud run jobs create signal-runner --image …/api:TAG --region REGION --service-account signal-runner@… \
  --task-timeout 3600 --max-retries 0 --command python --args -m,cops.runner_job
# frontend
npm ci && npm run build && gsutil -m rsync -r -d dist gs://signal-web-staging
```
(`cops.runner_job` does not exist yet: a ~30-line entry point that reads `RUN_ID`, calls
`run_scenario(..., progress=supabase_stage_writer)`, uploads artefacts.)

## 8. Cost drivers and billing alerts

- Model tokens for real agents and live COP steps (target $1/session, vision doc §10). Largest driver.
- Cloud Run job CPU-seconds (scripted run ≈ seconds; agent run ≈ minutes).
- Load balancer fixed fee (avoidable with Firebase Hosting).
- Supabase plan (existing).
- Memorystore if ever added.

Set a project budget with alerts at 50/90/100 %, a separate budget on the model provider, and a per-run
token cap in the runner.

## 9. Staging steps

1. Team decisions: sandbox Supabase project vs production tables; apply runtime-table migration there.
2. Dockerfile for `collector/` (python 3.11-slim + requirements + pytest).
3. `cops.runner_job` entry point + Supabase stage writer; switch `live_api.py` Worker to `jobs.run`.
4. Staging GCP project, service accounts, secrets.
5. Deploy API + job + static build to a staging hostname (not the production domain).
6. Run Scenario A through staging; compare the 18 COP outcomes with a local run (tests already compare to
   the committed CLI run).
7. Only after sign-off: DNS for the production hostname. Vercel stays as-is until then.
