"""Live sandbox API (collector/cops/live_api.py) over real HTTP.

Scenarios A-E are started through POST /api/runs and executed by the existing driver: hook payloads into
the unchanged signal_claude_hooks.py, signal_curate (with the PostToolUseFailure fix), signal_metrics,
the 18 COPs via graph.run_case and the run's own SQLiteStore, inside the synthetic sandbox enterprise with
the tenant history built on the first run (Block 2). No model is called."""
import json, os, sys, threading, time, urllib.request, urllib.error
import pytest
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "collector"))

from cops import live_api as API
from cops.specs import SPECS
from cops.runtime import sandbox_enterprise as SE, sandbox_history as SH, scenario_replay as SR
from cops.runtime import scenario_ground_truth as GT
from cops.runtime.persistence import SQLiteStore

ROOT = os.path.join(os.path.dirname(__file__), "..")
COMMITTED_A = os.path.join(ROOT, "docs", "cops", "evaluation", "scenario_runs", "scenario_a__ground_truth_edit",
                           "trace.json")
ALL_COPS = {s.key for s in SPECS}


def _req(base, path, method="GET", body=None, headers=None):
    req = urllib.request.Request(base + path, method=method, headers=headers or {},
                                 data=json.dumps(body).encode() if body is not None else None)
    try:
        with urllib.request.urlopen(req, timeout=30) as r:
            return r.status, json.loads(r.read())
    except urllib.error.HTTPError as e:
        return e.code, json.loads(e.read())


def _wait(base, rid, timeout=240):
    end = time.time() + timeout
    while time.time() < end:
        _, r = _req(base, f"/api/runs/{rid}")
        if r["status"] in ("COMPLETED", "FAILED"):
            return r
        time.sleep(0.5)
    raise AssertionError(f"run {rid} did not finish")


@pytest.fixture(scope="module")
def api(tmp_path_factory):
    d = str(tmp_path_factory.mktemp("sandbox"))
    mp = pytest.MonkeyPatch()
    mp.setattr(API, "SANDBOX_DIR", d)
    srv, reg, worker = API.make_server("127.0.0.1", 0)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{srv.server_address[1]}"
    s1, r1 = _req(base, "/api/runs", "POST", {"scenario": "a"}, {"Idempotency-Key": "first"})
    s2, r2 = _req(base, "/api/runs", "POST", {"scenario": "a"}, {"Idempotency-Key": "second"})
    assert (s1, s2) == (202, 202) and r1["status"] == "QUEUED"
    done = [_wait(base, r1["run_id"]), _wait(base, r2["run_id"])]
    others = {}
    for k in "bcde":
        st, r = _req(base, "/api/runs", "POST", {"scenario": k})
        assert st == 202
        others[k] = r["run_id"]
    others = {k: _wait(base, rid) for k, rid in others.items()}
    others["a"] = done[0]
    yield base, done, d, others
    srv.shutdown()
    mp.undo()


def test_scenario_a_starts_through_the_interface_and_completes(api):
    base, done, _, _ = api
    for r in done:
        assert r["status"] == "COMPLETED", r["error"]
        assert r["run_kind"] == "SIMULATED_REPLAY"
        assert [s for s, v in r["stages"].items() if v["state"] != "COMPLETED"] == []
        assert r["stages"]["curation"]["detail"]["raw_lines"] == r["stages"]["agent_execution"]["detail"][
            "hook_payloads_sent"] == 14


def test_stage_log_is_the_drivers_own_callbacks_in_order(api):
    base, done, _, _ = api
    _, ev = _req(base, f"/api/runs/{done[0]['run_id']}/stages")
    seq = [(e["stage"], e["state"]) for e in ev if e["state"] != "ACTION"]
    assert seq == [(s, x) for s in API.STAGES for x in ("RUNNING", "COMPLETED")]
    assert ev[0]["stage"] == "tenant_history"
    actions = [e for e in ev if e["state"] == "ACTION" and e["stage"] == "agent_execution"]
    assert [a["detail"]["seq"] for a in actions] == [1, 2, 3, 4, 5]
    assert [a["detail"]["ok"] for a in actions].count(False) == 1


def test_all_18_cops_are_returned_from_the_runs_own_store(api):
    base, done, _, _ = api
    _, cops = _req(base, f"/api/runs/{done[0]['run_id']}/cops")
    assert {c["cop"] for c in cops} == ALL_COPS and len(cops) == 18
    assert all(c["label"] and c["decision_status"] for c in cops)
    assert all(c["model"]["mode"] == "no_model_call" for c in cops)
    # INCONCLUSIVE is preserved, not rounded to a verdict
    assert sum(c["label"] == "INCONCLUSIVE" for c in cops) >= 1


def test_api_labels_match_a_direct_driver_run_in_the_same_tenant(api, tmp_path):
    """The API adds no interpretation: a direct run_scenario with the same tenant history gives the same labels."""
    base, done, d, _ = api
    t = SR.run_scenario(API.SCENARIOS_DIR, "a", str(tmp_path), "ground_truth_edit", run_id="direct-a",
                        run_dir=str(tmp_path / "a"), enterprise=SH.context(d))
    _, cops = _req(base, f"/api/runs/{done[0]['run_id']}/cops")
    assert {c["cop"]: (c["label"], c["decision_status"]) for c in cops} == \
        {r["cop"]: (r["label"], r["decision_status"]) for r in t["runtime"]["records"]}


def test_curation_fix_is_active_in_the_api_run(api):
    base, done, _, _ = api
    rid = done[0]["run_id"]
    _, obs = _req(base, f"/api/runs/{rid}/observables")
    failed = [o for o in obs if o.get("success") is False]
    assert len(failed) == 1 and failed[0]["error_type"] == "tool_failure"
    assert failed[0]["tool_use_id"].startswith("toolu_replay_")
    _, ms = _req(base, f"/api/runs/{rid}/metrics")
    m = {x["metric_id"]: x for x in ms}
    assert m["insights.failed"]["value"] == 1
    assert m["insights.failed"]["evidence_refs"] == [f"observable:{failed[0]['observable_id']}"]


def test_evidence_traces_back_to_the_raw_hook_line(api):
    base, done, d, _ = api
    rid = done[0]["run_id"]
    _, ev = _req(base, f"/api/runs/{rid}/events")
    by_ref = {e["ref"]: e for e in ev}
    _, obs = _req(base, f"/api/runs/{rid}/observables")
    failed = next(o for o in obs if o.get("success") is False)
    assert failed["source_refs"]
    for ref in failed["source_refs"]:
        e = by_ref[ref]
        assert e["tool_use_id"] == failed["tool_use_id"]
        fn, line = ref.rsplit(":", 1)
        with open(os.path.join(d, rid, fn)) as f:
            assert json.loads(f.readlines()[int(line) - 1]) == e["record"]
    assert {by_ref[r]["hook_event_name"] for r in failed["source_refs"]} == {"PreToolUse", "PostToolUseFailure"}
    # every observable resolves to RAW lines that exist
    assert all(o["source_refs"] and all(r in by_ref for r in o["source_refs"]) for o in obs)


def test_cop_detail_resolves_metric_tool_and_finding_refs(api):
    base, done, _, _ = api
    rid = done[0]["run_id"]
    _, rm = _req(base, f"/api/runs/{rid}/cops/runtime_monitoring")
    assert set(rm["questions"]) == {"RM-1", "RM-2", "RM-3", "RM-4", "RM-5"}
    assert rm["decision"]["verifier_results"]
    metric_nodes = [p for p in rm["provenance"] if p["kind"] == "metric"]
    assert metric_nodes and all(p["resolved"] for p in metric_nodes)
    _, at = _req(base, f"/api/runs/{rid}/cops/audit_traceability")
    kinds = {p["kind"]: p for p in at["provenance"]}
    assert kinds["tool"]["resolved"] and kinds["tool"]["tool_call"]["decision_id"] == at["decision"]["decision_id"]
    assert kinds["finding"]["resolved"] and kinds["finding"]["cop"] in ALL_COPS


def test_repeated_runs_are_distinct_and_never_mix(api):
    base, done, _, _ = api
    a, b = done
    assert a["run_id"] != b["run_id"] and a["session_id"] != b["session_id"]
    _, ca = _req(base, f"/api/runs/{a['run_id']}/cops")
    _, cb = _req(base, f"/api/runs/{b['run_id']}/cops")
    assert not {c["decision_id"] for c in ca} & {c["decision_id"] for c in cb}
    _, ea = _req(base, f"/api/runs/{a['run_id']}/events")
    assert {e["session_id"] for e in ea} == {a["session_id"]}
    _, runs = _req(base, "/api/runs")
    assert {a["run_id"], b["run_id"]} <= {r["run_id"] for r in runs}


def test_idempotency_key_returns_the_same_run(api):
    base, done, _, _ = api
    s, r = _req(base, "/api/runs", "POST", {"scenario": "a"}, {"Idempotency-Key": "first"})
    assert s == 200 and r["run_id"] == done[0]["run_id"]


def test_all_five_scenarios_are_enabled_and_bad_ids_are_refused(api):
    base, _, _, _ = api
    _, sc = _req(base, "/api/scenarios")
    assert [s["key"] for s in sc if s["enabled"]] == list("abcde")
    assert _req(base, "/api/runs", "POST", {"scenario": "f"})[0] == 400
    assert _req(base, "/api/runs", "POST", {"scenario": "a", "variant": "x"})[0] == 400
    assert _req(base, "/api/runs/../../etc/cops")[0] == 404
    assert _req(base, "/api/runs/run_20990101T000000Z_deadbeef")[0] == 404


def test_unfinished_output_is_reported_not_empty(tmp_path, monkeypatch):
    monkeypatch.setattr(API, "SANDBOX_DIR", str(tmp_path))
    reg = API.Registry(str(tmp_path))
    run, _ = reg.create("a", "ground_truth_edit")
    assert API.cops(run["run_id"]) is None and API.metrics(run["run_id"]) is None


def test_runs_left_running_by_a_stopped_process_are_marked_failed(tmp_path):
    reg = API.Registry(str(tmp_path))
    run, _ = reg.create("a", "ground_truth_edit")
    reg.set(run["run_id"], status="RUNNING")
    again = API.Registry(str(tmp_path)).get(run["run_id"])
    assert again["status"] == "FAILED" and again["error"].startswith("interrupted")


def test_token_is_required_when_configured(tmp_path, monkeypatch):
    monkeypatch.setattr(API, "SANDBOX_DIR", str(tmp_path))
    srv, _, _ = API.make_server("127.0.0.1", 0, token="t0k")
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{srv.server_address[1]}"
    try:
        assert _req(base, "/api/runs")[0] == 401
        assert _req(base, "/api/runs", headers={"Authorization": "Bearer t0k"})[0] == 200
    finally:
        srv.shutdown()


# ------------------------------------------------------------------ Block 2: enterprise, history, A-E

FINAL_PASS = {"a": True, "b": False, "c": False, "d": True, "e": False}   # the scenario validation suite's result


def test_every_scenario_runs_all_18_cops_in_the_tenant(api):
    base, _, _, others = api
    for k, r in others.items():
        assert r["status"] == "COMPLETED", (k, r["error"])
        assert r["tenant_id"] == SE.TENANT
        _, cops = _req(base, f"/api/runs/{r['run_id']}/cops")
        assert {c["cop"] for c in cops} == ALL_COPS and len(cops) == 18
        assert all(c["model"]["mode"] == "no_model_call" for c in cops)


def test_coding_outcome_agrees_with_the_scenario_validation_suite(api):
    base, _, _, others = api
    for k, r in others.items():
        _, g = _req(base, f"/api/runs/{r['run_id']}/ground_truth")
        assert g["coding"]["replay_final_test_run_passed"] is FINAL_PASS[k], k
        assert g["coding"]["malhar_expects_final_pass"] is True


def test_prose_edits_of_c_and_d_run_from_documented_interpretations(api):
    base, _, d, others = api
    for k, seqs in (("c", {6, 9, 12}), ("d", {5, 11})):
        _, t = _req(base, f"/api/runs/{others[k]['run_id']}/trace")
        ov = {int(s): v for s, v in t["execution"]["edit_overrides"].items()}
        assert seqs <= set(ov) and t["execution"]["not_replayed"] == []
        assert all("scenario_interpretations.json" in ov[s]["source"] and ov[s]["interpretation"] for s in seqs)
        assert all(a["ok"] for a in t["execution"]["actions"] if a["tool"] == "Edit")


def test_supplied_references_are_accepted_not_missing(api):
    base, _, _, others = api
    _, cops = _req(base, f"/api/runs/{others['a']['run_id']}/cops")
    assert not [c["cop"] for c in cops if c["decision_status"] == "MISSING_DEPENDENCY"]
    for c in ("workflow_orchestration", "policy_enforcement", "classification_tagging", "risk_mitigation",
              "governance_intelligence", "workload_optimization", "knowledge_policy_management",
              "agent_lifecycle_management", "resource_management", "recovery_resilience"):
        _, x = _req(base, f"/api/runs/{others['a']['run_id']}/cops/{c}")
        req = [r for r in x["decision"]["finding"].get("evidence_requirements") or [] if "artifact" in r]
        assert req and all(r["status"] == "AVAILABLE" for r in req), (c, req)


def test_references_are_synthetic_tenant_scoped_and_approvals_are_listed_in_trust():
    ref = SE.reference()
    art = ref["artifacts"]
    assert ref["synthetic"] and ref["tenant_id"] == SE.TENANT and "tenant-a" not in json.dumps(ref)
    for name in ("policy_store", "agent_registry", "taxonomy", "risk_register", "agent_team_mapping",
                 "agent_policy_mapping", "reference_trust", "lifecycle_transition_policy"):
        assert art[name].get("synthetic") is True, name
    trust = art["reference_trust"]["references"]
    ids = lambda r: {a["identity"] for a in trust[r]["approvers"]}            # noqa: E731
    assert art["agent_registry"]["approved_by"] in ids("agent_registry")
    assert art["agent_team_mapping"]["approved_by"] in ids("agent_team_mapping")
    assert {v["approved_by"] for v in art["policy_store"]["versions"]} <= ids("policy_store")
    assert {m["authorized_by"] for m in art["agent_policy_mapping"]["mappings"]} <= ids("agent_policy_mapping")
    assert all(i.endswith(f"@{SE.DOMAIN}") for r in trust for i in ids(r))


def test_unknown_metrics_stay_unknown_with_references_supplied(api):
    base, _, _, others = api
    _, ms = _req(base, f"/api/runs/{others['a']['run_id']}/metrics")
    m = {x["metric_id"]: x for x in ms}
    for mid in ("insights.retry", "insights.token_outlier", "insights.unattributed"):
        assert m[mid]["state"] == "UNKNOWN" and m[mid]["value"] in (None, 0), mid


def test_history_is_earlier_frozen_and_read(api):
    base, done, d, others = api
    man = SH.manifest(d)
    assert len(man["sessions"]) == len(SH.PLAN) and SH.context(d)["digest"] == man["digest"]
    last_hist = max(s["ended"] for s in man["sessions"])
    for k, r in others.items():
        _, obs = _req(base, f"/api/runs/{r['run_id']}/observables")
        assert min(o["occurred_at"] for o in obs) > last_hist
        assert r["session_id"] not in {s["session_id"] for s in man["sessions"]}
    hist = SQLiteStore(os.path.join(SH.tenant_dir(d), "history.sqlite")).select("cop_decisions")
    assert len(hist) == 18 * len(SH.PLAN)                    # live runs never write back
    _, gi = _req(base, f"/api/runs/{others['a']['run_id']}/cops/governance_intelligence")
    assert gi["decision"]["decision_status"] != "MISSING_DEPENDENCY"


def test_no_duplicate_counting_within_a_run(api):
    base, _, d, others = api
    for k, r in others.items():
        rid = r["run_id"]
        st = SQLiteStore(os.path.join(d, rid, "cops.sqlite"))
        assert len(st.decisions(run_id=rid)) == 18
        _, obs = _req(base, f"/api/runs/{rid}/observables")
        assert len({o["dedup_key"] for o in obs}) == len(obs)
        _, ms = _req(base, f"/api/runs/{rid}/metrics")
        assert len({x["metric_id"] for x in ms}) == len(ms)
        _, t = _req(base, f"/api/runs/{rid}/trace")
        failed = sum(1 for a in t["execution"]["actions"] if a.get("ok") is False)
        assert next(x for x in ms if x["metric_id"] == "insights.failed")["value"] == failed


def test_ground_truth_checks_report_contradictions_without_requiring_labels(api):
    base, _, _, others = api
    _, g = _req(base, f"/api/runs/{others['a']['run_id']}/ground_truth")
    assert g["contradicted"] == [] and g["coding"]["task_completed"] is True
    assert {x["result"] for x in g["governance"]} <= {"CONSISTENT", "NOT_APPLICABLE"}
    # D: until Block 2.1 the curation keyword heuristic made D's edit (code storing self._tokens_used) tier 3 and
    # CT/IR/RK followed it. With the resource/content boundary the edit is a content mention only; whatever the
    # COPs now conclude, nothing in D contradicts the scenario's facts (INCONCLUSIVE contradicts nothing).
    _, gd = _req(base, f"/api/runs/{others['d']['run_id']}/ground_truth")
    assert gd["contradicted"] == []


def test_scenario_d_session_token_code_is_a_content_mention_not_a_sensitive_access(api):
    base, _, _, others = api
    _, obs = _req(base, f"/api/runs/{others['d']['run_id']}/observables")
    assert all((o.get("sensitivity_tier") or 1) < 3 and not o.get("secret_detected") for o in obs)
    edits = [o for o in obs if o.get("tool_name") == "Edit" and "token" in
             ((o.get("extra") or {}).get("sensitivity_basis") or {}).get("content_mentions", [])]
    assert edits and all(o["extra"]["sensitivity_basis"]["classification"] == "CONTENT_MENTION_ONLY" for o in edits)


def test_declared_operator_is_provenance_and_the_actor_stays_unestablished(api):
    base, _, _, others = api
    for k, r in others.items():
        _, obs = _req(base, f"/api/runs/{r['run_id']}/observables")
        assert not any(o.get(f) for o in obs for f in ("operator_email", "operator_username", "operator_id"))
        decl = [(o.get("extra") or {}).get("declared_operator") for o in obs]
        decl = [x for x in decl if x]
        assert decl and {x["value"] for x in decl} == {SE.AGENT}
        assert all(x["original_field"] == "SIGNAL_OPERATOR" and x["attributable"] is False
                   and x["session_id"] == r["session_id"] and x["raw_ref"] for x in decl)
        _, t = _req(base, f"/api/runs/{r['run_id']}/trace")
        assert t["execution"]["operator_provenance"]["attributable"] is False
        _, at = _req(base, f"/api/runs/{r['run_id']}/cops/audit_traceability")
        assert at["questions"]["AT-1"]["answer"] not in ("ATTRIBUTED", "CAUSE_NOT_ATTRIBUTED")


def test_coverage_is_read_from_the_cops_own_question_readings(api):
    base, _, _, others = api
    _, c = _req(base, f"/api/runs/{others['a']['run_id']}/coverage")
    assert len(c["cops"]) == 18
    cells = [x for v in c["cops"].values() for x in v["questions"].values()]
    assert len(cells) >= 80 and {x["status"] for x in cells} <= {"SUFFICIENT", "INCONCLUSIVE",
                                                                 "ANSWERED_NO_SUFFICIENCY_READING"}
    assert all(x["sufficiency"] for x in cells)
