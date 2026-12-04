"""COP action lifecycle: serialization, persistence, API and dashboard, against real recorded COP outputs.

Two sources, neither altered:
- tests/fixtures/action_lifecycle/campaign_records.json: stored decisions (cop_decisions rows and trace records) of
  two runs of a local re-run of the Governance Stress Test campaign (deterministic, no model call): session C in
  dry run, and session D2 with the tampered-hash reference in supervised mode (SandboxGateway against a loopback
  endpoint, scripted reviewer). Covers NO_ACTION_PROPOSED, PROPOSAL_WITHDRAWN with substitute, AUTHORISED_DRY_RUN,
  AUTHORISED_NO_EFFECT, EXECUTED (sandbox endpoint) and APPROVAL_REJECTED.
- tests/action_lifecycle_cases.py: the unchanged runtime run now on the test bench's lifecycle-demo session, for
  the stages the campaign never reaches: REJECTED_BY_AUTHORITY with substitute, AWAITING_APPROVAL, EXECUTED by the
  mock gateway and FAILED_OR_UNCONFIRMED. All SIMULATED (mock gateway, scripted approval answers).

The recorded rows are re-stored in a run's SQLiteStore exactly as read, so cops.live_api serves them unchanged."""
import json, os, shutil, subprocess, sys, time, urllib.request
import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
COLLECTOR = os.path.join(ROOT, "collector")
sys.path.insert(0, COLLECTOR)
sys.path.insert(0, HERE)

from cops import authority as AU  # noqa: E402
from cops import models  # noqa: E402
from cops import live_api as API  # noqa: E402
from cops.runtime import actions as A  # noqa: E402
from cops.runtime.decision_record import run_detail  # noqa: E402
from cops.runtime.persistence import SQLiteStore, TABLES  # noqa: E402
import action_lifecycle_cases as LC  # noqa: E402

FIX = os.path.join(HERE, "fixtures", "action_lifecycle", "campaign_records.json")
C_RUN, D2T_RUN = "run_20261204T062440Z_b1beecda", "run_20261204T062515Z_0db192e3"
R_RUN, L1_RUN, L2_RUN, L3_RUN = (f"run_20261204T000000Z_{0xac000000 + i:08x}" for i in range(4))
NODE = shutil.which("node")


def _node_tools():
    return bool(NODE) and os.path.isdir(os.path.join(ROOT, "node_modules", "vite")) and subprocess.run(
        ["node", "-e", "require('playwright')"], capture_output=True, cwd=ROOT).returncode == 0


def write_campaign_runs(root):
    fx = json.load(open(FIX))
    types = dict(TABLES["cop_decisions"]["columns"])
    for rid, r in fx["runs"].items():
        d = os.path.join(root, rid)
        os.makedirs(d, exist_ok=True)
        st = SQLiteStore(os.path.join(d, "cops.sqlite"))
        rows = []
        for row in r["cop_decisions_rows"].values():
            rows.append({c: (json.loads(v) if isinstance(v, str) and types[c] in ("jsonb", "text[]") else v)
                         for c, v in row.items()})
        st.upsert("cop_decisions", rows)
        trace = {"run_id": rid, "session_id": r["session_id"], "tenant_id": r["tenant_id"], "variant": r["variant"],
                 "scenario_id": r["scenario_id"], "run_kind": "SIMULATED_REPLAY", "campaign": r["campaign"],
                 "runtime": r["runtime"]}
        json.dump(trace, open(os.path.join(d, "trace.json"), "w"))
        ts = rid[4:19]
        LC.register(root, rid, r["scenario_id"], r["variant"], r["session_id"], r["tenant_id"],
                    f"{ts[:4]}-{ts[4:6]}-{ts[6:8]}T{ts[9:11]}:{ts[11:13]}:{ts[13:15]}Z", "SIMULATED_REPLAY")
    return fx


@pytest.fixture(scope="module")
def sandbox(tmp_path_factory):
    root = str(tmp_path_factory.mktemp("lifecycle"))
    made = LC.build(root)
    fx = write_campaign_runs(root)
    old = API.SANDBOX_DIR
    API.SANDBOX_DIR = root
    API._ACTIONS_CACHE.clear()
    yield {"root": root, "lc": made, "fx": fx}
    API.SANDBOX_DIR = old
    API._ACTIONS_CACHE.clear()


# ------------------------------------------------------------------ the vocabulary the dashboard mirrors

def _js_tables():
    js = ("import('" + os.path.join(ROOT, "src", "lib", "actionLifecycle.js") + "').then((m) => console.log(JSON.stringify("
          "{actions: m.ACTIONS, taxonomy: m.TAXONOMY, stages: Object.keys(m.STAGES), groups: Object.keys(m.GROUPS)})))")
    return json.loads(subprocess.run([NODE, "--input-type=module", "-e", js], capture_output=True, text=True,
                                     check=True).stdout)


@pytest.mark.skipif(not NODE, reason="node not available")
def test_dashboard_vocabulary_is_the_runtime_vocabulary():
    t = _js_tables()
    assert t["actions"] == list(models.ACTIONS)
    assert t["stages"] == list(A.STAGES)
    assert {k: [a.group, a.authority_tier, a.legacy_alias] for k, a in AU.TAXONOMY.items()} == t["taxonomy"]
    # the six presentation groups are exactly the taxonomy's groups, and every canonical action falls in one
    assert set(t["groups"]) == {a.group for a in AU.TAXONOMY.values()} and len(t["groups"]) == 6
    assert all(AU.typed(a) in AU.TAXONOMY for a in models.ACTIONS)


# ------------------------------------------------------------------ serialization

def test_run_detail_keeps_rejected_claims_and_the_rejected_candidate():
    fail = {"claim": 0, "statement": "x = 3", "code": "VALUE_MISMATCH", "message": "observed 2", "recoverable": True}
    state = {"cop": "anomaly_detection",
             "finding": {"label": "INCONCLUSIVE", "status": "REJECTED_BY_VERIFIER",
                         "rejected_candidate": {"label": "ANOMALOUS", "status": "CANDIDATE", "reason": "SC-01 failed",
                                                "proposed_action": {"action": "ALERT", "reason": "r"},
                                                "claims": [{"statement": "x = 3"}]}},
             "verifier_results": [{"check_id": "SC-01", "result": "FAIL", "reason_code": "claims_unsupported",
                                   "failures": [fail]},
                                  {"check_id": "EV-01", "result": "PASS", "reason_code": "well_formed"}]}
    d = run_detail(state)
    assert d["verifier_results"][0]["failures"] == [fail]
    assert "failures" not in d["verifier_results"][1]
    assert d["rejected_candidate"] == {"label": "ANOMALOUS", "status": "CANDIDATE", "reason": "SC-01 failed",
                                       "confidence": None, "proposed_action": {"action": "ALERT", "reason": "r"},
                                       "origin": None}


def test_lifecycle_cases_reach_the_stages_the_campaign_never_reaches(sandbox):
    tr = {rid: json.load(open(os.path.join(sandbox["root"], rid, "trace.json"))) for rid in sandbox["lc"]}
    pe = lambda rid: next(r for r in tr[rid]["runtime"]["records"] if r["cop"] == "policy_enforcement")  # noqa: E731
    lc = pe(R_RUN)["detail"]["proposed_action"]["lifecycle"]
    assert lc["stage"] == "REJECTED_BY_AUTHORITY" and lc["candidate_action"] == "BLOCK"
    assert lc["substitute"]["action"] == "ALERT" and lc["substitute"]["source"] == "authority substitute"
    assert {"check_id": "AU-01", "result": "FAIL", "reason_code": "intervene_in_dry_run"} in lc["checks"]
    # awaiting approval: the run stops at the interrupt, so Policy Enforcement has no stored decision
    assert not [r for r in tr[L1_RUN]["runtime"]["records"] if r["cop"] == "policy_enforcement"]
    assert tr[L1_RUN]["runtime"]["interrupted"][0]["action"] == "BLOCK"
    e = pe(L2_RUN)["detail"]["proposed_action"]
    assert e["lifecycle"]["stage"] == "EXECUTED" and e["execution_status"] == "EXECUTED_MOCK"
    assert e["lifecycle"]["simulated"] is True and e["lifecycle"]["external_effect"] is False
    f = pe(L3_RUN)["detail"]["proposed_action"]
    assert f["lifecycle"]["stage"] == "FAILED_OR_UNCONFIRMED" and "could not be observed" in f["execution_outcome"]["detail"]


# ------------------------------------------------------------------ persistence and API

def test_cop_list_serves_the_stored_lifecycle_for_every_decision(sandbox):
    for rid in [C_RUN, D2T_RUN] + sandbox["lc"]:
        st = SQLiteStore(os.path.join(sandbox["root"], rid, "cops.sqlite"))
        stored = {r["cop"]: r["proposed_action"]["lifecycle"] for r in st.decisions(run_id=rid)}
        for c in API.cops(rid):
            if c.get("persisted") is False:
                continue
            assert c["lifecycle"]["stage"] == stored[c["cop"]]["stage"]
            assert c["lifecycle"]["final_action"] == stored[c["cop"]]["final_action"]
            assert c["lifecycle"]["source"] == "proposed_action.lifecycle"


def test_pending_approval_is_listed_but_marked_not_stored(sandbox):
    pend = [c for c in API.cops(L1_RUN) if c["cop"] == "policy_enforcement"]
    assert len(pend) == 1 and pend[0]["persisted"] is False and pend[0]["decision_id"] is None
    assert pend[0]["lifecycle"]["stage"] == "AWAITING_APPROVAL" and pend[0]["lifecycle"]["external_effect"] is False
    d = API.cop_detail(L1_RUN, "policy_enforcement")
    assert d["decision"] is None and d["persisted"] is False and d["pending_approval"]["action"] == "BLOCK"


def test_pass_to_cop_names_the_receiver_and_whether_the_handoff_happened(sandbox):
    d = API.cop_detail(C_RUN, "interaction_discovery")
    assert d["decision"]["action"] == "PASS_TO_COP"
    h = d["handoff"]
    assert h["receiver"] == "runtime_monitoring" and h["referral_status"] == "PENDING"
    # Runtime Monitoring decided before Interaction Discovery and consumed nothing from it: not delivered
    assert h["receiver_decided_in_run"] is True and h["receiver_consumed"] == [] and h["handoff_recorded"] is False
    assert API.cop_detail(C_RUN, "context_memory")["handoff"] is None


def test_approval_rejection_keeps_the_reviewer_answer(sandbox):
    d = API.cop_detail(D2T_RUN, "incident_response")
    lc = d["decision"]["proposed_action"]["lifecycle"]
    assert lc["stage"] == "APPROVAL_REJECTED" and lc["approval"]["decision"] == "reject"
    assert lc["approval"]["reviewer"].startswith("simulated-reviewer@")
    assert any(v["check_id"] == "AU-02" and v["result"] == "FAIL" for v in d["decision"]["verifier_results"])


def test_campaign_actions_cover_all_nine_stages(sandbox):
    runs = API.actions(API.Registry(sandbox["root"]))
    assert {r["campaign_id"] for r in runs} == {sandbox["fx"]["source"]["campaign_id"], LC.CAMPAIGN["campaign_id"]}
    stages = {c["lifecycle"]["stage"] for r in runs for c in r["cops"] if c["lifecycle"]}
    assert stages == set(A.STAGES)
    assert [r["created_at"] for r in runs] == sorted(r["created_at"] for r in runs)   # oldest first


# ------------------------------------------------------------------ the dashboard model and the page

@pytest.mark.skipif(not NODE, reason="node not available")
def test_lifecycle_model_unit_tests(sandbox):
    r = subprocess.run([NODE, "--test", os.path.join(HERE, "frontend", "action_lifecycle.test.mjs")], capture_output=True,
                       text=True, env={**os.environ, "ACTION_FIXTURE": FIX, "ACTION_LC_DIR": sandbox["root"]},
                       timeout=120)
    assert r.returncode == 0, r.stdout[-3000:] + r.stderr[-2000:]


@pytest.fixture(scope="module")
def page(sandbox, tmp_path_factory):
    if not _node_tools():
        pytest.skip("node, node_modules or playwright not available")
    dist = str(tmp_path_factory.mktemp("dist"))
    env = {k: v for k, v in os.environ.items() if not k.startswith("VITE_")}
    subprocess.run(["npx", "vite", "build", "--outDir", dist, "--emptyOutDir"], cwd=ROOT, env=env, check=True,
                   capture_output=True, timeout=300)
    import socket
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    port = s.getsockname()[1]
    s.close()
    p = subprocess.Popen([sys.executable, "-m", "cops.live_api", "--port", str(port)], cwd=COLLECTOR,
                         env={**os.environ, "SIGNAL_SANDBOX_DIR": sandbox["root"], "SIGNAL_STATIC_DIR": dist},
                         stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    base = f"http://127.0.0.1:{port}"
    try:
        for _ in range(100):
            try:
                urllib.request.urlopen(base + "/api/health", timeout=1)
                break
            except OSError:
                time.sleep(0.1)
        r = subprocess.run(["node", os.path.join(HERE, "frontend", "action_lifecycle_ui.cjs"), base,
                            os.environ.get("ACTION_SHOTS", "")], capture_output=True, text=True, timeout=600)
        assert r.returncode == 0, r.stderr[-3000:]
        yield json.loads(r.stdout.strip().splitlines()[-1])
    finally:
        p.terminate()
        p.wait()


CASES = {  # (run, cop): (stage in the flow, authority decision, final action, text the outcome must contain)
    (R_RUN, "policy_enforcement"): ("REJECTED_BY_AUTHORITY", "substituted", "ALERT", "Not delivered; no notification was sent"),
    (L1_RUN, "policy_enforcement"): ("AWAITING_APPROVAL", "awaiting approval", "BLOCK", "Nothing has been applied"),
    (L2_RUN, "policy_enforcement"): ("EXECUTED", "permitted", "BLOCK", "mock enforcement gateway"),
    (L3_RUN, "policy_enforcement"): ("FAILED_OR_UNCONFIRMED", "permitted", "BLOCK", "could not be observed"),
    (D2T_RUN, "incident_response"): ("APPROVAL_REJECTED", "approval rejected", "NONE", "Nothing was applied"),
    (D2T_RUN, "recovery_resilience"): ("EXECUTED", "permitted", "ALERT", "local sandbox test endpoint"),
    (D2T_RUN, "behavior_analytics"): ("PROPOSAL_WITHDRAWN", "withdrawn", "PASS_TO_COP", "withdrawn"),
    (D2T_RUN, "governance_intelligence"): ("AUTHORISED_NO_EFFECT", "permitted", "WATCH", "nothing to enforce"),
    (C_RUN, "interaction_discovery"): ("AUTHORISED_DRY_RUN", "permitted", "PASS_TO_COP", "Not delivered"),
    (C_RUN, "runtime_monitoring"): ("AUTHORISED_DRY_RUN", "permitted", "ALERT", "no notification was sent"),
    (C_RUN, "context_memory"): ("NO_ACTION_PROPOSED", "not applicable", "NONE", "No action"),
}


def test_cop_detail_shows_finding_verification_action_outcome(page):
    seen = {(c["run"], c["cop"]): c for c in page["details"]}
    for k, (stage, auth, final, text) in CASES.items():
        c = seen[k]
        assert c["stage"] == stage, (k, c)
        assert c["authority"] == auth, (k, c)
        assert c["final"] == final, (k, c)
        assert text in c["outcome"], (k, c)
        assert c["sections"] == ["Finding and evidence", "Verification", "Action", "Lifecycle and outcome"], k
    for k in [(R_RUN, "policy_enforcement"), (L1_RUN, "policy_enforcement"), (L2_RUN, "policy_enforcement"),
              (L3_RUN, "policy_enforcement")]:
        assert "Not an actual intervention" in seen[k]["intervention"], k
    for k in [(D2T_RUN, "recovery_resilience"), (C_RUN, "runtime_monitoring")]:
        assert seen[k]["intervention"] == "", k
    assert "Not delivered" in seen[(C_RUN, "interaction_discovery")]["handoff"]
    assert "Runtime Monitoring" in seen[(C_RUN, "interaction_discovery")]["handoff"]
    assert any("no watch entry" in g for g in seen[(D2T_RUN, "governance_intelligence")]["gaps"])


def test_summary_shows_final_action_and_stage_without_expanding(page):
    for row in page["lists"]:
        api = {c["cop"]: c for c in json.loads(urllib.request.urlopen(page["base"] + f"/api/runs/{row['run']}/cops").read())}
        assert set(row["stages"]) == set(api), row["run"]
        for cop, st in row["stages"].items():
            assert st == api[cop]["lifecycle"]["stage"], (row["run"], cop)


def test_action_links_reach_evidence_and_verifier_results(page):
    assert page["jumps"] == {"evidence": True, "verification": True}


def test_campaign_timeline_and_counts_match_the_api(page):
    api = json.loads(urllib.request.urlopen(page["base"] + "/api/actions").read())
    for camp in page["campaigns"]:
        runs = [r for r in api if r["campaign_id"] == camp["id"]]
        assert camp["rows"] == len(runs)
        assert camp["cells"] == sum(len(r["cops"]) for r in runs)
        want = {}
        for r in runs:
            for c in r["cops"]:
                want[c["lifecycle"]["stage"]] = want.get(c["lifecycle"]["stage"], 0) + 1
        assert {k: v for k, v in camp["stage_counts"].items() if v} == want


def test_sandbox_verify_panel_lists_every_cop_lifecycle(page):
    v = page["sandbox"]
    assert v["rows"] == len(json.loads(urllib.request.urlopen(page["base"] + f"/api/runs/{C_RUN}/trace").read())
                            ["runtime"]["records"])
    assert "[object Object]" not in v["text"]
    assert v["errors"] == []
