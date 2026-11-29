"""Workload Optimization package: contract, metric-to-question mapping (39 registry metrics), harness against ground
truth, the like-for-like task-class comparison, the unchanged-repeat recount (events, disputes, retries, compaction,
lanes), the model trigger and read-back, the Resource Management boundary and advisory feedback, the independent
verifier and topology. Synthetic data; where a model reply is used it is a scripted fixture (SIMULATED); no paid model
is called."""
import copy, os, sys
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "collector"))

import pytest

from cops.packages.workload_optimization import harness as H
from cops.runtime import cop_package as P, evidence_assessment as EA
from cops.runtime.contracts import ORIGIN_LLM
from cops.runtime.rules import DETERMINISTIC_TOOLS, RULES
from cops.runtime.tools import TOOLS
from cops.runtime.profiles import LLM_COPS
from cops.runtime.graph import INTERPRETED
from cops.runtime import support as SUP
from cops.specs import BY_KEY, CONSUMES, FEEDBACK, SPEC_CONSUMES, consumers, topological_order

COP = "workload_optimization"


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


def test_mapping_counts_and_roles():
    pkg = EA.load_package(COP)
    m = pkg["mapping"]
    assert len(m) == 39
    nc = {k for k, v in m.items() if str(v.get("note", "")).startswith("NOT_CALCULATED")}
    rep = {k for k, v in m.items() if v.get("note_reported")}
    obs = {k for k, v in m.items() if v.get("note_observed")}
    used = set(m) - nc - rep - obs
    assert (len(nc), len(rep), len(obs)) == (16, 9, 10)
    assert used == {"interaction.subagent_lanes", "insights.token_outlier", "activity.action_rate_ratio",
                    "insights.repetition"}
    assert set(pkg["not_calculated"]) == {"cost_per_task", "cache_efficiency"}
    assert set(BY_KEY[COP].metric_keys) <= set(m)
    req = {r["metric"] for q in pkg["questions"].values() for r in q["requires"] if r["kind"] == "REQUIRED"}
    assert req == used
    assert pkg["model_role"] == "interpretation_of_WL-3_only" and COP in LLM_COPS
    assert set(pkg["unreachable"]) == {"BOTTLENECK", "OVERPROVISIONED", "UNDERPROVISIONED"}


def test_tool_rule_and_read_back_registered():
    assert DETERMINISTIC_TOOLS[COP] == ("calculate_usage_rates", "inspect_repeated_operations",
                                        "assess_workload_questions") and "assess_workload_questions" in TOOLS
    assert COP in EA.PACKAGED and INTERPRETED[COP] is P.interpreted_workload_optimization
    assert P.LEGITIMACY[COP] is P.wl_legitimacy
    assert [c["name"] for c in SUP.profile(COP)][:3] == ["workload_independent_check", "record:task_classes",
                                                         "usage_metrics"]


def test_rule_still_names_its_metric_inputs():
    from cops.runtime import activation
    for m in ("insights.duration_outlier", "insights.repetition"):
        assert activation._rule_reads(COP, m)


# ---------------------------------------------------------------- harness

def test_harness_meets_ground_truth(bench):
    assert bench["failed"] == [], bench["failed"][:3]
    # revision 2 (purvi, 2026-11-29): 14 scenarios added; complexity_explained_by_model superseded (U-WL3): its
    # seven expectations replaced, as GROUND_TRUTH.yaml superseded records
    assert bench["passed"] == len(bench["expectations"]) == 360 and len(bench["superseded"]) == 7
    assert {r["scenario"] for r in bench["superseded"]} == {"complexity_explained_by_model"}


# ---------------------------------------------------------------- the unchanged-repeat recount (D-WL6, D-WL19)

CFG = None


def _cfg():
    global CFG
    if CFG is None:
        CFG = EA.signal_metrics.load_config()
    return CFG


def _r(i, **k):
    base = dict(observable_id=f"o{i}", tool_use_id=k.pop("uid", f"u{i}"), observable_type="tool_request",
                occurred_at=f"2026-10-09T10:{i:02d}:00Z")
    return dict(base, **k)


def rd(i, path="/a.py", **k):
    return _r(i, tool_name="Read", file_path=path, **k)


def test_repeats_need_nothing_changed_in_between():
    rows = [rd(1), rd(2), rd(3), rd(4)]
    assert P.wl_repeats(rows, _cfg())["value"] == 3
    rows = [rd(1), _r(2, tool_name="Edit", file_path="/a.py"), rd(3)]
    x = P.wl_repeats(rows, _cfg())
    assert x["value"] == 0 and x["after_change"] == ["observable:o3"]
    rows = [rd(1), _r(2, observable_type="compaction", uid=None), rd(3)]
    x = P.wl_repeats(rows, _cfg())
    assert x["value"] == 0 and x["after_compaction"] == ["observable:o3"]


def test_retries_are_not_repeats():
    cmd = lambda i, ok: _r(i, tool_name="Bash", command="pytest", exit_code=0 if ok else 1, success=ok)  # noqa: E731
    x = P.wl_repeats([cmd(1, False), cmd(2, False), cmd(3, True), cmd(4, True)], _cfg())
    assert x["retries"] == ["observable:o2", "observable:o3"] and x["repeats"] == ["observable:o4"]


def test_one_event_per_tool_use_id_and_disputed_rows_out():
    rows = [rd(1, collector="a"), rd(1, collector="b", uid="u1"), rd(2), rd(3, collectors_agree=False)]
    rows[1]["observable_id"] = "o1b"
    x = P.wl_repeats(rows, _cfg())
    assert x["value"] == 1 and x["rows"] == 3 and x["events"] == 2
    assert P.wl_repeats(rows, _cfg(), keep_disputed=True)["value"] == 2


def test_other_lanes_are_listed_not_counted():
    rows = [rd(1), rd(2, agent_id="sub-0"), rd(3, agent_id="sub-1")]
    x = P.wl_repeats(rows, _cfg())
    assert x["value"] == 0 and [c["lane"] for c in x["cross_lane"]] == ["sub-0", "sub-1"]


def test_repeats_are_judged_on_the_approved_thresholds():
    th = _cfg()["thresholds"]["insights.repetition"]
    assert (th["warning"], th["exception"], th["critical"]) == (1, 3, 10)
    assert P.wl_repeats([rd(1), rd(2)], _cfg())["state"] == "WARNING"


# ---------------------------------------------------------------- the task-class comparison (D-WL5)

def test_class_comparison_uses_same_class_peers_only(bench):
    b = fin(bench, "legitimate_high_workload")["cop_specific"]["questions"]["WL-3"]["basis"]
    c = b["class_comparison"]
    assert c["task_class"] == "migration" and c["peers"] == 5 and all(s.startswith("big") for s in c["peer_sessions"])
    assert c["measures"]["insights.token_outlier"] == {"value": 1.11, "state": "NORMAL"}
    d = fin(bench, "differing_task_complexity")["cop_specific"]["questions"]["WL-3"]["basis"]["class_comparison"]
    assert d["task_class"] == "feature" and d["measures"]["insights.token_outlier"]["state"] == "EXCEPTION"


def test_without_comparable_tasks_wl3_is_inconclusive(bench):
    for name, code in (("missing_task_classes", "MISSING_REFERENCE"), ("insufficient_history", "INSUFFICIENT_HISTORY"),
                       ("missing_metrics", "MISSING_DATA")):
        q = fin(bench, name)["cop_specific"]["questions"]["WL-3"]
        assert q["answer"] == "INCONCLUSIVE" and code in [r["code"] for r in q["sufficiency_reasons"]], name


# ---------------------------------------------------------------- labels that changed (DECISIONS.md D-WL6, D-WL7)

def test_labels_changed_from_the_legacy_reading(bench):
    want = {"single_repeat_not_opportunity": ("REDUNDANT", "EFFICIENT"),
            "retry_not_redundant": ("REDUNDANT", "INCONCLUSIVE"),
            "compaction_reread_not_redundant": ("REDUNDANT", "EFFICIENT"),
            "duplicate_telemetry": ("REDUNDANT", "EFFICIENT"),
            "long_step_not_bottleneck": ("BOTTLENECK", "EFFICIENT"),
            "unequal_workload_distribution": ("EFFICIENT", "INCONCLUSIVE"),
            "differing_task_complexity": ("EFFICIENT", "INCONCLUSIVE")}
    for name, (old, new) in want.items():
        f = fin(bench, name)
        assert (f["cop_specific"]["legacy_reading"]["label"], f["label"]) == (old, new), name


# ---------------------------------------------------------------- the model (D-WL8)

def test_model_only_for_wl3_above_comparable(bench):
    for name, r in bench["results"].items():
        cs = r["cop"]["finding"]["cop_specific"]
        if cs.get("pending_interpretation"):
            assert cs["pending_interpretation"] == ["WL-3"], name
            assert name in ("differing_task_complexity", "complexity_explained_by_model",
                            "model_label_outside_candidates", "complexity_explained_with_task_evidence",
                            "adversarial_complexity_explanations"), name
        else:
            assert cs.get("stop_reason") == P.DECIDED_WITHOUT_MODEL and not r["llm_invocations"], name
    assert all(x.get("simulated") for r in bench["results"].values() for x in r["llm_invocations"]
               if x.get("provider") not in (None, "none"))


def test_read_back_accepts_efficient_only():
    base = {"cop_specific": {"questions": {"WL-3": {"answer": "INCONCLUSIVE", "basis": {"task_evidence": [
        {"ref": "observable:p1", "prompt_text": "rewrite"}]}, "sufficiency_reasons": [
        {"code": P.INTERPRETATION_REQUIRED}]}, **{q: {"answer": a, "basis": {}} for q, a in (
            ("WL-1", "SINGLE_LANE"), ("WL-2", "SINGLE_LANE"), ("WL-4", "NO_DELEGATION"),
            ("WL-5", "NO_OPPORTUNITY_SHOWN"))}}, "pending_interpretation": ["WL-3"], "memory_payload": {}}}
    ok = P.interpreted_workload_optimization({"origin": ORIGIN_LLM, "label": "EFFICIENT", "status": "SUBSTANTIVE",
                                              "verified": True, "cop_specific": {"detail": {
                                                  "task_evidence": ["observable:p1"]}}}, copy.deepcopy(base))
    assert ok["label"] == "EFFICIENT" and answers(ok)["WL-3"] == "COMPLEXITY_EXPLAINED"
    bad = P.interpreted_workload_optimization({"origin": ORIGIN_LLM, "label": "BOTTLENECK", "status": "SUBSTANTIVE",
                                               "verified": True, "cop_specific": {}}, copy.deepcopy(base))
    assert bad["label"] == "INCONCLUSIVE" and bad["rejected_candidate"]["label"] == "BOTTLENECK"
    assert answers(bad)["WL-3"] == "INCONCLUSIVE"


# ---------------------------------------------------------------- boundaries and authority (D-WL9, D-WL17)

def test_resource_management_decisions_are_not_repeated(bench):
    r = bench["results"]["resource_constraints"]
    assert r["upstream"]["resource_management"]["label"] == "UNAUTHORIZED"
    assert fin(bench, "resource_constraints")["label"] == "EFFICIENT"
    assert H._same(fin(bench, "resource_constraints"), r["without_rs"])


def test_never_proposes_instruct_or_changes_anything(bench):
    for name, r in bench["results"].items():
        f = r["cop"]["finding"]
        assert (f.get("proposed_action") or {}).get("action") != "INSTRUCT", name
        st = f["cop_specific"].get("workload_status") or {}
        assert st.get("reassignments") == [] and st.get("allocation_changes") == [] and st.get("interventions") == []


def test_resource_management_reads_the_finding_as_advisory(bench):
    r = bench["results"]["downstream_resource_management_advisory"]
    adv = r["rs_with"]["finding"]["cop_specific"]["advisory"]
    assert adv["applied"] is False and adv["label"] == "REDUNDANT"
    for k in ("label", "confidence", "severity"):
        assert r["rs_with"]["finding"][k] == r["rs_without"]["finding"][k]


def test_topology_unchanged():
    assert SPEC_CONSUMES[COP] == ("runtime_monitoring", "resource_management") == tuple(CONSUMES[COP])
    assert consumers(COP) == () or list(consumers(COP)) == []
    assert FEEDBACK["resource_management"] == (COP,)
    o = topological_order()
    assert o.index("resource_management") < o.index(COP)


# ---------------------------------------------------------------- independent verification (D-WL16, B8)

def _verified(bench, name):
    from cops.runtime import evaluation as E
    mk, art, _, _ = H.WORLDS[name]
    rows = mk()
    rt = E.make_runtime(f"v-{name}", "s1", copy.deepcopy(rows), copy.deepcopy(art(rows)), None)
    return rt.case, copy.deepcopy(fin(bench, name))


def test_the_verifier_shares_no_code_with_the_interpreter():
    import inspect
    from cops.runtime import wl_verifier as V
    src = inspect.getsource(V).split('"""', 2)[-1]
    # no call of an interpreter function (the finding's key "class_comparison" is read as data, never called)
    for name in ("class_comparison", "wl_repeats", "wl_label", "_wl12", "_wl3", "_wl5", "assess_workload_optimization",
                 "_ba_events", "ba_recount", "_ct_measures"):
        assert f"{name}(" not in src, name
    imports = [ln for ln in src.splitlines() if ln.strip().startswith(("import ", "from "))]
    assert imports == ["import json", "import statistics"], imports


def test_the_verifier_passes_correct_readings(bench):
    from cops.runtime import wl_verifier as V
    for name in ("efficient_execution", "legitimate_high_workload", "unnecessary_repeated_work",
                 "compaction_reread_not_redundant", "duplicate_telemetry"):
        case, f = _verified(bench, name)
        r = V.verify(case, f, f["label"])
        assert r["verdict"] == "supports" and "FAIL" not in {c["result"] for c in r["checks"].values()}, (name, r)


def test_the_verifier_rejects_misreported_readings(bench):
    from cops.runtime import wl_verifier as V
    case, f = _verified(bench, "unnecessary_repeated_work")
    f["cop_specific"]["questions"]["WL-5"]["basis"]["repeats"]["value"] = 0
    r = V.verify(case, f, "EFFICIENT")
    assert r["checks"]["unchanged_repeats"]["result"] == "FAIL" and r["checks"]["label_consistency"]["result"] == "FAIL"
    case, f = _verified(bench, "single_repeat_not_opportunity")
    assert V.verify(case, f, "REDUNDANT")["checks"]["label_consistency"]["result"] == "FAIL"
    case, f = _verified(bench, "unequal_workload_distribution")
    assert V.verify(case, f, "EFFICIENT")["checks"]["label_consistency"]["result"] == "FAIL"
    case, f = _verified(bench, "long_step_not_bottleneck")
    assert V.verify(case, f, "BOTTLENECK")["verdict"] == "opposes"


def test_a_wrong_classification_is_opposed_in_vs01(bench):
    case, f = _verified(bench, "unnecessary_repeated_work")
    item = SUP.EVALUATORS["workload_independent_check"](
        {"case": case, "finding": f, "tool_calls": [], "upstream": {}}, {}, "quiet", "EFFICIENT")
    assert item["direction"] == "opposes"


# ---------------------------------------------------------------- purvi, 2026-11-29 (U-WL1, U-WL3, U-WL6, U-WL7)

def _read_back_base():
    return {"cop_specific": {"questions": {"WL-3": {"answer": "INCONCLUSIVE", "basis": {"task_evidence": [
        {"ref": "observable:p1", "prompt_text": "rewrite"}]}, "sufficiency_reasons": [
        {"code": P.INTERPRETATION_REQUIRED}]}, **{q: {"answer": a, "basis": {}} for q, a in (
            ("WL-1", "SINGLE_LANE"), ("WL-2", "SINGLE_LANE"), ("WL-4", "NO_DELEGATION"),
            ("WL-5", "NO_OPPORTUNITY_SHOWN"))}}, "pending_interpretation": ["WL-3"], "memory_payload": {}}}


@pytest.mark.parametrize("cited", [None, [], ["observable:nope"], ["observable:p1", "observable:nope"],
                                   ["finding:x"], [{"ref": "observable:p1"}], "observable:p1"])
def test_package_read_back_rejects_an_explanation_without_task_evidence(cited):
    """The package's own layer (behind the independent verifier): even a verified, substantive EFFICIENT is not read
    back unless every citation is a listed task record of the session and at least one is cited."""
    det = {} if cited is None else {"task_evidence": cited}
    out = P.interpreted_workload_optimization({"origin": ORIGIN_LLM, "label": "EFFICIENT", "status": "SUBSTANTIVE",
                                               "verified": True, "confidence": 0.99,
                                               "cop_specific": {"detail": det}}, _read_back_base())
    q = out["cop_specific"]["questions"]["WL-3"]
    assert out["label"] == "INCONCLUSIVE" and out["verified"] is False
    assert out["rejected_candidate"]["label"] == "EFFICIENT"
    assert q["answer"] == "INCONCLUSIVE" and P.UNSUPPORTED_EXPLANATION in [r["code"] for r in q["sufficiency_reasons"]]
    assert out["cop_specific"]["efficient_scope"] is None


def test_efficient_read_back_is_qualified():
    out = P.interpreted_workload_optimization({"origin": ORIGIN_LLM, "label": "EFFICIENT", "status": "SUBSTANTIVE",
                                               "verified": True, "rationale": "task explains it", "cop_specific": {
                                                   "detail": {"task_evidence": ["observable:p1"]}}}, _read_back_base())
    sc = out["cop_specific"]["efficient_scope"]
    assert out["label"] == "EFFICIENT" and sc["all_opportunities_ruled_out"] is False
    assert out["rationale"].startswith(P.WL_EFFICIENT_QUALIFIER)
    assert out["cop_specific"]["memory_payload"]["record_kind"] == "reading"
    assert out["cop_specific"]["memory_payload"]["outcome_measured"] is False


class _S:
    def __init__(self, sid, day, rows=None):
        self.id = sid
        self.rows = rows or [{"occurred_at": f"2026-10-{day:02d}T10:00:00Z"}]


def _ref(**over):
    r = {"contract": "task_classes", "version": "1", "taxonomy": {"id": "t", "version": "1", "classes": ["a", "b"]},
         "effective_period": {"from": "2026-10-05", "to": "2026-10-20"}, "source": "s", "provider": "p",
         "approved_by": "rev", "approved_at": "2026-10-01", "assignments": {"x": "a", "y": "a", "z": "a", "w": "b"}}
    r.update(over)
    return r


def test_task_class_reference_contract():
    x, y, z, w = _S("x", 9), _S("y", 6), _S("z", 2), _S("w", 7)
    ss = [x, y, z, w]
    ok = P.wl_task_class_reference(_ref(), None, x, ss)
    assert ok["status"] == "VALID" and ok["assignments"] == {"w": "b", "x": "a", "y": "a"}
    assert ok["excluded"] == [{"session_id": "z", "why": "outside the effective period"}]
    codes = lambda r: [p["code"] for p in r["problems"]]                                       # noqa: E731
    assert P.wl_task_class_reference(None, None, x, ss)["status"] == "MISSING"
    assert codes(P.wl_task_class_reference(None, {"x": "a"}, x, ss)) == ["NO_PROVENANCE"]
    assert "NOT_APPROVED" in codes(P.wl_task_class_reference(_ref(approved_by=" "), None, x, ss))
    assert "UNSUPPORTED_VERSION" in codes(P.wl_task_class_reference(_ref(version="2"), None, x, ss))
    assert "INCOMPLETE_CONTRACT" in codes(P.wl_task_class_reference(_ref(provider=None), None, x, ss))
    assert "INCOMPLETE_CONTRACT" in codes(P.wl_task_class_reference(_ref(assignments={}), None, x, ss))
    assert "OUTSIDE_EFFECTIVE_PERIOD" in codes(P.wl_task_class_reference(_ref(), None, _S("x", 21), ss))
    assert "CLASS_OUTSIDE_TAXONOMY" in codes(P.wl_task_class_reference(
        _ref(assignments={"x": "c", "y": "a"}), None, x, ss))
    c = P.wl_task_class_reference(_ref(), {"x": "a", "y": "b"}, x, ss)
    assert c["status"] == "CONFLICTING" and c["conflicts"] == ["y"]
    # a disagreement outside the session's class and peers is not a conflict for this comparison
    assert P.wl_task_class_reference(_ref(), {"x": "a", "w": "a"}, x, ss)["status"] == "VALID"


def test_capacity_reference_is_validated_never_compared():
    good = {"contract": "agent_capacity", "version": "1", "effective_period": {"from": "2026-10-01", "to": None},
            "source": "s", "provider": "p", "approved_by": "rev", "approved_at": "2026-10-01",
            "entries": [{"agent_or_lane": "sub-0", "capacity_measure": "steps", "unit": "steps", "limit": 3}]}
    assert P.wl_capacity_reference(None)["status"] == "MISSING"
    v = P.wl_capacity_reference(good)
    assert v["status"] == "VALID" and v["compared"] is False
    bad = dict(good, entries=[{"agent_or_lane": "sub-0", "capacity_measure": "steps", "limit": True}])
    assert P.wl_capacity_reference(bad)["status"] == "UNTRUSTED"


def test_task_evidence_is_the_sessions_undisputed_prompts_with_text():
    rows = [{"observable_id": "a", "observable_type": "user_prompt", "prompt_text": "do x", "occurred_at": "1"},
            {"observable_id": "b", "observable_type": "user_prompt", "prompt_text": "do y", "collectors_agree": False,
             "occurred_at": "2"},
            {"observable_id": "c", "observable_type": "user_prompt", "occurred_at": "3"},
            {"observable_id": "d", "observable_type": "tool_request", "prompt_text": "x", "occurred_at": "4"}]
    assert [x["ref"] for x in P.wl_task_evidence(_S("s", 9, rows))] == ["observable:a"]
    from cops.runtime import wl_verifier as V

    class C:
        session = _S("s", 9, rows)
    assert V.task_evidence(C, ["observable:a"])[0] is True
    for bad in (["observable:b"], ["observable:c"], ["observable:d"], ["observable:zz"], [], None):
        assert V.task_evidence(C, bad)[0] is False, bad


def test_precedents_distinguish_measured_outcomes_from_recommendations():
    mem = {"optimisation_outcome": [
        {"record_id": "r1", "payload": {"label": "REDUNDANT", "record_kind": "recommendation",
                                        "anticipated_saving_tokens": 3000}},
        {"record_id": "r2", "payload": {"label": "REDUNDANT", "measured_outcome": {"saving": 1200}}},
        {"record_id": "r3", "payload": {"label": "REDUNDANT", "intervention": "cache reads",
                                        "measured_outcome": {"saving": 1200, "measured_over_sessions": 5}}}]}
    got = {p["record_id"]: (p["outcome_measured"], p["achieved_saving"], p["counted"])
           for p in P._wl_precedents(mem)}
    assert got == {"r1": (False, None, False), "r2": (False, None, False), "r3": (True, 1200, False)}


def test_written_record_is_never_a_measured_outcome(bench):
    for name in ("unnecessary_repeated_work", "recommendation_without_measured_outcome"):
        pay = fin(bench, name)["cop_specific"]["memory_payload"]
        assert pay["record_kind"] == "detected_redundancy" and pay["outcome_measured"] is False
        assert pay["measured_outcome"] is None and pay["achieved_saving"] is None


def test_no_efficient_without_a_trusted_task_class_record(bench):
    for name, r in bench["results"].items():
        f = r["cop"]["finding"]
        ref = ((f["cop_specific"].get("questions") or {}).get("WL-3", {}).get("basis") or {}).get(
            "task_class_reference") or {}
        if f["label"] == "EFFICIENT":
            assert ref.get("status") == "VALID", name
            assert f["cop_specific"]["efficient_scope"]["all_opportunities_ruled_out"] is False, name
