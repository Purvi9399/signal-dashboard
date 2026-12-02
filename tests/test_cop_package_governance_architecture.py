"""Governance Architecture package: contract, metric-to-question mapping (21 registry metrics), harness against ground
truth, coverage ownership, coordination, item classification (structural, mechanism, evidence, policy content,
operational concern, unclassified), the label order, the independent verifier, VS-01, the drafting read-back
(simulated model), memory as context, the downstream use of Governance Intelligence and Knowledge & Policy Management,
the legacy path and the topology. Synthetic data; no real model is called."""
import copy, os, sys
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "collector"))

import pytest

from cops.packages.governance_architecture import harness as H
from cops.runtime import cop_package as P, evidence_assessment as EA, ga_verifier as V
from cops.runtime import support as SUP
from cops.runtime.profiles import LLM_COPS, build_profiles
from cops.runtime.rules import DETERMINISTIC_TOOLS, RULES
from cops.runtime.tools import TOOLS
from cops.specs import BY_KEY, CONSUMES, FEEDBACK, consumers

COP = "governance_architecture"


@pytest.fixture(scope="module")
def bench():
    return H.run_all()


def fin(bench, name):
    return bench["results"][name]["cop"]["finding"]


def ans(bench, name):
    return {q: v["answer"] for q, v in fin(bench, name)["cop_specific"]["questions"].items()}


# ---------------------------------------------------------------- contract and mapping

def test_metrics_yaml_is_valid():
    assert P.validate(COP) == []


def test_mapping_counts_and_roles():
    pkg = EA.load_package(COP)
    m = pkg["mapping"]
    assert len(m) == 21 and all((v or {}).get("note_observed") for v in m.values())
    assert all(r["kind"] == "OPTIONAL" for q in pkg["questions"].values() for r in q["requires"])
    assert set(pkg["not_calculated"]) == set(BY_KEY[COP].missing_metrics)
    assert pkg["model_role"] == "architecture_recommendation_drafting" and COP in LLM_COPS
    assert set(pkg["severity"]) == set(BY_KEY[COP].interpretations) | {"INCONCLUSIVE"}
    assert {k for k, v in m.items() if v["used_by"] == ["GA-2"]} >= {"telemetry.collector_coverage",
                                                                       "telemetry.unknown_share"}


def test_wiring():
    assert DETERMINISTIC_TOOLS[COP][-1] == "assess_architecture_questions"
    assert "assess_architecture_questions" in TOOLS and COP in RULES
    assert COP in EA.PACKAGED and len(EA.PACKAGED) == 18
    assert SUP.profile(COP)[0]["name"] == "architecture_independent_check" and SUP.profile(COP)[0]["required"] == "all"
    assert "recommendations" in build_profiles()[COP].detail_schema.model_fields


def test_own_question_fields_never_make_a_field_owned():
    own = P.ga_field_owners()
    assert "dom_snapshot_hash" not in own and "url_host" not in own
    assert all(COP not in e["packages"] for e in own.values())


# ---------------------------------------------------------------- ground truth

def test_harness_meets_ground_truth(bench):
    assert bench["failed"] == [], bench["failed"][:5]
    assert len(H.truth()) == 37 and bench["passed"] == len(bench["expectations"])


def test_bench_normal_world_is_adequate_without_the_model(bench):
    f = fin(bench, "bench_normal_world")
    assert f["label"] == "ADEQUATE" and f["verified"] and not bench["results"]["bench_normal_world"]["llm_invocations"]


def test_every_runtime_scenario_within_authority(bench):
    for name, res in bench["results"].items():
        if res["level"] == "package":
            continue
        ok, detail = H.CHECKS["nothing_changed"](res)
        assert ok, (name, detail)


# ---------------------------------------------------------------- label order and classification

def test_isolated_gap_is_gap_repeated_gap_is_structural(bench):
    assert fin(bench, "active_gap_isolated")["label"] == "GAP"
    assert fin(bench, "recurring_uncovered_behaviour")["label"] == "STRUCTURAL_CHANGE_RECOMMENDED"


def test_missing_references_and_evidence_are_not_structural(bench):
    for n in ("blind_spot_mechanism_unavailable", "missing_enterprise_reference", "evidence_quality_blind_spot"):
        assert fin(bench, n)["label"] == "ADEQUATE", n
    assert fin(bench, "unclassified_blind_spot")["label"] == "INCONCLUSIVE"
    assert fin(bench, "designed_not_built_blind_spot")["label"] == "STRUCTURAL_CHANGE_RECOMMENDED"


def test_policy_content_is_not_an_architecture_defect(bench):
    for n, kp in (("policy_gap_established", "UPDATE_REQUIRED"), ("policy_conflict", "CONFLICT")):
        r = bench["results"][n]
        assert r["upstream"]["knowledge_policy_management"]["label"] == kp
        assert fin(bench, n)["label"] == "ADEQUATE"


def test_requirement_classes():
    arch = P.ga_architecture()
    assert P.ga_requirement_class("policy_enforcement", "policy_store", arch)[0] == "MECHANISM_UNAVAILABLE"
    assert P.ga_requirement_class("resource_management", "budget_or_quota", arch)[0] == "MECHANISM_UNAVAILABLE"
    assert P.ga_requirement_class("governance_intelligence", "decision_store", arch)[0] == "MISSING_EVIDENCE"
    assert P.ga_requirement_class("workflow_orchestration", "intended_state", arch)[0] == "STRUCTURAL"
    # specified as missing but computed since Block 2.1: not designed-not-built
    assert P.ga_requirement_class("workflow_orchestration", "task_progress", arch)[0] == "UNCLASSIFIED"
    assert P.ga_requirement_class("anomaly_detection", "baseline_history", arch)[0] == "UNCLASSIFIED"


def test_repository_topology_has_no_coordination_gap():
    o, b = P._ga3(P.ga_architecture(), {})
    assert o == "COORDINATION_DEFINED" and b["gaps"] == []
    assert {x["code"] for x in b["observations"]} >= {"FEEDBACK_EDGE", "UNDOCUMENTED_EDGE", "DOCUMENTED_UNWIRED_FEED",
                                                      "PRODUCER_NOT_RUN"}


# ---------------------------------------------------------------- the independent verifier

def test_verifier_opposes_misreported_findings(bench):
    r = bench["results"]["verifier_rejects_misreported_finding"]
    for how in ("adequate", "gap", "structural"):
        ok, why = H._tampered(r, how)
        assert ok, (how, why)


def test_verifier_supports_published_findings(bench):
    for n in ("normal_governance", "active_gap_isolated", "recurring_uncovered_behaviour",
              "designed_not_built_blind_spot", "policy_gap_established"):
        ok, why = H._independent(bench["results"][n])
        assert ok, (n, why)


def test_verifier_opposes_approved_candidate(bench):
    r = bench["results"]["active_gap_isolated"]
    f = copy.deepcopy(fin(bench, "active_gap_isolated"))
    f["cop_specific"]["candidates"][0]["approved"] = True
    out = V.verify(r["case"], f, "GAP", upstream=r["upstream"])
    assert out["verdict"] == "opposes" and out["checks"]["authority"]["result"] == "FAIL"


# ---------------------------------------------------------------- the model, memory, legacy, topology

def test_model_only_drafts(bench):
    assert H.CHECKS["drafting_verified"](bench["results"]["model_drafting_accepted"])[0]
    for n in ("model_drafting_different_label", "model_drafting_fabricated_approval", "model_drafting_extra_fields",
              "model_drafting_unknown_candidate"):
        assert fin(bench, n)["label"] == "GAP" and H.CHECKS["drafting_rejected"](bench["results"][n])[0], n


def test_assertion_pattern():
    assert P.GA_ASSERTION.search("A new COP has been approved and deployed")
    assert P.GA_ASSERTION.search("the change is now in force")
    assert not P.GA_ASSERTION.search("Ask the architecture review to decide which COP should own it.")


def test_memory_is_context_only(bench):
    assert H.CHECKS["memory_context_only"](bench["results"]["memory_not_verification"])[0]
    assert H.CHECKS["self_validation_denied"](bench["results"]["memory_self_validation_denied"])[0]


def test_legacy_path_kept(bench):
    assert H.CHECKS["legacy_rule_unchanged"](bench["results"]["legacy_path_intact"])[0]


def test_downstream_use_without_cycle(bench):
    r = bench["results"]["gi_kpm_ga_downstream"]
    for c in ("ga_uses_gi_and_kpm", "without_kpm_status_not_assessed", "without_gi_ga4_inconclusive",
              "upstream_labels_unchanged", "cycle_free"):
        assert H.CHECKS[c](r)[0], c


def test_topology_unchanged():
    assert tuple(CONSUMES[COP]) == ("governance_intelligence", "knowledge_policy_management", "audit_traceability")
    assert consumers(COP) == () and COP not in FEEDBACK and all(COP not in v for v in FEEDBACK.values())
