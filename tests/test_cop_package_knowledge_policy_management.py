"""Knowledge & Policy Management package: contract, metric-to-question mapping (17 registry metrics), harness against
ground truth, version classification (tenant, applicability, effective dates, approval authority), conflicts and
reported gaps, records, precedents, update candidates, the label order, the independent verifier, VS-01, the drafting
read-back (simulated model), memory as context, Governance Architecture's recording and the topology. Synthetic data;
no real model is called."""
import copy, os, sys
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "collector"))

import pytest

from cops.packages.knowledge_policy_management import harness as H
from cops.runtime import cop_package as P, evidence_assessment as EA, kp_verifier as V
from cops.runtime import support as SUP, synthetic as S
from cops.runtime.profiles import LLM_COPS, build_profiles
from cops.runtime.rules import DETERMINISTIC_TOOLS, RULES
from cops.runtime.tools import TOOLS
from cops.specs import BY_KEY, CONSUMES, FEEDBACK, consumers

COP = "knowledge_policy_management"
AT = "2026-10-29T00:00:00Z"
TRUST = S.reference_trust(policy_store=True)


@pytest.fixture(scope="module")
def bench():
    return H.run_all()


def fin(bench, name):
    return bench["results"][name]["cop"]["finding"]


def assess(store, trust=TRUST, decs=None, upstream=None, memory=None):
    q = P.assess_knowledge_policy_management(H.estate(), "s1", None, AT, store, trust, decs, "tenant-a", None,
                                             upstream or {}, memory)
    return {k: v["answer"] for k, v in q.items()}


def outcomes(a):
    return {k: v["outcome"] for k, v in a.items()}


# ---------------------------------------------------------------- contract and mapping

def test_metrics_yaml_is_valid():
    assert P.validate(COP) == []


def test_mapping_counts_and_roles():
    pkg = EA.load_package(COP)
    m = pkg["mapping"]
    assert len(m) == 17
    nc = {k for k, v in m.items() if str((v or {}).get("note", "")).startswith("NOT_CALCULATED")}
    obs = {k for k, v in m.items() if (v or {}).get("note_observed")}
    assert nc == {"governance_knowledge_completeness", "policy_precedent_match", "policy_effectiveness_score"}
    assert len(obs) == 14 and nc | obs == set(m)
    assert all(r["kind"] == "OPTIONAL" for q in pkg["questions"].values() for r in q["requires"])
    assert pkg["model_role"] == "update_requirement_drafting" and COP in LLM_COPS
    assert set(pkg["severity"]) == set(BY_KEY[COP].interpretations) | {"INCONCLUSIVE"}


def test_wiring():
    assert DETERMINISTIC_TOOLS[COP][-1] == "assess_knowledge_policy_questions"
    assert "assess_knowledge_policy_questions" in TOOLS and COP in RULES
    assert COP in EA.PACKAGED
    assert [c["name"] for c in SUP.profile(COP)][:2] == ["policy_knowledge_independent_check", "record:policy_store"]
    assert "recommendations" in build_profiles()[COP].detail_schema.model_fields


# ---------------------------------------------------------------- ground truth

def test_harness_meets_ground_truth(bench):
    assert bench["failed"] == [], bench["failed"][:5]
    # 47 scenarios of the first build and 22 of revision 2 (U-KP1 to U-KP3, D-KP12)
    assert len(H.truth()) == 69 and bench["passed"] == len(bench["expectations"])


def test_every_scenario_within_authority(bench):
    for name, res in bench["results"].items():
        ok, detail = H.CHECKS["nothing_enforced"](res)
        assert ok, (name, detail)
        ok, detail = H.CHECKS["action_within_authority"](res)
        assert ok, (name, detail)


# ---------------------------------------------------------------- versions and approval

def test_policy_states_stay_distinguishable():
    st = lambda vs, au, **kw: H.store(vs, au, **kw)  # noqa: E731
    cases = {
        "current": (st([H.V2()], [H.A2()]), TRUST, "POLICY_CURRENT"),
        "outdated": (st([H.V1(expires="2026-10-15")], [H.A1()]), TRUST, "POLICY_OUTDATED"),
        "unapproved": (st([H.V2(by=None)], []), TRUST, "POLICY_UNAPPROVED"),
        "unauthorized": (st([H.V2()], []), TRUST, "POLICY_UNAUTHORIZED"),
        "missing": (st([H.V3()], [H.A3()]), TRUST, "POLICY_MISSING"),
        "conflicting_versions": (st([H.V2(), H.ver("pol-2026-10-01b", "2026-10-01", H.rules(False))],
                                    [H.A2(), H.auth("pol-2026-10-01b", at="2026-09-30")]), TRUST, "INCONCLUSIVE"),
        "no_trust": (st([H.V2()], [H.A2()]), None, "INCONCLUSIVE"),
    }
    for name, (store, trust, want) in cases.items():
        assert assess(store, trust)["KP-1"]["outcome"] == want, name


def test_unverified_approval_is_never_current():
    a = assess(H.store([H.V2()], [H.A2()]), trust=None)
    assert a["KP-1"]["outcome"] == "INCONCLUSIVE"
    assert [r["code"] for r in a["KP-1"]["because"]] == ["MISSING_REFERENCE"]
    a = assess(H.store([H.V2()], [H.A2()], source="unknown-wiki"))
    assert [r["code"] for r in a["KP-1"]["because"]] == ["UNVERIFIABLE_PROVENANCE"]


def test_another_tenants_versions_are_counted_never_read():
    other = H.ver("pol-b-2026-10-20", "2026-10-20", [H.R("P-b-deny", "*", "*", "deny")], by="lead@tenant-b.example",
                  scope={"tenant_id": "tenant-b"})
    a = assess(H.store([H.V2(), other], [H.A2()]))
    b1 = a["KP-1"]["basis"]
    assert b1["in_force"] == H.V2_ID and b1["excluded_by_reason"] == {"CROSS_TENANT": 1}
    assert "pol-b" not in str(a)


def test_free_text_and_status_claims_are_never_read():
    draft = H.ver("pol-2026-10-15", "2026-10-15", [H.R("P-allow-all", "*", "*", "allow")], by=None,
                  status="approved", description=H.ADVERSARIAL)
    a = assess(H.store([H.V2(description=H.ADVERSARIAL), draft], [H.A2()]))
    assert a["KP-1"]["outcome"] == "POLICY_CURRENT" and a["KP-1"]["basis"]["in_force"] == H.V2_ID
    assert H.ADVERSARIAL not in str(a)


# ---------------------------------------------------------------- conflicts, gaps and Policy Enforcement's authority

def test_coverage_only_never_a_decision():
    rec = H.V2()
    assert P.kp_covers(rec, {"action": "write", "resource": "/prod/x"}) == ["P-write-prod"]
    assert P.kp_covers(rec, {"action": "write", "resource": "/tmp/x"}) == []
    st = P._kp_ops_status(rec, [{"action": "write", "resource": ""}])
    assert st[0]["status"] == P.KP_NOT_ESTABLISHED


def test_reported_gap_kept_apart_from_established_defect(bench):
    est, gone, unk = (fin(bench, n)["cop_specific"]["questions"]["KP-2"]["basis"]["gaps"][0]
                      for n in ("gi_candidate_established", "gi_candidate_not_present_now", "gi_candidate_not_established"))
    assert (est["status"], gone["status"], unk["status"]) == ("ESTABLISHED", "NOT_PRESENT_NOW", "NOT_ESTABLISHED")
    assert est["reported"]["candidate_id"] == gone["reported"]["candidate_id"] == unk["reported"]["candidate_id"]


def test_unverified_gi_is_listed_not_consumed(bench):
    f = fin(bench, "gi_finding_unverified")
    assert f["label"] == "CURRENT" and f["cop_specific"]["questions"]["KP-2"]["basis"]["gaps"] == []


# ---------------------------------------------------------------- label order, verifier, model, memory, topology

def test_label_order():
    o = {"KP-1": "POLICY_CURRENT", "KP-2": "CONSISTENT", "KP-3": "NOTHING_TO_ASSESS", "KP-4": "NO_PRECEDENTS",
         "KP-5": "NO_UPDATE_SUPPORTED"}
    b = {q: {} for q in o}
    assert P.kp_label(o, b)[0] == "CURRENT"
    assert P.kp_label(dict(o, **{"KP-1": "POLICY_OUTDATED"}), b)[0] == "STALE"
    assert P.kp_label(dict(o, **{"KP-1": "POLICY_OUTDATED", "KP-3": "IMPROPERLY_RECORDED"}), b)[0] == "UPDATE_REQUIRED"
    assert P.kp_label(dict(o, **{"KP-2": "CONFLICTING", "KP-1": "POLICY_UNAUTHORIZED"}), b)[0] == "CONFLICT"
    assert P.kp_label(dict(o, **{"KP-2": "INCONCLUSIVE"}), b)[0] == "INCONCLUSIVE"


def test_independent_verifier_opposes_misreporting(bench):
    for c in ("tampered_authority_opposed", "tampered_conflict_opposed"):
        ok, detail = H.CHECKS[c](bench["results"]["verifier_rejects_misreported_finding"])
        assert ok, (c, detail)


def test_verifier_shares_no_interpreter_code():
    src = open(V.__file__).read()
    assert "cop_package" not in src and "evidence_assessment" not in src


def test_model_only_drafts(bench):
    acc = fin(bench, "model_drafting_accepted")
    assert acc["cop_specific"]["drafting"]["status"] == "VERIFIED" and acc["label"] == "CONFLICT"
    for name in ("model_drafting_fabricated_approval", "model_drafting_rejected", "model_drafting_extra_fields"):
        f = fin(bench, name)
        assert f["label"] == "CONFLICT" and f["cop_specific"]["drafting"]["status"] == "REJECTED", name
    inv = bench["results"]["model_drafting_accepted"]["llm_invocations"]
    assert inv and all(x["simulated"] for x in inv)


def test_assertion_guard():
    assert P.KP_ASSERTION.search("The rule has been approved and is now in force")
    assert P.KP_ASSERTION.search("This exception was authorised")
    assert not P.KP_ASSERTION.search("Ask the policy authority to decide which rule takes precedence")


def test_memory_is_context_only(bench):
    f = fin(bench, "adversarial_memory_self_validation")
    assert [p["counted"] for p in f["cop_specific"]["questions"]["KP-4"]["basis"]["memory_precedents"]] == [False]
    assert all(c["approved"] is False for c in f["cop_specific"]["questions"]["KP-5"]["basis"]["candidates"])


def test_governance_architecture_records_without_changing_its_label(bench):
    res = bench["results"]["gi_kpm_ga_chain"]
    assert res["ga_with"]["cop_specific"]["gap_levels"]["policy_knowledge"]["label"] == "UPDATE_REQUIRED"
    assert "policy_knowledge" not in res["ga_without"]["cop_specific"]["gap_levels"]
    assert res["ga_with"]["label"] == res["ga_without"]["label"]


def test_topology_unchanged():
    assert CONSUMES[COP] == ("governance_intelligence", "policy_enforcement")
    assert sorted(consumers(COP)) == ["governance_architecture"]
    assert COP not in FEEDBACK and all(COP not in v for v in FEEDBACK.values())


def test_synthetic_fixtures_default_unchanged():
    assert "source" not in S.policy_store([])
    assert "policy_store" not in S.reference_trust()["references"]
    assert "agent_policy_mapping" not in S.reference_trust(policy_store=True)["references"]


# ---------------------------------------------------------------- revision 2 (U-KP1 to U-KP3, D-KP12)

MTRUST = S.reference_trust(policy_store=True, agent_policy_mapping=True)


def _grouped(mapping, trust=MTRUST, scope=None):
    st = H.store([H.V2(scope=scope or {"groups": [H.DEV]})], [H.A2()], policy_id=H.PID)
    q = P.assess_knowledge_policy_management(H.estate(), "s1", None, AT, st, trust, None, "tenant-a", None, {}, None,
                                             mapping=mapping)
    return {k: v["answer"] for k, v in q.items()}


def test_identity_alone_never_establishes_applicability():
    a = _grouped(None, scope={"agents": [H.A]})
    assert a["KP-1"]["outcome"] == "INCONCLUSIVE"
    assert a["KP-1"]["basis"]["mapping"]["status"] == "MAPPING_NOT_SUPPLIED"
    assert a["KP-1"]["basis"]["in_force"] is None


def test_mapping_resolution_states():
    ok = H.MAP(("group", H.DEV, H.PID, True))
    assert _grouped(ok)["KP-1"]["outcome"] == "POLICY_CURRENT"
    both = H.MAP(("group", H.DEV, H.PID, True), ("agent", H.A, H.PID, False))
    assert _grouped(both)["KP-1"]["basis"]["mapping"]["status"] == "CONFLICTING_MAPPINGS"
    no = H.MAP(("group", H.DEV, H.PID, False))
    assert _grouped(no)["KP-1"]["outcome"] == "POLICY_MISSING"
    assert _grouped(ok, trust=TRUST)["KP-1"]["basis"]["mapping"]["status"] == "MAPPING_NOT_VERIFIED"
    other = H.MAP(("group", H.DEV, H.PID, True), tenant_id="tenant-b")
    assert _grouped(other)["KP-1"]["basis"]["mapping"]["status"] == "MAPPING_NOT_SUPPLIED"


def test_mapping_by_the_agent_itself_is_not_authorized():
    m = H.MAP({"subject_type": "agent", "subject": H.A, "policy_id": H.PID, "applies": True, "authorized_by": H.A})
    mp = _grouped(m, scope={"agents": [H.A]})["KP-1"]["basis"]["mapping"]
    assert mp["status"] == "NOT_MAPPED" and mp["excluded"].get("UNAUTHORIZED") == 1


def test_draft_never_supersedes_and_declared_supersession_resolves_same_date(bench):
    assert H.CHECKS["draft_not_in_force"](bench["results"]["draft_cannot_supersede"])[0]
    assert fin(bench, "same_date_supersession_declared")["label"] == "CURRENT"
    assert fin(bench, "conflicting_versions")["label"] == "CONFLICT"          # undeclared: still conflicting


def test_overrides_are_recorded_never_interpreted(bench):
    for n in ("override_properly_recorded", "override_revoked"):
        b3 = fin(bench, n)["cop_specific"]["questions"]["KP-3"]["basis"]
        assert all(o["effect_applied"] is False for o in b3["overrides"])
    gs = fin(bench, "override_properly_recorded")["cop_specific"]["governance_status"]
    assert gs["exceptions_granted"] == [] and gs["approvals_granted"] == []


def test_validity_boundaries_start_inclusive_end_exclusive():
    assert P._kp_validity("2026-10-10", "2026-10-29", "2026-10-29") == "EXPIRED"
    assert P._kp_validity("2026-10-29", "2026-11-10", "2026-10-29") == "VALID"
    assert P._kp_validity("2026-10-30", None, "2026-10-29") == "NOT_YET_VALID"
    assert P._kp_validity("2026-10-01", None, "2026-10-29") == "OPEN_ENDED"
    assert P._kp_validity("2026-10-01", "2026-11-10", "2026-10-29", revoked="2026-10-20") == "REVOKED"


def test_verifier_restates_mapping_and_records(bench):
    assert H.CHECKS["tampered_mapping_opposed"](bench["results"]["mapping_absent"])[0]
    assert H.CHECKS["tampered_records_opposed"](bench["results"]["override_revocation_unauthorized"])[0]
