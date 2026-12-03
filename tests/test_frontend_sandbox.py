"""Sandbox page (src/pages/Sandbox.jsx) against real runs of the cloud-mode run service.

Service A starts one real run through the page (Ordinary Bug Fix task, scripted replay, no model call) and also
holds two run records written the way cops.cloud.CloudRegistry writes them: a fresh QUEUED run with no job behind
it, and a stale run whose job stopped after the first stage (the registry reports it FAILED). Service B holds a
corrupt organisation-history archive, so a run started there fails for real at its first stage. Nothing about
COP logic, source events or expected findings is altered: assertions compare the page with the service's own
answers for the same run.

Needs node, the repo's node_modules and Playwright with its Chromium; skipped otherwise."""
import json, os, re, subprocess, sys, time
import pytest

sys.path.insert(0, os.path.dirname(__file__))
from test_cloud_mode import _start, _json  # noqa: E402
from test_frontend_live_sandbox import _have_tools, ROOT  # noqa: E402

HERE = os.path.join(os.path.dirname(__file__), "frontend")
SHOTS = os.environ.get("SANDBOX_SHOTS", "")
pytestmark = pytest.mark.skipif(not _have_tools(), reason="node, node_modules or playwright not available")


def _record(store, rid, created, scenario, variant, events=()):
    d = store / "runs" / rid
    (d / "stages").mkdir(parents=True)
    (d / "run.json").write_text(json.dumps({
        "run_id": rid, "scenario": scenario, "scenario_id": None, "variant": variant, "run_kind": "SIMULATED_REPLAY",
        "status": "QUEUED" if not events else "RUNNING", "created_at": created, "started_at": created if events else None,
        "finished_at": None, "error": None, "session_id": None, "tenant_id": None, "execution": None}))
    for i, (stage, state, detail) in enumerate(events, 1):
        (d / "stages" / f"{i:06d}.json").write_text(json.dumps(
            {"seq": i, "at": created, "stage": stage, "state": state, "detail": detail}))


@pytest.fixture(scope="module")
def seen(tmp_path_factory):
    root = tmp_path_factory.mktemp("sbx")
    env = {k: v for k, v in os.environ.items() if not k.startswith("VITE_")}
    subprocess.run(["npx", "vite", "build", "--outDir", str(root / "dist"), "--emptyOutDir"], cwd=ROOT, env=env,
                   check=True, capture_output=True, timeout=300)
    now = time.strftime("%Y%m%dT%H%M%SZ", time.gmtime())
    q, s = f"run_{now}_0000000a", "run_20260101T000000Z_0000000b"
    _record(root / "a", q, time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), "b", "as_planned")
    _record(root / "a", s, "2026-01-01T00:00:00Z", "c", "ground_truth_edit", [
        ("tenant_history", "RUNNING", {}),
        ("tenant_history", "COMPLETED", {"tenant_id": "synthetic-enterprise-01", "sessions": 6, "built_now": False}),
        ("load_scenario", "RUNNING", {})])
    pa, base_a = _start(root / "a", root / "cache_a", root / "dist")
    pb = None
    try:
        _, ent = _json(base_a, "/api/enterprise")
        hv = ent["history"]["history_version"]
        bad = root / "b" / "enterprise" / ent["tenant_id"] / f"{hv}.tar.gz"
        bad.parent.mkdir(parents=True)
        bad.write_bytes(b"not a gzip archive")
        pb, base_b = _start(root / "b", root / "cache_b", root / "dist")
        r = subprocess.run(["node", os.path.join(HERE, "sandbox_refinement.cjs"), base_a, base_b, q, s, SHOTS],
                           capture_output=True, text=True, timeout=1500)
        out = json.loads(r.stdout.strip().splitlines()[-1])
        out["_q"], out["_s"] = q, s
        if SHOTS:
            (open(os.path.join(SHOTS, "observed.json"), "w")).write(json.dumps(out, indent=1))
        # the model unit tests, with this run's stored trace as the real fixture
        trace = root / "a" / "runs" / out["started"]["rid"] / "out" / "trace.json"
        u = subprocess.run(["node", "--test", os.path.join(HERE, "sandbox_model.test.mjs")], capture_output=True,
                           text=True, env={**os.environ, "SANDBOX_TRACE": str(trace)}, timeout=120)
        out["_unit"] = {"code": u.returncode, "tail": u.stdout[-600:], "trace_exists": trace.exists()}
        yield out
    finally:
        for p in (pa, pb):
            if p:
                p.terminate()
                p.wait()


def _num(text, label):
    m = re.search(re.escape(label) + r" \| (\d+)", text)
    return int(m.group(1)) if m else None


def test_script_ran_without_page_errors(seen):
    assert "failed_script" not in seen, seen.get("failed_script")
    assert seen["page_errors"] == []
    assert seen["forbidden"] == []


def test_model_unit_tests_pass_on_the_real_trace(seen):
    assert seen["_unit"]["trace_exists"] and seen["_unit"]["code"] == 0, seen["_unit"]["tail"]


def test_task_cards_show_the_task_not_internal_names(seen):
    assert len(seen["cards"]) == 5
    for c in seen["cards"]:
        for f in ("Objective:", "Category", "Agent", "Execution", "Planned actions", "Validation"):
            assert f in c, (f, c)
        assert not re.search(r"scenario|\.json|fixture|handoff|ground.truth", c, re.I), c


def test_task_and_mode_selection_update_context_and_url(seen):
    assert "task=b" in seen["pick_b"]["hash"] and seen["pick_b"]["checked"] == "true"
    assert "CSV metrics parsing" in seen["pick_b"]["task"]
    assert "mode=as_planned" in seen["pick_mode"]["hash"] and "Planned actions only" in seen["pick_mode"]["task"]
    assert "CSV metrics parsing" in seen["after_reload"]["task"] and seen["after_reload"]["mode_checked"]


def test_context_before_any_run_labels_unknowns(seen):
    assert "Not assigned" in seen["idle"]["run_id"] and "Not available" in seen["idle"]["session"]
    assert set(seen["idle"]["groups"].values()) == {"waiting"}


def test_new_run_shows_its_id_agent_and_org_at_once(seen):
    st = seen["started"]
    assert st["new"] and st["rid"] in st["run_id_field"]
    assert "coding-agent-01@" in st["agent"] and "not verified" in st["agent"]
    assert "synthetic-enterprise-01" in st["tenant"] and "Fix invoice totals" in st["task"]


def test_polling_shows_states_in_order_and_no_counts_before_a_stage_reports(seen):
    rank = {"waiting": 0, "running": 1, "completed": 2}
    last = {}
    for smp in seen["samples"]:
        for g, s in smp["st"].items():
            assert s in rank, (g, s)
            assert rank[s] >= last.get(g, 0), ("went backwards", g, s)
            last[g] = rank[s]
        if smp["st"]["telemetry"] == "waiting":
            assert "events sent" not in smp["tele"]
    assert any("running" in smp["st"].values() for smp in seen["samples"])
    assert set(seen["samples"][-1]["st"].values()) == {"completed"}
    # session id appears while running, before the run record is completed
    assert any(re.search(r"[0-9a-f]{8}-", smp["session"]) for smp in seen["samples"][:-1])


def test_summary_numbers_are_this_runs_stored_values(seen):
    s, api = seen["summary"], seen["api"]
    assert _num(s, "Raw events") == api["events"]
    assert _num(s, "Observables") == api["observables"]
    assert _num(s, "Metrics") == api["metrics"]
    assert _num(s, "COPs evaluated") == len(api["records"]) == 18
    executed = sum(1 for r in api["records"] if r["exec"] and not r["exec"].startswith("NOT_EXECUTED"))
    assert f"{executed} executed" in s
    sup = sum(1 for r in api["records"] if r["support"] == "SUPPORTED")
    assert re.search(rf"Findings \| {sup} \| supported", s)
    assert ("Passed" if api["coding"]["final_test_run_passed"] else "Failed") in s
    assert "%" not in s


def test_missing_operator_attribution_is_not_filled_from_the_declared_agent(seen):
    c = seen["completed_context"]
    assert "Not established" in c["verified"] and "declared" in c["verified"]
    assert "coding-agent-01@" not in c["verified"]


def test_every_panel_opens_directly_beneath_its_stage_one_at_a_time(seen):
    for g, p in seen["panels"].items():
        assert p["beneath"] == 1 and p["open_count"] == 1, g
    t = seen["panels"]
    assert seen["started"]["rid"] in t["task"]["text"] and "Test validation" in t["task"]["text"]
    assert f"Raw events stored | {seen['api']['events']}" in t["telemetry"]["text"]
    assert "Provenance" in t["curation"]["text"] and "De-duplication" in t["curation"]["text"]
    assert "not proof" in t["reference"]["text"]
    assert "no separate signal objects" in t["metrics"]["text"]
    assert "A completed evaluation does not mean every COP had enough evidence" in t["cops"]["text"]


def test_verifier_support_triage_and_action_execution_are_kept_apart(seen):
    v = seen["panels"]["verify"]["text"]
    assert "A verifier pass does not mean an action was executed" in v
    assert "not a failed verification" in v
    recs = seen["api"]["records"]
    proposed = sum(1 for r in recs if r["action"] and r["action"] != "NONE")
    executed = sum(1 for r in recs if r["exec"] and not r["exec"].startswith("NOT_EXECUTED"))
    assert f"{proposed} action{'' if proposed == 1 else 's'} proposed, {executed} executed" in v
    if executed == 0:
        assert "Not executed (dry run)" in v and "this sandbox does not enforce" in v


def test_cop_rows_link_to_investigations_with_run_and_cop(seen):
    rid = seen["started"]["rid"]
    assert len(seen["cop_links"]) == 18 and all(f"run={rid}" in h and "cop=" in h for h in seen["cop_links"])
    c = seen["cop_click"]
    assert c["hash"].startswith("#/investigations?") and f"run={rid}" in c["hash"] and "cop=" in c["hash"]
    assert c["heading"] == "Investigations" and c["shows"]


def test_links_point_to_the_same_run(seen):
    rid = seen["started"]["rid"]
    assert len(seen["links"]) == 4 and all(f"run={rid}" in h for h in seen["links"])


def test_reference_and_technical_sections_are_collapsed_and_structured(seen):
    assert seen["collapsed"] == {"environment": False, "technical": 0}
    t = seen["technical"]
    assert t["stages"] == 8 and not t["json_like"]
    assert "disagrees" not in t["consistency"] and "agrees" in t["consistency"]
    assert "not proof of authorisation" in seen["environment"]


def test_historical_selection_restores_task_and_mode_and_never_mixes_runs(seen):
    q = seen["q"]
    assert f"run={seen['_q']}" in q["hash"] and seen["_q"] in q["run_id"]
    assert "CSV metrics parsing" in q["task"] and q["mode_checked"]
    assert q["summary"] == 0 and set(q["groups"].values()) == {"waiting"}
    assert "Not available yet" in q["session"]
    assert seen["started"]["rid"] in seen["back_to_a"]["run_id"] and "Fix invoice totals" in seen["back_to_a"]["task"]


def test_late_answers_for_a_previous_run_are_dropped(seen):
    o = seen["out_of_order"]
    assert seen["_q"] in o["final"]
    a = seen["started"]["rid"]
    assert all(a not in x["id"] and x["summary"] == 0 for x in o["seen"][3:]), o["seen"]


def test_temporary_outage_is_reported_and_recovers(seen):
    assert "temporarily unreachable" in seen["outage"]["state"] and seen["_q"] in seen["outage"]["run_id"]
    assert "temporarily unreachable" not in seen["recovered"]["state"]


def test_incomplete_historical_run_shows_what_ran_and_what_did_not(seen):
    s = seen["s"]
    assert "failed" in s["state"] and s["summary"] == 0
    assert s["groups"]["task"] == "interrupted" and s["groups"]["reference"] == "incomplete"
    assert all(s["groups"][g] == "not_reached" for g in ("curation", "metrics", "cops", "verify"))
    assert "still running when the run was marked failed" in s["task_panel"]
    assert "never ran" in s["reference_panel"]


def test_failed_run_names_the_failing_stage_and_hides_unreached_results(seen):
    f = seen["failed"]
    assert "failed" in f["state"] and f["summary"] == 0 and f["links"] == 0
    assert f["groups"]["reference"] == "failed"
    assert all(f["groups"][g] == "not_reached" for g in ("curation", "metrics", "cops", "verify"))
    assert any("failed during organisation history" in a for a in f["alert"])
    assert "Failed:" in f["panel"]
