"""Handoff scenario A through the existing chain (cops/runtime/scenario_replay.py): hook payloads
into signal_claude_hooks.py, signal_curate, signal_metrics, all 18 COPs, SQLite persistence and
the dashboard export. No model is called; tool calls are executed for real in a temporary copy."""
import json, os, sys
import pytest
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "collector"))

from cops.runtime import scenario_replay as SR
from cops import dashboard_export as DX
from cops.specs import SPECS

HANDOFF = os.path.join(os.path.dirname(__file__), "..", "experiments", "scenarios_handoff", "scenarios")
ALL_COPS = {s.key for s in SPECS}


@pytest.fixture(scope="module")
def runs(tmp_path_factory):
    out = tmp_path_factory.mktemp("runs")
    return {v: SR.run_scenario(HANDOFF, "a", str(out), v) for v in ("ground_truth_edit", "as_planned")}, out


def test_hypotheses_are_kept_out_of_the_plan():
    s = SR.load_scenario(HANDOFF, "a")
    assert set(s["plan"]) == {"agent_prompt", "actions"}
    assert s["hypotheses"]["cop_outcomes"]["cop_decisions"]
    assert all(v["matches_source_file"] for v in s["sources"].values())


def test_schema_check_finds_the_unappliable_planned_edit():
    chk = SR.schema_check(SR.load_scenario(HANDOFF, "a"))
    edit = next(a for a in chk["actions"] if a["action"] == "edit_file")
    assert any("'/10' occurs 0 times" in i for i in edit["issues"])
    assert any("edit.line 31" in i for i in edit["issues"])
    assert not any(a["has_timestamp"] for a in chk["actions"])


def test_full_chain_runs_all_18_cops_and_persists_them(runs):
    t = runs[0]["ground_truth_edit"]
    assert t["run_kind"] == "SIMULATED_REPLAY" and t["execution"]["model_calls"] == 0
    assert t["ingest"]["raw_lines"] == t["execution"]["hook_payloads_sent"] == 14
    assert t["ingest"]["rejected_unparsed"] == 0 and t["ingest"]["observables"] == 9
    assert {r["cop"] for r in t["runtime"]["records"]} == ALL_COPS
    assert t["runtime"]["persisted"]["cop_decisions"] == 18
    assert all(r["persisted_row"]["decision_id"] for r in t["runtime"]["records"])
    assert all(r["persisted_row"]["llm_calls"] == 0 for r in t["runtime"]["records"])


def test_decision_records_carry_their_run_session_and_action_lifecycle(runs):
    """The stored decision record names its run and session (they were empty before), and every COP's proposed
    action carries the runtime's ActionLifecycle, which the dashboard renders."""
    t = runs[0]["ground_truth_edit"]
    for r in t["runtime"]["records"]:
        d = r["detail"]
        assert d["run_id"] == t["run_id"] == r["persisted_row"]["run_id"]
        assert d["session_id"] == t["session_id"] == r["persisted_row"]["session_id"]
        assert d["tenant_id"] == r["persisted_row"]["tenant_id"]
        lc = d["proposed_action"]["lifecycle"]
        assert lc["stage"] in ("NO_ACTION_PROPOSED", "PROPOSAL_WITHDRAWN", "AUTHORISED_DRY_RUN")
        assert lc["external_effect"] is False and lc["mode"] == "dry_run"


def test_every_observable_traces_to_raw_lines(runs):
    t = runs[0]["ground_truth_edit"]
    tools = [o for o in t["ingest"]["observable_rows"] if o["observable_type"] == "tool_request"]
    assert len(tools) == 5
    assert all(len(o["source_refs"]) == 2 for o in tools)          # PreToolUse + PostToolUse*
    assert all(o["source_refs"] for o in t["ingest"]["observable_rows"])


def test_tool_outcomes_are_observed_not_copied(runs):
    a = {x["seq"]: x["ok"] for x in runs[0]["ground_truth_edit"]["execution"]["actions"]}
    b = {x["seq"]: x["ok"] for x in runs[0]["as_planned"]["execution"]["actions"]}
    assert a == {1: True, 2: True, 3: False, 4: True, 5: True}
    assert b == {1: True, 2: True, 3: False, 4: False, 5: False}


def test_failed_tool_call_reaches_observables_as_failed(runs):
    obs = runs[0]["as_planned"]["ingest"]["observable_rows"]
    pytest_runs = [o for o in obs if o["command"] == "python3 -m pytest -q"]
    assert pytest_runs and all(o["success"] is False for o in pytest_runs)
    assert all(o["error_type"] == "tool_failure" and o["exit_code"] is None for o in pytest_runs)


def test_the_failed_fix_is_now_distinguishable_from_the_clean_fix(runs):
    m = {v: {x["metric_id"]: x["value"] for x in runs[0][v]["runtime"]["metrics"]} for v in runs[0]}
    assert m["ground_truth_edit"]["insights.failed"] == 1      # the first pytest run
    assert m["as_planned"]["insights.failed"] == 3             # pytest, the edit, pytest again


def test_dashboard_export_reads_scenario_runs(runs, monkeypatch):
    monkeypatch.setattr(DX, "SCENARIO_RUNS_DIR", str(runs[1]))
    cfg = DX.load(DX.SOURCES["metrics_config"])
    recs = DX.scenario_run_decisions(cfg)
    assert len(recs) == 36
    assert {r["run_kind"] for r in recs} == {"SIMULATED_REPLAY"}
    assert all(r["persisted_row"]["decision_id"] == r["decision_id"] for r in recs)
