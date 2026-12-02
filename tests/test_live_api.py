"""Live sandbox API (collector/cops/live_api.py) over real HTTP.

Scenario A is started through POST /api/runs and executed by the existing driver: hook payloads into
the unchanged signal_claude_hooks.py, signal_curate (with the PostToolUseFailure fix), signal_metrics,
the 18 COPs via graph.run_case and the run's own SQLiteStore. No model is called."""
import json, os, sys, threading, time, urllib.request, urllib.error
import pytest
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "collector"))

from cops import live_api as API
from cops.specs import SPECS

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
    yield base, done, d
    srv.shutdown()
    mp.undo()


def test_scenario_a_starts_through_the_interface_and_completes(api):
    base, done, _ = api
    for r in done:
        assert r["status"] == "COMPLETED", r["error"]
        assert r["run_kind"] == "SIMULATED_REPLAY"
        assert [s for s, v in r["stages"].items() if v["state"] != "COMPLETED"] == []
        assert r["stages"]["curation"]["detail"]["raw_lines"] == r["stages"]["agent_execution"]["detail"][
            "hook_payloads_sent"] == 14


def test_stage_log_is_the_drivers_own_callbacks_in_order(api):
    base, done, _ = api
    _, ev = _req(base, f"/api/runs/{done[0]['run_id']}/stages")
    seq = [(e["stage"], e["state"]) for e in ev if e["state"] != "ACTION"]
    assert seq == [(s, x) for s in API.STAGES for x in ("RUNNING", "COMPLETED")]
    actions = [e for e in ev if e["state"] == "ACTION"]
    assert [a["detail"]["seq"] for a in actions] == [1, 2, 3, 4, 5]
    assert [a["detail"]["ok"] for a in actions].count(False) == 1


def test_all_18_cops_are_returned_from_the_runs_own_store(api):
    base, done, _ = api
    _, cops = _req(base, f"/api/runs/{done[0]['run_id']}/cops")
    assert {c["cop"] for c in cops} == ALL_COPS and len(cops) == 18
    assert all(c["label"] and c["decision_status"] for c in cops)
    assert all(c["model"]["mode"] == "no_model_call" for c in cops)
    # INCONCLUSIVE is preserved, not rounded to a verdict
    assert sum(c["label"] == "INCONCLUSIVE" for c in cops) >= 1


def test_api_labels_match_committed_cli_run(api):
    base, done, _ = api
    with open(COMMITTED_A) as f:
        committed = {r["cop"]: (r["label"], r["decision_status"]) for r in json.load(f)["runtime"]["records"]}
    _, cops = _req(base, f"/api/runs/{done[0]['run_id']}/cops")
    assert {c["cop"]: (c["label"], c["decision_status"]) for c in cops} == committed


def test_curation_fix_is_active_in_the_api_run(api):
    base, done, _ = api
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
    base, done, d = api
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
    base, done, _ = api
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
    base, done, _ = api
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
    base, done, _ = api
    s, r = _req(base, "/api/runs", "POST", {"scenario": "a"}, {"Idempotency-Key": "first"})
    assert s == 200 and r["run_id"] == done[0]["run_id"]


def test_only_scenario_a_is_enabled_and_bad_ids_are_refused(api):
    base, _, _ = api
    _, sc = _req(base, "/api/scenarios")
    assert [s["key"] for s in sc if s["enabled"]] == ["a"] and len(sc) == 5
    assert _req(base, "/api/runs", "POST", {"scenario": "b"})[0] == 400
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
