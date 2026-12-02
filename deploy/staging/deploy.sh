#!/usr/bin/env bash
# Project Signal: GCP staging for the Live sandbox. Run from the repository root of the commit to deploy.
#
#   deploy/staging/deploy.sh inventory   # read-only: who am I, what exists in the project
#   deploy/staging/deploy.sh deploy      # create/update staging resources (idempotent)
#   deploy/staging/deploy.sh verify      # run Scenario A through the deployed job and check what it stored
#
# Creates only staging resources, all named signal-staging*. Never touches Vercel, DNS or Supabase.
set -euo pipefail

PROJECT="${PROJECT:-project-signal-498410}"
REGION="${REGION:-asia-south1}"
NAME="signal-staging"
REPO="${NAME}"                                   # Artifact Registry repository
BUCKET="${PROJECT}-${NAME}-runs"                 # run records and evidence
SERVICE="${NAME}"                                # Cloud Run service: dashboard + /api
JOB="${NAME}-runner"                             # Cloud Run job: one execution per run
SA_API="${NAME}-api"
SA_RUN="${NAME}-runner"
COMMIT="$(git rev-parse --short=12 HEAD)"
IMAGE="${REGION}-docker.pkg.dev/${PROJECT}/${REPO}/signal:${COMMIT}"
G="gcloud --project=${PROJECT} --quiet"

say() { printf '\n== %s\n' "$*"; }

inventory() {
  say "gcloud"; gcloud --version | head -1
  say "account"; gcloud auth list --filter=status:ACTIVE --format='value(account)'
  say "project"; $G projects describe "$PROJECT" --format='value(projectId,projectNumber,lifecycleState)'
  say "commit to deploy"; git log -1 --format='%H %s'; git status --porcelain | head -5
  say "enabled services (relevant)"
  $G services list --enabled --format='value(config.name)' | grep -E '^(run|cloudbuild|artifactregistry|storage|iap|iam|secretmanager|logging)\.googleapis\.com$' || true
  say "Cloud Run services"; $G run services list --format='value(metadata.name,region)' 2>/dev/null || true
  say "Cloud Run jobs"; $G run jobs list --format='value(metadata.name,region)' 2>/dev/null || true
  say "buckets"; $G storage buckets list --format='value(name,location)' 2>/dev/null || true
  say "Artifact Registry"; $G artifacts repositories list --format='value(name)' 2>/dev/null || true
  say "service accounts"; $G iam service-accounts list --format='value(email)' 2>/dev/null || true
  say "billing"; $G billing projects describe "$PROJECT" --format='value(billingEnabled)' 2>/dev/null || echo "unknown"
}

deploy() {
  local ACCOUNT PNUM
  ACCOUNT="$(gcloud auth list --filter=status:ACTIVE --format='value(account)')"
  PNUM="$($G projects describe "$PROJECT" --format='value(projectNumber)')"
  [ -z "$(git status --porcelain)" ] || { echo "working tree not clean; refusing to deploy"; exit 1; }

  say "enable APIs"
  $G services enable run.googleapis.com cloudbuild.googleapis.com artifactregistry.googleapis.com \
     storage.googleapis.com iap.googleapis.com iam.googleapis.com

  say "artifact registry ${REPO}"
  $G artifacts repositories describe "$REPO" --location="$REGION" >/dev/null 2>&1 || \
    $G artifacts repositories create "$REPO" --location="$REGION" --repository-format=docker \
       --description="Project Signal staging images"

  say "bucket gs://${BUCKET} (private, uniform access)"
  $G storage buckets describe "gs://${BUCKET}" >/dev/null 2>&1 || \
    $G storage buckets create "gs://${BUCKET}" --location="$REGION" --uniform-bucket-level-access \
       --public-access-prevention

  say "service accounts"
  for sa in "$SA_API" "$SA_RUN"; do
    $G iam service-accounts describe "${sa}@${PROJECT}.iam.gserviceaccount.com" >/dev/null 2>&1 || \
      $G iam service-accounts create "$sa" --display-name="Project Signal staging ${sa#${NAME}-}"
  done
  # both may read and write objects in the staging bucket only; nothing project-wide
  for sa in "$SA_API" "$SA_RUN"; do
    $G storage buckets add-iam-policy-binding "gs://${BUCKET}" \
      --member="serviceAccount:${sa}@${PROJECT}.iam.gserviceaccount.com" --role=roles/storage.objectUser >/dev/null
  done

  say "build ${IMAGE} with Cloud Build"
  $G builds submit --region="$REGION" --config=deploy/staging/cloudbuild.yaml \
     --substitutions="_IMAGE=${IMAGE},_COMMIT=${COMMIT}" .

  say "runner job ${JOB}"
  local JOBARGS=(--image="$IMAGE" --region="$REGION" --service-account="${SA_RUN}@${PROJECT}.iam.gserviceaccount.com"
    --command=python --args=-m,cops.runner_job --tasks=1 --max-retries=0 --task-timeout=1800
    --cpu=2 --memory=2Gi --set-env-vars="SIGNAL_RUN_STORE=gs://${BUCKET},SIGNAL_COMMIT=${COMMIT}")
  if $G run jobs describe "$JOB" --region="$REGION" >/dev/null 2>&1; then
    $G run jobs update "$JOB" "${JOBARGS[@]}"
  else
    $G run jobs create "$JOB" "${JOBARGS[@]}"
  fi
  # the API may start executions of this one job (with the RUN_ID override) and nothing else
  $G run jobs add-iam-policy-binding "$JOB" --region="$REGION" \
    --member="serviceAccount:${SA_API}@${PROJECT}.iam.gserviceaccount.com" --role=roles/run.jobsExecutorWithOverrides >/dev/null

  say "service ${SERVICE} (IAP, no public access)"
  $G run deploy "$SERVICE" --image="$IMAGE" --region="$REGION" \
    --service-account="${SA_API}@${PROJECT}.iam.gserviceaccount.com" \
    --no-allow-unauthenticated --iap --cpu=1 --memory=1Gi --min-instances=0 --max-instances=2 \
    --set-env-vars="SIGNAL_RUN_STORE=gs://${BUCKET},SIGNAL_GCP_PROJECT=${PROJECT},SIGNAL_GCP_REGION=${REGION},SIGNAL_RUNNER_JOB=${JOB},SIGNAL_COMMIT=${COMMIT}"
  # IAP forwards requests to the service; only the deploying account may pass IAP
  $G run services add-iam-policy-binding "$SERVICE" --region="$REGION" \
    --member="serviceAccount:service-${PNUM}@gcp-sa-iap.iam.gserviceaccount.com" --role=roles/run.invoker >/dev/null
  $G iap web add-iam-policy-binding --resource-type=cloud-run --service="$SERVICE" --region="$REGION" \
    --member="user:${ACCOUNT}" --role=roles/iap.httpsResourceAccessor >/dev/null

  say "deployed"
  echo "commit:  $(git rev-parse HEAD)"
  echo "image:   ${IMAGE}"
  echo "service: $($G run services describe "$SERVICE" --region="$REGION" --format='value(status.url)')"
  echo "job:     ${JOB}"
  echo "bucket:  gs://${BUCKET}"
  echo "access:  ${ACCOUNT} (IAP)"
}

verify() {
  # Start a run exactly as the API does: a QUEUED record, then one job execution with RUN_ID.
  local RID T
  RID="run_$(date -u +%Y%m%dT%H%M%SZ)_$(openssl rand -hex 4)"
  T="$(date -u +%Y-%m-%dT%H:%M:%SZ)"
  say "verify: ${RID} (scenario a) through job ${JOB}"
  printf '{"run_id":"%s","scenario":"a","scenario_id":null,"variant":"ground_truth_edit","run_kind":"SIMULATED_REPLAY","status":"QUEUED","created_at":"%s","started_at":null,"finished_at":null,"error":null,"session_id":null,"tenant_id":null,"execution":null}' "$RID" "$T" \
    | $G storage cp - "gs://${BUCKET}/runs/${RID}/run.json"
  $G run jobs execute "$JOB" --region="$REGION" --wait --update-env-vars="RUN_ID=${RID}"
  $G storage cat "gs://${BUCKET}/runs/${RID}/run.json"; echo
  $G storage ls "gs://${BUCKET}/runs/${RID}/out/" | head -20
  echo "stage events: $($G storage ls "gs://${BUCKET}/runs/${RID}/stages/" | wc -l)"
  echo "RUN_ID=${RID}"
}

case "${1:-}" in
  inventory) inventory ;;
  deploy) deploy ;;
  verify) verify ;;
  *) echo "usage: $0 inventory|deploy|verify"; exit 2 ;;
esac
