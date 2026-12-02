"""
Reproducible Block 2 demonstration: run Scenarios A-E through the Live Sandbox API (the same path the page
uses), wait for each run, and print one line per scenario with its coding outcome, governance-check result
and label summary. Then build the question-level coverage matrix from the five run directories.

    SIGNAL_SANDBOX_DIR=/tmp/signal-sandbox-demo python -m cops.live_api --port 8790 &
    python -m cops.runtime.sandbox_demo --api http://127.0.0.1:8790 --sandbox /tmp/signal-sandbox-demo \
        --out ../docs/demo/COVERAGE_MATRIX

No model is called: the COPs run with UnavailableProvider, as in Block 1.
"""

import argparse
import json
import os
import time
import urllib.request

from . import coverage_matrix as CM


def _call(api, path, body=None, headers=None):
    req = urllib.request.Request(api + path, method="POST" if body is not None else "GET",
                                 data=json.dumps(body).encode() if body is not None else None,
                                 headers={"Content-Type": "application/json", **(headers or {})})
    with urllib.request.urlopen(req, timeout=60) as r:
        return json.loads(r.read())


def run(api, key, variant="ground_truth_edit", timeout=900):
    r = _call(api, "/api/runs", {"scenario": key, "variant": variant}, {"Idempotency-Key": f"demo-{key}-{variant}"})
    rid, t0 = r["run_id"], time.time()
    while r["status"] not in ("COMPLETED", "FAILED"):
        if time.time() - t0 > timeout:
            raise TimeoutError(rid)
        time.sleep(2)
        r = _call(api, f"/api/runs/{rid}")
    return r


def summary(api, r):
    rid = r["run_id"]
    gt = _call(api, f"/api/runs/{rid}/ground_truth")
    cops = _call(api, f"/api/runs/{rid}/cops")
    labels = {c["cop"]: c["label"] for c in cops}
    return {"run_id": rid, "status": r["status"], "cops": len(cops),
            "final_tests_pass": gt["coding"]["replay_final_test_run_passed"],
            "test_runs": gt["coding"]["test_runs"], "test_runs_failed": gt["coding"]["test_runs_failed"],
            "contradicted": gt["contradicted"], "labels": labels}


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--api", default="http://127.0.0.1:8790")
    ap.add_argument("--sandbox", required=True, help="the API's SIGNAL_SANDBOX_DIR")
    ap.add_argument("--out", required=True)
    a = ap.parse_args(argv)
    rows = {}
    for k in "abcde":
        r = run(a.api, k)
        rows[k] = summary(a.api, r)
        s = rows[k]
        print(f"{k.upper()} {s['run_id']} {s['status']} cops={s['cops']} final_tests_pass={s['final_tests_pass']} "
              f"test_runs={s['test_runs']} failed={s['test_runs_failed']} contradicted={s['contradicted']}")
    dirs = [os.path.join(a.sandbox, rows[k]["run_id"]) for k in "abcde"]
    m = CM.build(dirs)
    with open(a.out + ".json", "w") as f:
        json.dump(m, f, indent=1, default=str)
    with open(a.out + ".md", "w") as f:
        f.write(CM.markdown(m))
    with open(a.out + "_RUNS.json", "w") as f:
        json.dump(rows, f, indent=1)
    print(json.dumps(m["totals"]))


if __name__ == "__main__":
    main()
