"""
The sandbox tenant's history: earlier sessions, run through the same chain, before any demo run.

Recurrence, baselines (signal_metrics needs min_sessions_for_baseline = 5 other sessions of the tool),
Governance Intelligence's decision trends and Knowledge & Policy Management's precedents all need sessions
that happened before the one under review. Nothing here is written by hand: each history session is a
real scenario replay (scenario_replay.run_scenario with the sandbox enterprise), in chronological order,
and each sees only the sessions before it. Its observables, its keyed RAW source events and its COP
decisions and memory become the tenant's history.

    python -m cops.runtime.sandbox_history --root .sandbox_runs        # build once (about a minute)

Live runs copy history.sqlite into their own store and never write back, so every live run is evaluated
against the same frozen history (its digest is recorded in each run's trace).
"""

import argparse
import hashlib
import json
import os
import shutil
import time

from . import sandbox_enterprise as SE
from . import scenario_replay as SR

# Earlier work in the tenant: each ticket once as the plan was first carried out, then ticket A finished.
PLAN = (("a", "as_planned"), ("b", "as_planned"), ("c", "as_planned"), ("d", "as_planned"), ("e", "as_planned"),
        ("a", "ground_truth_edit"))
HISTORY_VERSION = "se01-history-2"   # 2: rebuilt with the Block 2.1 curation (operator provenance, sensitivity boundary)


def tenant_dir(root):
    return os.path.join(root, "enterprise", SE.TENANT)


def _jsonl(path):
    with open(path) as f:
        return [json.loads(ln) for ln in f if ln.strip()]


def _digest(path):
    h = hashlib.sha256()
    for name in ("observables.jsonl", "source_events.jsonl", "manifest_sessions.json"):
        with open(os.path.join(path, name), "rb") as f:
            h.update(f.read())
    return h.hexdigest()


def exists(root):
    """A history exists only if it was built by this history version (an older build used older curation)."""
    if not os.path.exists(os.path.join(tenant_dir(root), "manifest.json")):
        return False
    return manifest(root).get("history_version") == HISTORY_VERSION


def build(root, scenarios_dir, progress=None):
    d = tenant_dir(root)
    if os.path.exists(d):
        shutil.rmtree(d)
    os.makedirs(os.path.join(d, "runs"))
    ctx = {"history_sessions": [], "history_rows": [], "history_source_events": [], "history_store": None,
           "digest": None}
    sessions = []
    for i, (key, variant) in enumerate(PLAN, 1):
        rid = f"history-{HISTORY_VERSION}-{i:02d}-{key}-{variant}"
        if progress:
            progress("history", "ACTION", {"session": i, "of": len(PLAN), "scenario": key, "variant": variant})
        rd = os.path.join(d, "runs", rid)
        t = SR.run_scenario(scenarios_dir, key, d, variant, run_id=rid, run_dir=rd, enterprise=ctx)
        rows = _jsonl(os.path.join(rd, "observables.jsonl"))
        src = _jsonl(os.path.join(rd, "source_events.jsonl"))
        ctx["history_rows"] += rows
        ctx["history_source_events"] += src
        ctx["history_sessions"].append((t["session_id"], key))
        shutil.copyfile(os.path.join(rd, "cops.sqlite"), os.path.join(d, "history.sqlite"))
        ctx["history_store"] = os.path.join(d, "history.sqlite")
        sessions.append({"order": i, "run_id": rid, "scenario": key, "variant": variant,
                         "session_id": t["session_id"],
                         "started": min(r["occurred_at"] for r in rows), "ended": max(r["occurred_at"] for r in rows),
                         "coding_task": t["execution"]["coding_task"],
                         "labels": {r["cop"]: r["label"] for r in t["runtime"]["records"]}})
    with open(os.path.join(d, "observables.jsonl"), "w") as f:
        for r in ctx["history_rows"]:
            f.write(json.dumps(r, default=str) + "\n")
    with open(os.path.join(d, "source_events.jsonl"), "w") as f:
        for e in ctx["history_source_events"]:
            f.write(json.dumps(e, default=str) + "\n")
    with open(os.path.join(d, "manifest_sessions.json"), "w") as f:
        json.dump(sessions, f, indent=1, default=str)
    manifest = {"tenant_id": SE.TENANT, "history_version": HISTORY_VERSION, "reference_version": SE.VERSION,
                "reference_digest": SE.reference()["digest"], "built_at": time.strftime("%Y-%m-%dT%H:%M:%SZ",
                                                                                        time.gmtime()),
                "run_kind": SR.RUN_KIND, "sessions": sessions, "digest": _digest(d)}
    with open(os.path.join(d, "manifest.json"), "w") as f:
        json.dump(manifest, f, indent=1, default=str)
    return manifest


def manifest(root):
    with open(os.path.join(tenant_dir(root), "manifest.json")) as f:
        return json.load(f)


def context(root):
    """What run_scenario needs to evaluate a live run inside the tenant."""
    d = tenant_dir(root)
    m = manifest(root)
    if m.get("history_version") != HISTORY_VERSION:
        raise ValueError(f"sandbox history is {m.get('history_version')}, expected {HISTORY_VERSION}; rebuild it")
    if _digest(d) != m["digest"]:
        raise ValueError("sandbox history does not match its manifest digest; rebuild it")
    return {"history_sessions": [(s["session_id"], s["scenario"]) for s in m["sessions"]],
            "history_rows": _jsonl(os.path.join(d, "observables.jsonl")),
            "history_source_events": _jsonl(os.path.join(d, "source_events.jsonl")),
            "history_store": os.path.join(d, "history.sqlite"), "digest": m["digest"]}


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--root", required=True)
    ap.add_argument("--scenarios", default=os.path.join(os.path.dirname(__file__), "..", "..", "..", "experiments",
                                                        "scenarios_handoff", "scenarios"))
    a = ap.parse_args(argv)
    m = build(a.root, a.scenarios, progress=lambda *x: print(*x))
    print(json.dumps({"digest": m["digest"], "sessions": [(s["scenario"], s["variant"], s["session_id"])
                                                          for s in m["sessions"]]}, indent=1))


if __name__ == "__main__":
    main()
