"""
Cloud Run Job entry point: execute one Live sandbox run (RUN_ID) and store its outputs.

    RUN_ID=run_...  SIGNAL_RUN_STORE=gs://bucket  python -m cops.runner_job

Runs cops.live_api.execute, the same function the local Worker runs: the scenario driver sends hook payloads to
the unchanged collector, curation, metrics, the 18 COPs and their verifiers write the run's own SQLite store on
this execution's /tmp. Before the run is marked COMPLETED its directory is uploaded to runs/<run_id>/out/.
The tenant history is fetched from the store, or built once and stored if no run has built this version yet.
"""

import os
import sys


def main():
    os.environ.setdefault("SIGNAL_SANDBOX_DIR", "/tmp/signal-sandbox-runs")
    from cops import cloud as CL
    from cops import live_api as API
    from cops.runtime import sandbox_enterprise as SE, sandbox_history as SH

    store = CL.store_from_env()
    if store is None:
        sys.exit("SIGNAL_RUN_STORE is not set")
    rid = os.environ["RUN_ID"]
    if not API.RUN_ID_RE.match(rid):
        sys.exit(f"bad RUN_ID {rid!r}")
    reg = CL.CloudRegistry(store, API.STAGES, API.SR.RUN_KIND, API._now, API.new_run_id)
    r = reg.get(rid)
    if r is None:
        sys.exit(f"no run record for {rid}")
    if r["status"] != "QUEUED":
        print(f"{rid} is {r['status']}; not executing it again")      # a retried execution never reruns a run
        return

    def ensure_history(progress):
        return CL.fetch_or_build_history(
            store, API.SANDBOX_DIR, SE.TENANT, SH.HISTORY_VERSION, SH.tenant_dir(API.SANDBOX_DIR),
            build=lambda: SH.build(API.SANDBOX_DIR, API.SCENARIOS_DIR, progress=progress))

    def upload(rid_, rd):
        CL.upload_dir(store, rd, f"runs/{rid_}/out")
        return {"stored": f"runs/{rid_}/out/"}

    API.execute(reg, rid, ensure_history=ensure_history, before_complete=upload)
    r = reg.get(rid)
    print(f"{rid} {r['status']}")
    if r["status"] != "COMPLETED":
        sys.exit(1)


if __name__ == "__main__":
    main()
