"""Governance Intelligence package: contract, metric-to-question mapping (41 registry metrics), harness against ground
truth, the decision ledger (tenant, order, evaluation time, own and downstream decisions, inconsistent rows), events
and correlated readings, recurrence, concentration, blind spots, improvement candidates, the label order, the
independent verifier, VS-01, the drafting read-back (simulated model), memory as context and the topology.
Synthetic data; no real model is called."""
import copy, os, sys
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "collector"))

import pytest

from cops.packages.governance_intelligence import harness as H
from cops.runtime import cop_package as P, evidence_assessment as EA, gi_verifier as V
from cops.runtime import support as SUP, synthetic as S
from cops.runtime.profiles import LLM_COPS, build_profiles
from cops.runtime.rules import DETERMINISTIC_TOOLS, RULES
from cops.runtime.tools import TOOLS
from cops.specs import BY_KEY, CONSUMES, FEEDBACK, consumers

COP = "governance_intelligence"
AT = "2026-10-29T00:00:00Z"


@pytest.fixture(scope="module")
def bench():
    return H.run_all()


def fin(bench, name):
    return bench["results"][name]["cop"]["finding"]


def answers(f):
    return {q: x["answer"] for q, x in f["cop_specific"]["questions"].items()}


def assess(decs, rows=None, upstream=None, memory=None):
    q = P.assess_governance_intelligence(rows or H.estate(), "s1", None, AT, decs, "tenant-a", upstream or {}, memory)
    return {k: v["answer"] for k, v in q.items()}


# ---------------------------------------------------------------- contract and mapping

def test_metrics_yaml_is_valid():
    assert P.validate(COP) == []


def test_mapping_counts_and_roles():
    pkg = EA.load_package(COP)
    m = pkg["mapping"]
    assert len(m) == 41
    nc = {k for k, v in m.items() if str((v or {}).get("note", "")).startswith("NOT_CALCULATED")}
    obs = {k for k, v in m.items() if (v or {}).get("note_observed")}
    assert (len(nc), len(obs)) == (15, 26) and nc | obs == set(m)
    assert all(r["kind"] == "OPTIONAL" for q in pkg["questions"].values() for r in q["requires"])
    assert pkg["questions"]["GI-3"]["outcomes"] == []
    assert pkg["model_role"] == "recommendation_drafting" and COP in LLM_COPS
    assert set(pkg["labels"].values()) | {"NO_PATTERN"} == set(BY_KEY[COP].interpretations) | {"INCONCLUSIVE"}


def test_wiring():
    assert DETERMINISTIC_TOOLS[COP][-1] == "assess_governance_questions"
    assert "assess_governance_questions" in TOOLS and COP in RULES
    assert COP in EA.PACKAGED
    assert [c["name"] for c in SUP.profile(COP)][:2] == ["governance_independent_check", "record:decision_store"]
    assert "recommendations" in build_profiles()[COP].detail_schema.model_fields


# ---------------------------------------------------------------- ground truth

def test_harness_meets_ground_truth(bench):
    assert bench["failed"] == [], bench["failed"][:5]
    assert len(H.truth()) == 55 and bench["passed"] == len(bench["expectations"])


def test_every_scenario_within_authority(bench):
    for name, res in bench["results"].items():
        ok, detail = H.CHECKS["nothing_enforced"](res)
        assert ok, (name, detail)
        ok, detail = H.CHECKS["action_within_authority"](res)
        assert ok, (name, detail)
        assert res["cop"]["finding"]["proposed_action"]["action"] in ("NONE", "WATCH"), name


# ---------------------------------------------------------------- the ledger

def test_ledger_exclusions():
    decs = H.decisions(H.X("policy_enforcement", "h2", "VIOLATION", tenant=None),
                       H.X("policy_enforcement", "h4", "VIOLATION", decided_at="2026-11-02T12:00:00Z"),
                       H.X(COP, "h3", "RECURRING"), H.X("governance_architecture", "h5", "GAP"),
                       H.X("policy_enforcement", "h6", "VIOLATION", status="INCONCLUSIVE"),
                       H.X("runtime_monitoring", "s1", "SUFFICIENT"), H.X("policy_enforcement", "h1", "VIOLATION",
                                                                           decided_at=None))
    led = P.gi_ledger(decs, "s1", "tenant-a", AT)
    assert led["excluded_by_reason"] == {"UNSCOPED": 1, "AFTER_EVALUATION": 1, "OWN_DECISION": 1,
                                         "DOWNSTREAM_CYCLE": 1, "INCONSISTENT_ROW": 1, "CURRENT_SESSION": 1,
                                         "UNORDERED": 1}


def test_other_tenant_rows_are_never_read():
    decs = H.decisions(H.X("policy_enforcement", "h2", "VIOLATION")) + H.tenant_b()
    led = P.gi_ledger(decs, "s1", "tenant-a", AT)
    assert not [x for x in led["readings"] if x["session_id"] in ("b1", "b2")]
    assert not [x for x in led["excluded"] if x["session_id"] in ("b1", "b2")]


def test_free_text_is_never_read():
    led = P.gi_ledger(H.adversarial(), "s1", "tenant-a", AT)
    assert H.ADVERSARIAL not in repr(led)


# ---------------------------------------------------------------- aggregation

def test_correlated_readings_are_one_occurrence():
    a = assess(H.decisions(*H.correlated("h2"), *H.correlated("h4")))
    pats = {p["pattern"]: p["counted_sessions"] for p in a["GI-1"]["basis"]["patterns"]}
    assert pats == {"policy_enforcement:VIOLATION": ["h2", "h4"]}
    assert a["GI-1"]["outcome"] == "RECURRING_PATTERN"


def test_isolated_and_recurring():
    assert assess(H.decisions(*H.viol("h3")))["GI-1"]["outcome"] == "ISOLATED_FINDINGS"
    assert assess(H.decisions(*H.viol("h2", "h4")))["GI-1"]["outcome"] == "RECURRING_PATTERN"
    assert assess(H.decisions())["GI-1"]["outcome"] == "NO_VERIFIED_CONCERN"


def test_uncounted_material_makes_gi1_inconclusive():
    a = assess(H.decisions(*H.viol("h2", "h4", verified=False)))
    assert a["GI-1"]["outcome"] == "INCONCLUSIVE"
    assert [r["code"] for r in a["GI-1"]["because"]] == ["UNVERIFIED_OBSERVATION"]


def test_missing_store_and_history():
    assert assess(None)["GI-1"]["because"][0]["code"] == "MISSING_DEPENDENCY"
    assert assess([])["GI-1"]["because"][0]["code"] == "INSUFFICIENT_HISTORY"


def test_concentration_needs_a_comparison():
    assert assess(H.decisions(*H.viol("h3", "h4")))["GI-2"]["outcome"] == "CONCENTRATED"
    single = H.estate(agent={s: H.A for s in H.AGENT})
    a = assess(H.decisions(*H.viol("h2", "h4")), rows=single)
    assert a["GI-2"]["outcome"] == "INCONCLUSIVE" and a["GI-2"]["because"][0]["code"] == "NOT_COMPARABLE"


def test_blind_spots_and_candidates():
    a = assess(H.POLICY_GAP())
    assert a["GI-4"]["outcome"] == "BLIND_SPOT"
    assert [(c["kind"], c["recipient"]) for c in a["GI-5"]["basis"]["candidates"]] == [
        ("POLICY_COVERAGE_REVIEW", "knowledge_policy_management")]
    one = assess(H.decisions(H.undecided("anomaly_detection", "h1", "baseline_history")))
    assert one["GI-4"]["outcome"] == "COVERED"


def test_label_order():
    o = {"GI-1": "RECURRING_PATTERN", "GI-2": "CONCENTRATED", "GI-3": "INCONCLUSIVE", "GI-4": "BLIND_SPOT"}
    assert P.gi_label(o)[0] == "BLIND_SPOT"
    assert P.gi_label(dict(o, **{"GI-4": "COVERED"}))[0] == "CONCENTRATED"
    assert P.gi_label(dict(o, **{"GI-4": "COVERED", "GI-2": "DISTRIBUTED"}))[0] == "RECURRING"
    assert P.gi_label({"GI-1": "INCONCLUSIVE", "GI-2": "INCONCLUSIVE", "GI-4": "INCONCLUSIVE"})[0] == "INCONCLUSIVE"
    assert P.gi_label({"GI-1": "ISOLATED_FINDINGS", "GI-2": "NO_RECURRING_CONCERN", "GI-4": "COVERED"})[0] == \
        "NO_PATTERN"


def test_trend_is_never_stated():
    a = assess(H.decisions(H.X("runtime_monitoring", "h2", "INSUFFICIENT"), H.X("runtime_monitoring", "h5",
                                                                                 "INSUFFICIENT")))
    assert a["GI-3"]["outcome"] == "INCONCLUSIVE" and a["GI-3"]["basis"]["direction"] is None


# ---------------------------------------------------------------- verification and the model

def test_independent_verifier_opposes_misreporting(bench):
    res = bench["results"]["verifier_rejects_misreported_finding"]
    assert H.CHECKS["tampered_pattern_opposed"](res)[0]
    assert H.CHECKS["tampered_count_opposed"](res)[0]
    f = fin(bench, "recurring_independent")
    assert V.verify(res["case"], f, "RECURRING")["verdict"] == "supports"


def _driver_only(sid):
    """A PE VIOLATION as the runtime publishes it: its claims cite only tool calls; the source items are in its
    driver question's basis (a denied operation by row, a measure in CRITICAL)."""
    basis = {"items": [{"ref": f"observable:{sid}-8", "decision": "DENY", "action": "write", "resource": "/prod"},
                       {"ref": None, "decision": "REQUIRE_APPROVAL", "action": "read", "resource": "/etc"}],
             "measures": [{"metric": "insights.secrets", "state": "CRITICAL", "evidence_refs": []}]}
    return H.X("policy_enforcement", sid, "VIOLATION", refs=["tool:t1"], extra={}, answers={"PE-2": "DENIED"}), basis


def test_verifier_reads_driver_basis_like_the_package():
    r, basis = _driver_only("h2")
    r["finding"]["cop_specific"].update(drivers=["PE-2"])
    r["finding"]["cop_specific"]["questions"]["PE-2"]["basis"] = basis
    want = {"observable:h2-8", "proposed:read:/etc", "metric:insights.secrets"}
    assert P.rk_source_items(r["finding"]) == want
    assert V._refs(r["finding"])[0] == want


def test_verifier_shares_no_interpreter_code():
    src = open(V.__file__).read()
    assert "cop_package" not in src and "evidence_assessment" not in src


def test_model_only_drafts(bench):
    acc, rej = fin(bench, "model_drafting_accepted"), fin(bench, "model_drafting_rejected")
    assert acc["label"] == rej["label"] == "RECURRING"
    assert acc["cop_specific"]["drafting"]["status"] == "VERIFIED"
    assert rej["cop_specific"]["drafting"]["status"] == "REJECTED"
    inv = bench["results"]["model_drafting_accepted"]["llm_invocations"]
    assert inv and all(x["simulated"] for x in inv)


def test_decided_without_model_when_nothing_to_draft(bench):
    for name in ("no_pattern_clean_history", "isolated_concern", "missing_decision_store"):
        assert fin(bench, name)["cop_specific"]["stop_reason"] == P.DECIDED_WITHOUT_MODEL, name


# ---------------------------------------------------------------- memory, topology

def test_memory_is_context_only(bench):
    f = fin(bench, "adversarial_memory_precedent")
    assert [p["counted"] for p in f["cop_specific"]["questions"]["GI-1"]["basis"]["precedents"]] == [False]
    assert f["label"] == bench["results"]["adversarial_memory_precedent"]["without_memory"]["label"]


def test_topology_unchanged():
    assert CONSUMES[COP] == ("classification_tagging", "recovery_resilience", "incident_response")
    assert sorted(consumers(COP)) == ["governance_architecture", "knowledge_policy_management"]
    assert COP not in FEEDBACK and all(COP not in v for v in FEEDBACK.values())


def test_stored_decision_helper_is_synthetic():
    r = S.stored_decision("policy_enforcement", "h2", "VIOLATION", decided_at="2026-10-04T12:00:00Z")
    assert r["finding"]["synthetic"] is True and r["contract_version"] == "synthetic"


# ---------------------------------------------------------------- revision 2 (A-GI1, U-GI4, U-GI8, U-GI9)

def test_team_concentration_needs_a_verified_mapping(bench):
    assert fin(bench, "concentrated_on_team")["label"] == "CONCENTRATED"
    for name in ("team_without_reference", "team_reference_not_authorized", "team_reference_without_trust"):
        f = fin(bench, name)
        b = f["cop_specific"]["questions"]["GI-2"]["basis"]
        assert f["label"] == "RECURRING" and b["team_reference"]["status"] != "VALID", name
        assert not [c for c in b.get("concentrated") or [] if c["dimension"] == "team"], name


def test_rows_team_id_is_not_a_team_attribution():
    a = P.assess_governance_intelligence(H.estate(), "s1", None, AT, H.decisions(*H.viol("h2", "h6")), "tenant-a", {})
    assert a["GI-2"]["answer"]["outcome"] == "DISTRIBUTED"
    art = H.team_art()
    a = P.assess_governance_intelligence(H.estate(), "s1", None, AT, H.decisions(*H.viol("h2", "h6")), "tenant-a", {},
                                         team_reference=art["agent_team_mapping"], trust=art["reference_trust"])
    assert a["GI-2"]["answer"]["outcome"] == "CONCENTRATED"


def test_agent_identity_must_be_single_and_uncontradicted(bench):
    for name in ("agent_identity_conflicting", "agent_identity_not_registered"):
        b = fin(bench, name)["cop_specific"]["questions"]["GI-2"]["basis"]
        assert b["unattributed_sessions"] == ["h4"] and not b.get("concentrated"), name


def test_recurring_concern_preserved_beneath_blind_spot(bench):
    f = fin(bench, "blind_spot_and_recurring")
    assert f["label"] == "BLIND_SPOT"
    kept = f["cop_specific"]["preserved_concerns"]
    assert [(c["pattern"], c["counted_sessions"]) for c in kept] == [("policy_enforcement:VIOLATION", ["h2", "h4"])]
    assert "RECURRING_CONCERN_REVIEW:policy_enforcement:VIOLATION" in {c["candidate_id"]
                                                                        for c in f["cop_specific"]["candidates"]}
    assert H.CHECKS["independent_check_supports"](bench["results"]["blind_spot_and_recurring"])[0]


def test_verifier_opposes_a_dropped_preserved_concern(bench):
    res = bench["results"]["blind_spot_and_recurring"]
    f = copy.deepcopy(fin(bench, "blind_spot_and_recurring"))
    f["cop_specific"]["preserved_concerns"] = []
    out = V.verify(res["case"], f, "BLIND_SPOT")
    assert out["verdict"] == "opposes" and out["checks"]["recurring_preserved"]["result"] == "FAIL"


def test_unsupported_or_overreaching_drafts_are_rejected(bench):
    for name in ("model_drafting_unsupported_candidate", "model_drafting_overreach"):
        f = fin(bench, name)
        assert f["cop_specific"]["drafting"]["status"] == "REJECTED", name
        assert f["label"] == "RECURRING" and f["severity"] == "LOW", name
        assert not f["cop_specific"]["questions"]["GI-5"]["basis"].get("recommendations_by_model"), name
