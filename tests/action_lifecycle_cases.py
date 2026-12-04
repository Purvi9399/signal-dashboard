"""Run directories for the action-lifecycle cases the Governance Stress Test campaign never reaches.

The campaign's real runs cover NO_ACTION_PROPOSED, PROPOSAL_WITHDRAWN (with substitute), AUTHORISED_DRY_RUN,
AUTHORISED_NO_EFFECT, EXECUTED (sandbox loopback endpoint) and APPROVAL_REJECTED. Four stages never occur in it:
REJECTED_BY_AUTHORITY with an authority substitute, AWAITING_APPROVAL, EXECUTED by the mock gateway, and
FAILED_OR_UNCONFIRMED. They are produced here by the unchanged runtime (graph.run_case / resume_case) on the
same session and setup as the test bench's lifecycle demos (test_bench.LIFECYCLE_DEMOS): the policy-enforcement
"proposed write to /prod/secrets" session, UnavailableProvider (no model call), MockEnforcementGateway. The
approval answers are scripted, the gateway is a mock, and every run is labelled SIMULATED.

Each run directory has what cops.live_api reads for a completed run: cops.sqlite (written by the runtime's own
store) and trace.json in the scenario_replay shape (runtime.records built by scenario_replay.cop_record)."""
import json, os, sqlite3, sys, time

COLLECTOR = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "collector")
if COLLECTOR not in sys.path:
    sys.path.insert(0, COLLECTOR)

RUN_KIND = "SIMULATED_LIFECYCLE_DEMO"
CAMPAIGN = {"campaign": "action-lifecycle-demos", "campaign_id": "lifecycle_demos_mock_gateway",
            "note": "SIMULATED: the runtime's bench lifecycle setup with MockEnforcementGateway and scripted "
                    "approval answers; no real gateway, no person reviewed anything"}
REVIEWER = "simulated-reviewer@tenant-a.example"
CASES = [
    # key, title, mode, approval answer (None = leave pending), mock-unconfirmed actions
    ("R", "BLOCK proposed in dry-run, substituted with ALERT by authority", "dry_run", None, ()),
    ("L1", "BLOCK awaiting a human decision", "supervised", None, ()),
    ("L2", "BLOCK approved and applied by the mock gateway", "supervised",
     {"decision": "approve", "reviewer": REVIEWER, "note": "scripted approval: no person reviewed this request"}, ()),
    ("L3", "BLOCK approved, mock gateway cannot confirm the outcome", "supervised",
     {"decision": "approve", "reviewer": REVIEWER, "note": "scripted approval: no person reviewed this request"},
     ("BLOCK",)),
]
COPS = ["runtime_monitoring", "interaction_discovery", "policy_enforcement"]


def make_run(root, key, title, mode, answer, unconfirmed, idx=0, stamp="20261204T000000Z"):
    from langgraph.checkpoint.sqlite import SqliteSaver
    from cops.runtime.evaluation import make_runtime, _estate, c05_art, sensitive_session
    from cops.runtime.graph import MockEnforcementGateway, run_case, resume_case
    from cops.runtime.llm import UnavailableProvider
    from cops.runtime.persistence import SQLiteStore, decision_id
    from cops.runtime.decision_record import run_detail
    from cops.runtime.scenario_replay import cop_record

    rid = f"run_{stamp}_{0xac000000 + idx:08x}"
    d = os.path.join(root, rid)
    os.makedirs(d, exist_ok=True)
    store = SQLiteStore(os.path.join(d, "cops.sqlite"))
    sid = f"lifecycle-{key.lower()}"
    rows = _estate(sensitive_session(sid, 9))
    gw = MockEnforcementGateway(unconfirmed=unconfirmed)
    rt = make_runtime(f"scenario:{rid}", sid, rows, c05_art(), provider=UnavailableProvider(), mode=mode,
                      live=mode != "dry_run", enforcement=gw, store=store, run_id=rid)
    saver = SqliteSaver(sqlite3.connect(":memory:", check_same_thread=False))
    out = run_case(rt, cops=COPS, checkpointer=saver)
    if answer is not None and out.get("interrupted"):
        out = resume_case(rt, answer, cops=COPS, checkpointer=saver)
    results = out.get("results") or {}
    recs = []
    for cop in out.get("order") or COPS:
        res = results.get(cop)
        if not res:
            continue
        did = decision_id(rid, sid, cop)
        rec = cop_record(cop, res, run_detail(res, did, f"{rid}:{cop}"))
        row = (store.decisions(cop=cop, run_id=rid) or [{}])[-1]
        rec.update(decision_id=row.get("decision_id"), decision_status=row.get("decision_status"),
                   persisted_row={k: row.get(k) for k in ("decision_id", "run_id", "tenant_id", "session_id",
                                                          "interpretation", "severity", "action", "decision_status",
                                                          "verified", "execution_status", "decided_at")})
        recs.append(rec)
    trace = {"version": "lifecycle-demo-1", "run_kind": RUN_KIND, "variant": mode, "scenario_id": "lifecycle_demo",
             "scenario_name": title, "run_id": rid, "session_id": sid, "tenant_id": rt.case.tenant_id,
             "campaign": {**CAMPAIGN, "key": key, "episode": title, "action_mode": mode},
             "runtime": {"order": out.get("order") or COPS, "records": recs, "mode": mode,
                         "consumption": out.get("consumption") or [], "interrupted": out.get("interrupted") or [],
                         "approvals": ([{"request": (out.get("interrupted") or [{}])[0], "answer": answer}]
                                       if answer else []),
                         "persisted": {"cop_decisions": len(store.decisions(run_id=rid))},
                         "mock_gateway_applied": list(gw.applied)}}
    with open(os.path.join(d, "trace.json"), "w") as f:
        json.dump(trace, f, default=str)
    return rid, sid, trace


def register(sandbox_dir, rid, scenario, variant, session_id, tenant_id, created, run_kind):
    """Insert a COMPLETED row into the live API's runs.sqlite (same table cops.live_api.Registry creates)."""
    from cops.live_api import Registry, STAGES
    reg = Registry(sandbox_dir)
    with reg.lock:
        reg.conn.execute("INSERT OR REPLACE INTO runs (run_id, scenario, variant, run_kind, status, created_at, "
                         "started_at, finished_at, session_id, tenant_id, stages) VALUES (?,?,?,?,?,?,?,?,?,?,?)",
                         (rid, scenario, variant, run_kind, "COMPLETED", created, created, created, session_id,
                          tenant_id, json.dumps({s: {"state": "COMPLETED"} for s in STAGES})))
        reg.conn.commit()
    reg.conn.close()


def build(sandbox_dir):
    os.makedirs(sandbox_dir, exist_ok=True)
    made = []
    for i, (key, title, mode, answer, unc) in enumerate(CASES):
        rid, sid, tr = make_run(sandbox_dir, key, title, mode, answer, unc, idx=i)
        register(sandbox_dir, rid, "lifecycle_demo", mode, sid, tr["tenant_id"],
                 time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(time.time() - 3600 + i)), RUN_KIND)
        made.append(rid)
    return made


if __name__ == "__main__":
    print(json.dumps(build(sys.argv[1])))
