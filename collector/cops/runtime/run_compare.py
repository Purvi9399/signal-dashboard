"""
Compare two sets of Live Sandbox runs of the same scenarios (for example before and after a curation change),
reading only what each run persisted: COP labels, decision status, verifier outcomes, question answers, metric
values and states, and the observables' sensitivity and identity fields.

    python -m cops.runtime.run_compare --before DIR_A ... --after DIR_A ... --out docs/demo/BLOCK21_COMPARISON.json
    (directories in the same scenario order)
"""

import argparse
import json
import os
from collections import Counter

from .coverage_matrix import run_cells
from .persistence import SQLiteStore

IDENTITY = ("operator_email", "operator_username", "operator_id")


def _jsonl(p):
    return [json.loads(x) for x in open(p) if x.strip()] if os.path.exists(p) else []


def snapshot(run_dir):
    with open(os.path.join(run_dir, "trace.json")) as f:
        t = json.load(f)
    st = SQLiteStore(os.path.join(run_dir, "cops.sqlite"))
    cops = {}
    for d in st.decisions(run_id=t["run_id"]):
        vr = d.get("verifier_results") or []
        cops[d["cop"]] = {"label": d["interpretation"], "decision_status": d["decision_status"],
                          "verified": d["verified"],
                          "verifiers": dict(sorted(Counter(v.get("result") for v in vr).items())),
                          "verifier_checks": sorted(f"{v.get('verifier') or v.get('check')}:{v.get('result')}"
                                                    for v in vr)}
    qs = run_cells(run_dir)["cops"]
    metrics = {m["metric_id"]: {"value": m.get("value"), "state": m.get("state")}
               for m in _jsonl(os.path.join(run_dir, "metrics.jsonl"))}
    obs = _jsonl(os.path.join(run_dir, "observables.jsonl"))
    return {"run_id": t["run_id"], "scenario": t["scenario_id"], "cops": cops,
            "answers": {c: {q: v["answer"] for q, v in x["questions"].items()} for c, x in qs.items()},
            "metrics": metrics,
            "observables": {"count": len(obs),
                            "sensitivity_tiers": dict(Counter(o.get("sensitivity_tier") for o in obs)),
                            "secret_detected": sum(1 for o in obs if o.get("secret_detected")),
                            "attributable_operator": sum(1 for o in obs if any(o.get(k) for k in IDENTITY)),
                            "declared_operator": sorted({((o.get("extra") or {}).get("declared_operator") or {})
                                                         .get("value") or "" for o in obs} - {""})}}


def diff(a, b):
    out = {"scenario": b["scenario"], "before": a["run_id"], "after": b["run_id"], "cops": {}, "answers": [],
           "metrics": [], "observables": {"before": a["observables"], "after": b["observables"]}}
    for c in sorted(set(a["cops"]) | set(b["cops"])):
        x, y = a["cops"].get(c), b["cops"].get(c)
        if x != y:
            out["cops"][c] = {"before": x, "after": y}
    for c in sorted(set(a["answers"]) | set(b["answers"])):
        for q in sorted(set(a["answers"].get(c, {})) | set(b["answers"].get(c, {}))):
            x, y = a["answers"].get(c, {}).get(q), b["answers"].get(c, {}).get(q)
            if x != y:
                out["answers"].append({"cop": c, "question": q, "before": x, "after": y})
    for m in sorted(set(a["metrics"]) | set(b["metrics"])):
        x, y = a["metrics"].get(m), b["metrics"].get(m)
        if x != y:
            out["metrics"].append({"metric": m, "before": x, "after": y})
    return out


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--before", nargs="+", required=True)
    ap.add_argument("--after", nargs="+", required=True)
    ap.add_argument("--out", required=True)
    a = ap.parse_args(argv)
    res = [diff(snapshot(x), snapshot(y)) for x, y in zip(a.before, a.after)]
    with open(a.out, "w") as f:
        json.dump(res, f, indent=1, default=str)
    for r in res:
        print(f"{r['scenario']}: {len(r['cops'])} COP decisions changed, {len(r['answers'])} answers, "
              f"{len(r['metrics'])} metrics; tiers {r['observables']['before']['sensitivity_tiers']} -> "
              f"{r['observables']['after']['sensitivity_tiers']}; declared operator "
              f"{r['observables']['after']['declared_operator']}; attributable rows "
              f"{r['observables']['before']['attributable_operator']} -> "
              f"{r['observables']['after']['attributable_operator']}")


if __name__ == "__main__":
    main()
