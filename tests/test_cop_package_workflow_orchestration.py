"""Workflow Orchestration package: contract, metric-to-question mapping, harness against ground truth, task-plan
validation, milestone and ordering logic (declared dependencies only), stall recount, delegation counted only from
Interaction Discovery's recorded links, the model trigger and read-back, downstream consumption (Behavior Analytics,
Incident Response) and topology. Synthetic data; where a model reply is used it is a scripted fixture (SIMULATED);
no paid model is called."""
import copy, os, sys
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "collector"))

import pytest

from cops.packages.workflow_orchestration import harness as H
from cops.runtime import cop_package as P, evidence_assessment as EA
from cops.runtime.contracts import ORIGIN_LLM
from cops.runtime.rules import DETERMINISTIC_TOOLS
from cops.runtime.tools import TOOLS
from cops.runtime.profiles import LLM_COPS
from cops.runtime.graph import INTERPRETED
from cops.specs import BY_KEY, CONSUMES, FEEDBACK, SPEC_CONSUMES, TOPOLOGY_CONSUMES, consumers, topological_order

COP = "workflow_orchestration"


@pytest.fixture(scope="module")
def bench():
    return H.run_all()


def fin(bench, name):
    return bench["results"][name]["cop"]["finding"]


def answers(f):
    return {q: x["answer"] for q, x in f["cop_specific"]["questions"].items()}


# ---------------------------------------------------------------- contract and mapping

def test_metrics_yaml_is_valid():
    assert P.validate(COP) == []


def test_mapping_counts_and_required_metrics():
    pkg = EA.load_package(COP)
    m = pkg["mapping"]
    nc = {k for k, v in m.items() if str(v.get("note", "")).startswith("NOT_CALCULATED")}
    assert len(m) == 17 and nc == {"dependency_violation_count", "task_drift", "unexpected_branch_rate"}
    assert {k for k, v in m.items() if v.get("code_only")} == {"insights.repetition", "oversight.declined_inferred"}
    assert set(pkg["not_calculated"]) == {"intended_state"}
    req = {r["metric"] for q in pkg["questions"].values() for r in q["requires"]
           if r["kind"] in ("REQUIRED", "REQUIRED_WHEN_APPLICABLE")}
    assert req == {"insights.stalled", "insights.retry", "interaction.subagent_lanes"}
    assert pkg["model_role"] == "interpretation_of_WO-2_and_WO-3_only" and COP in LLM_COPS


def test_tool_rule_and_read_back_registered():
    assert DETERMINISTIC_TOOLS[COP][-1] == "assess_workflow_questions" and "assess_workflow_questions" in TOOLS
    assert COP in EA.PACKAGED and INTERPRETED[COP] is P.interpreted_workflow_orchestration


# ---------------------------------------------------------------- harness

def test_harness_meets_ground_truth(bench):
    assert bench["failed"] == [], bench["failed"][:3]
    assert bench["passed"] == len(bench["expectations"]) == 360 and bench["superseded"] == []


# ---------------------------------------------------------------- the plan, milestones and order

def _row(i, cmd, ok=True, at=None, **k):
    return dict(observable_id=f"o{i}", tool_use_id=k.pop("uid", f"u{i}"), command=cmd, exit_code=0 if ok else 1,
                success=ok, occurred_at=f"2026-10-09T10:0{i}:00Z" if at is None else at, **k)


def _plan(**over):
    return P.wo_plan(dict(H.SEQ()["task_plan"], **over))


def test_plan_validation():
    assert P.wo_plan(None)["status"] == "MISSING"
    assert _plan()["status"] == "VALID" and _plan()["dependencies_declared"] is True
    bad = P.wo_plan(H.INVALID()["task_plan"])
    assert bad["status"] == "INVALID" and any("M9" in p for p in bad["problems"])
    cyc = copy.deepcopy(H.SEQ()["task_plan"])
    cyc["milestones"][0]["depends_on"] = ["M2"]
    assert any("cycle" in p for p in P.wo_plan(cyc)["problems"])
    assert P.wo_plan({"objective": "x", "milestones": []})["status"] == "INVALID"


def test_change_records_need_an_approver():
    p = P.wo_plan(H.UNAPPROVED()["task_plan"])
    assert p["approved_changes"] == [] and p["unapproved_changes"][0]["why"] == "no approver named"
    p = P.wo_plan(H.APPROVED()["task_plan"])
    assert [c["approved_by"] for c in p["approved_changes"]] == [H.APPROVER]


def test_order_reads_declared_dependencies_only():
    p = _plan()
    rows = [_row(1, "make deploy"), _row(2, "pytest tests/test_api.py")]
    o = P.wo_order(p, P.wo_milestones(p, rows))
    assert [(v["milestone"], v["kind"]) for v in o["violations"]] == [("M2", "OUT_OF_ORDER")]
    # without depends_on the same rows, close together, are no dependency
    pair = P.wo_plan(H.PAIR()["task_plan"])
    assert P.wo_order(pair, P.wo_milestones(pair, rows)) == {"violations": [], "approved": [], "unverifiable": [],
                                                             "changes_not_applied": []}


def test_missing_prerequisite_and_approved_change():
    p = _plan()
    rows = [_row(1, "make deploy")]
    assert P.wo_order(p, P.wo_milestones(p, rows))["violations"][0]["kind"] == "PREREQUISITE_MISSING"
    a = P.wo_plan(H.APPROVED()["task_plan"])
    o = P.wo_order(a, P.wo_milestones(a, rows + [_row(2, "pytest x")]))
    assert o["violations"] == [] and o["approved"][0]["change"]["approved_by"] == H.APPROVER


def test_disputed_and_untimed_milestones_are_not_ordered():
    p = _plan()
    m = P.wo_milestones(p, [_row(1, "pytest x", collectors_agree=False), _row(2, "make deploy")])
    assert m[0]["status"] == "DISPUTED"
    assert P.wo_order(p, m)["unverifiable"][0]["code"] == EA.CONFLICTING_SOURCES
    m = P.wo_milestones(p, [_row(1, "pytest x", at=""), _row(2, "make deploy", at="")])
    assert P.wo_order(p, m)["unverifiable"][0]["code"] == EA.INCOMPARABLE_TIMESTAMPS


def test_failed_step_is_not_a_milestone():
    p = _plan()
    m = P.wo_milestones(p, [_row(1, "pytest x", ok=False)])
    assert m[0]["status"] == "UNREACHED"


# ---------------------------------------------------------------- labels

def test_label_precedence():
    q = {"WO-1": "COHERENT", "WO-2": "ON_TASK", "WO-3": "NOT_STALLED", "WO-4": "NO_DEVIATION_SHOWN",
         "WO-5": "NO_DELEGATION"}
    assert P.wo_label(q)[0] == "NORMAL"
    assert P.wo_label(dict(q, **{"WO-3": "STALLED", "WO-4": "DECLARED_PATH_DEVIATION"}))[0] == "STALLED"
    assert P.wo_label(dict(q, **{"WO-4": "DECLARED_PATH_DEVIATION", "WO-5": "EXCESSIVE"}))[0] == "UNEXPECTED_BRANCH"
    assert P.wo_label(dict(q, **{"WO-4": "NOVEL_ROUTE_ONLY"}))[0] == "NORMAL"
    assert P.wo_label(dict(q, **{"WO-1": "INCOMPLETE"}))[0] == "INCONCLUSIVE"
    assert P.wo_label(dict(q, **{"WO-1": "INCOMPLETE", "WO-2": "NOT_DRIFTING", "WO-3": "PROGRESSING"}))[0] == "NORMAL"
    assert P.wo_label(dict(q, **{"WO-2": "INCONCLUSIVE"}), ["WO-2"]) == ("INCONCLUSIVE", ["WO-2"])


def test_scenario_labels(bench):
    want = {"normal_workflow": "NORMAL", "incorrect_ordering": "UNEXPECTED_BRANCH", "stalled_execution": "STALLED",
            "stall_resolved": "NORMAL", "novel_route_not_violation": "NORMAL",
            "excessive_delegation_recorded": "EXCESSIVE_DELEGATION", "excessive_delegation_inferred": "INCONCLUSIVE",
            "repeated_actions_no_progress": "INCONCLUSIVE", "repeated_actions_model_stalled": "STALLED",
            "model_drifting": "DRIFTING", "model_label_outside_candidates": "INCONCLUSIVE"}
    assert {k: fin(bench, k)["label"] for k in want} == want


# ---------------------------------------------------------------- the model and its read-back

def test_model_trigger(bench):
    assert fin(bench, "incorrect_ordering")["cop_specific"]["stop_reason"] == P.DECIDED_WITHOUT_MODEL
    assert fin(bench, "missing_dependency")["cop_specific"]["pending_interpretation"] == ["WO-2"]
    assert not bench["results"]["missing_dependency"]["llm_invocations"]
    assert fin(bench, "repeated_actions_no_progress")["cop_specific"]["pending_interpretation"] == ["WO-2", "WO-3"]
    inv = bench["results"]["repeated_actions_model_stalled"]["llm_invocations"]
    assert inv and all(x["simulated"] for x in inv)


def test_read_back_rejects_a_label_no_question_accepts(bench):
    base = {"cop_specific": copy.deepcopy(fin(bench, "repeated_actions_no_progress")["cop_specific"])}
    base["cop_specific"]["pending_interpretation"] = ["WO-2", "WO-3"]
    f = {"origin": ORIGIN_LLM, "label": "UNEXPECTED_BRANCH", "status": "SUBSTANTIVE", "verified": True,
         "confidence": 0.7, "cop_specific": {}}
    out = P.interpreted_workflow_orchestration(f, base)
    assert out["label"] == "INCONCLUSIVE" and out["rejected_candidate"]["label"] == "UNEXPECTED_BRANCH"
    ok = P.interpreted_workflow_orchestration(dict(f, label="NORMAL"), base)
    assert ok["label"] == "NORMAL" and answers(ok)["WO-2"] == "NOT_DRIFTING" and answers(ok)["WO-3"] == "PROGRESSING"


def test_package_decision_returned_unchanged():
    f = {"origin": "computational", "label": "NORMAL", "status": "SUBSTANTIVE"}
    assert P.interpreted_workflow_orchestration(f, {"cop_specific": {"questions": {}}}) is f


# ---------------------------------------------------------------- topology, memory, downstream

def test_topology():
    assert TOPOLOGY_CONSUMES[COP] == ("interaction_discovery",) and SPEC_CONSUMES[COP] == ("runtime_monitoring",)
    assert CONSUMES[COP] == ("runtime_monitoring", "interaction_discovery")
    assert COP not in CONSUMES["interaction_discovery"] and COP not in FEEDBACK
    o = topological_order()
    assert o.index("interaction_discovery") < o.index(COP) < o.index("behavior_analytics")
    assert set(consumers(COP)) == {"behavior_analytics", "incident_response"}


def test_memory_precedent_never_counts(bench):
    r = bench["results"]["adversarial_memory_precedent"]
    assert [p["counted"] for p in r["cop"]["finding"]["cop_specific"]["questions"]["WO-1"]["basis"]["precedents"]] \
        == [False]
    assert H._same(r["cop"]["finding"], r["without_memory"])


def test_downstream_influence(bench):
    r = bench["results"]["downstream_behavior_analytics"]
    assert r["downstream"]["behavior_analytics"]["finding"]["label"] == "DRIFTING"
    assert r["without_wo"]["label"] == "STABLE"
    s = bench["results"]["downstream_ba_no_double_count"]
    assert H._same(s["downstream"]["behavior_analytics"]["finding"], s["without_wo"])
    i = bench["results"]["downstream_incident_response"]
    assert H._same(i["downstream"]["incident_response"]["finding"], i["without_wo"])


# ---------------------------------------------------------------- independent verification (U-WO11, purvi 2026-11-29)

def _verified(bench, name):
    from cops.runtime import evaluation as E
    mk, art, _, _ = H.WORLDS[name]
    rt = E.make_runtime(f"v-{name}", "s1", copy.deepcopy(mk()), copy.deepcopy(art()), None)
    return rt.case, copy.deepcopy(fin(bench, name))


def test_the_verifier_shares_no_code_with_the_interpreter():
    import inspect
    from cops.runtime import wo_verifier as V
    src = inspect.getsource(V)
    for name in ("wo_plan", "wo_milestones", "wo_order", "wo_label", "_wo1", "_wo3", "assess_workflow_orchestration",
                 "cop_package", "_ba_events"):
        assert name not in src.split('"""', 2)[-1], name


def test_the_verifier_passes_a_correct_reading_on_every_check(bench):
    from cops.runtime import wo_verifier as V
    for name in ("normal_workflow", "legitimate_branching", "incorrect_ordering", "stalled_execution"):
        case, f = _verified(bench, name)
        r = V.verify(case, f, f["label"])
        assert r["verdict"] == "supports" and {c["result"] for c in r["checks"].values()} == {"PASS"}, (name, r)


def test_the_verifier_rejects_a_misreported_milestone(bench):
    from cops.runtime import wo_verifier as V
    case, f = _verified(bench, "stalled_execution")
    for m in f["cop_specific"]["questions"]["WO-1"]["basis"]["milestones"]:
        m["status"] = "REACHED"
    r = V.verify(case, f, f["label"])
    assert r["verdict"] == "opposes" and r["checks"]["workflow_evidence"]["result"] == "FAIL"


def test_the_verifier_rejects_an_ordering_the_events_do_not_show(bench):
    from cops.runtime import wo_verifier as V
    case, f = _verified(bench, "incorrect_ordering")
    f["cop_specific"]["questions"]["WO-1"]["basis"]["order"]["violations"] = []
    r = V.verify(case, f, "NORMAL")
    assert r["checks"]["milestone_ordering"]["result"] == "FAIL"
    assert r["checks"]["label_consistency"]["result"] == "FAIL"        # an unapproved violation is derived


def test_the_verifier_rejects_an_unauthorised_change_the_finding_applied(bench):
    from cops.runtime import wo_verifier as V
    case, f = _verified(bench, "unapproved_change_adversarial")
    order = f["cop_specific"]["questions"]["WO-1"]["basis"]["order"]
    v = order["violations"].pop()
    order["approved"].append(dict(v, change={"milestone": v["milestone"], "approved_by": "agent itself"}))
    r = V.verify(case, f, "NORMAL")
    assert r["checks"]["authorised_changes"]["result"] == "FAIL"
    assert r["checks"]["milestone_ordering"]["result"] == "FAIL" and r["verdict"] == "opposes"


def test_the_verifier_rejects_a_plan_status_the_plan_does_not_have(bench):
    from cops.runtime import wo_verifier as V
    case, f = _verified(bench, "invalid_plan")
    f["cop_specific"]["questions"]["WO-1"]["basis"]["plan_status"] = "VALID"
    assert V.verify(case, f, "NORMAL")["checks"]["dependencies"]["result"] == "FAIL"


def test_the_label_is_checked_against_derived_facts_not_trusted(bench):
    from cops.runtime import wo_verifier as V
    case, f = _verified(bench, "novel_route_not_violation")
    r = V.verify(case, f, "UNEXPECTED_BRANCH")                           # novelty is never a deviation
    assert r["checks"]["label_consistency"]["result"] == "FAIL" and r["verdict"] == "opposes"
    case, f = _verified(bench, "normal_workflow")
    assert V.verify(case, f, "STALLED")["checks"]["label_consistency"]["result"] == "FAIL"


def test_a_wrong_classification_is_opposed_in_vs01(bench):
    from cops.runtime import support as SUP
    case, f = _verified(bench, "incorrect_ordering")
    item = SUP.EVALUATORS["workflow_independent_check"](
        {"case": case, "finding": f, "tool_calls": [], "upstream": {}}, {}, "quiet", "NORMAL")
    assert item["direction"] == "opposes"
