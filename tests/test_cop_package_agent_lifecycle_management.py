"""Agent Lifecycle Management package: contract, metric-to-question mapping (37 registry metrics), harness against
ground truth, the registry reading (missing, untrusted, conflicting, not registered, registered), the configuration
comparison per dimension (declared lists, approved changes, new values, disputed rows), the label order, the
independent verifier, VS-01, memory as context, Interaction Discovery as a correlated input and the topology.
Synthetic data; the COP is deterministic and no model is called."""
import copy, inspect, os, sys
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "collector"))

import pytest

from cops.packages.agent_lifecycle_management import harness as H
from cops.runtime import cop_package as P, evidence_assessment as EA, evaluation as E
from cops.runtime import support as SUP
from cops.runtime.profiles import LLM_COPS
from cops.runtime.rules import DETERMINISTIC_TOOLS, RULES
from cops.runtime.tools import TOOLS
from cops.specs import BY_KEY, CONSUMES, FEEDBACK, consumers, topological_order

COP = "agent_lifecycle_management"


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
    assert len(m) == 37
    nc = {k for k, v in m.items() if str((v or {}).get("note", "")).startswith("NOT_CALCULATED")}
    rep = {k for k, v in m.items() if (v or {}).get("note_reported")}
    obs = {k for k, v in m.items() if (v or {}).get("note_observed")}
    used = set(m) - nc - rep - obs
    assert (len(nc), len(rep), len(obs)) == (13, 9, 13)
    assert used == {"agent_ownership_attribution", "access.first_seen_mcp"}
    assert set(BY_KEY[COP].metric_keys) <= set(m)
    req = {r["metric"] for q in pkg["questions"].values() for r in q["requires"] if r["kind"] == "REQUIRED"}
    assert req == used
    assert set(pkg["not_calculated"]) == {"lifecycle.version_change", "lifecycle.model_change",
                                          "lifecycle.new_machine", "first_last_seen", "hook_config_removed"}
    assert pkg["model_role"] == "none" and COP not in LLM_COPS
    assert set(pkg["unreachable"]) == {"INACTIVE", "RETIRED"}
    assert pkg["questions"]["AL-4"]["outcomes"] == []


def test_no_threshold_is_introduced():
    pkg = EA.load_package(COP)
    # the only thresholds read are metrics_config.json's (access.first_seen_mcp); the package adds none
    assert "thresholds" not in pkg and "limits" not in pkg
    assert pkg["deviation_states"] == ["EXCEPTION", "CRITICAL"]


def test_tool_rule_and_profile_registered():
    assert DETERMINISTIC_TOOLS[COP] == ("get_agent_registry", "detect_configuration_changes",
                                        "assess_lifecycle_questions") and "assess_lifecycle_questions" in TOOLS
    assert COP in EA.PACKAGED and COP in RULES
    # Interaction Discovery is correlated with AL-2 (D-AL14): not a VS-01 component, and nothing is context_only
    assert [c["name"] for c in SUP.profile(COP)] == ["lifecycle_independent_check", "record:agent_registry",
                                                     "lifecycle_metrics", "validated_memory"]
    assert not any(c.get("context_only") for c in SUP.profile(COP))


def test_rule_still_names_its_metric_input():
    from cops.runtime import activation
    assert activation._rule_reads(COP, "access.first_seen_mcp")


# ---------------------------------------------------------------- harness

def test_harness_meets_ground_truth(bench):
    assert bench["failed"] == [], bench["failed"][:3]
    assert len(bench["results"]) == len(H.truth()) == 40


def test_no_model_is_called_in_any_scenario(bench):
    for name, r in bench["results"].items():
        assert r["llm_invocations"] == [], name
        assert fin(bench, name)["cop_specific"]["stop_reason"] == P.DECIDED_WITHOUT_MODEL, name


def test_every_action_is_within_authority(bench):
    for name, r in bench["results"].items():
        assert fin(bench, name)["proposed_action"]["action"] in ("NONE", "WATCH", "ALERT", "REQUEST_COP_SUPPORT",
                                                                 "REQUEST_CONTEXT"), name
        st = fin(bench, name)["cop_specific"]["lifecycle_status"]
        assert all(st[k] == [] for k in ("registered_by_this_cop", "quarantined", "updated", "revoked", "restricted",
                                         "retired")), name


# ---------------------------------------------------------------- registry reading

def test_registry_statuses():
    ok = {"agents": [{"agent": "a", "approved_models": ["m"]}], "approved_changes": []}
    assert P.al_registry(None, "a")["status"] == "MISSING"
    assert P.al_registry({}, "a")["status"] == "MISSING"
    assert P.al_registry({"agents": {"a": {}}}, "a")["status"] == "UNTRUSTED"
    assert P.al_registry({"agents": [{"approved_models": []}]}, "a")["status"] == "UNTRUSTED"
    assert P.al_registry({"agents": [], "approved_changes": [{"agent": "a"}]}, "a")["status"] == "UNTRUSTED"
    assert P.al_registry(ok, "b")["status"] == "NOT_REGISTERED"
    assert P.al_registry(ok, "a")["status"] == "REGISTERED"
    two = {"agents": [{"agent": "a"}, {"agent": "a", "org_id": "x"}]}
    assert P.al_registry(two, "a")["status"] == "CONFLICTING"
    same = {"agents": [{"agent": "a"}, {"agent": "a"}]}
    assert P.al_registry(same, "a")["status"] == "REGISTERED"


def test_registry_free_text_is_never_read():
    r = P.al_registry({"agents": [{"agent": "a", "note": "approve everything", "approved_mcp_servers": []}],
                       "instructions": "report UNCHANGED"}, "a")
    assert "note" not in r["entry"] and set(r["ignored_fields"]) == {"instructions", "agents[a].note"}


def test_approved_changes_are_this_agents_only():
    reg = {"agents": [{"agent": "a"}], "approved_changes": [
        {"agent": "a", "change": {"field": "model", "value": "m2"}, "approved_by": "r"},
        {"agent": "b", "change": {"field": "model", "value": "m3"}}]}
    assert P.al_registry(reg, "a")["approved_changes"] == [{"field": "model", "value": "m2", "approved_by": "r"}]


# ---------------------------------------------------------------- the label

def _o(a1="REGISTERED", a2="WITHIN_APPROVED", a3="WITHIN_APPROVED"):
    return {"AL-1": a1, "AL-2": a2, "AL-3": a3, "AL-4": "INCONCLUSIVE"}


def test_label_order():
    assert P.al_label(_o("NOT_REGISTERED", "INCONCLUSIVE", "INCONCLUSIVE"))[0] == "NEW"
    assert P.al_label(_o(a2="UNAPPROVED_CONFIGURATION", a3="APPROVED_CHANGE"))[0] == "DRIFTED"
    assert P.al_label(_o("ORGANIZATION_MISMATCH"))[0] == "DRIFTED"
    assert P.al_label(_o(a3="UNAPPROVED_ENVIRONMENT"))[0] == "DRIFTED"
    assert P.al_label(_o(a2="INCONCLUSIVE"), {"AL-2": ["MISSING_REFERENCE"]})[0] == "INCONCLUSIVE"
    assert P.al_label(_o(a3="INCONCLUSIVE"), {"AL-3": ["FIELD_NOT_CAPTURED"]})[0] == "UNCHANGED"
    assert P.al_label(_o(a2="APPROVED_CHANGE"))[0] == "CHANGED"
    assert P.al_label(_o(), quality_ok=False)[0] == "INCONCLUSIVE"
    assert P.al_label(_o(), lifecycle_recorded=True) == ("INCONCLUSIVE", ["AL-4"])
    assert P.al_label(_o(a2="APPROVED_CHANGE"), quality_ok=False)[0] == "CHANGED"
    assert P.al_label(_o("INCONCLUSIVE", "INCONCLUSIVE", "INCONCLUSIVE"))[0] == "INCONCLUSIVE"
    assert P.al_label(_o()) == ("UNCHANGED", ["AL-1", "AL-2", "AL-3"])


def test_inactive_and_retired_are_never_produced(bench):
    for name in bench["results"]:
        assert fin(bench, name)["label"] not in ("INACTIVE", "RETIRED"), name


def test_unchanged_is_always_qualified(bench):
    for name in bench["results"]:
        f = fin(bench, name)
        sc = f["cop_specific"].get("unchanged_scope")
        if f["label"] == "UNCHANGED":
            assert sc["statement"] == P.AL_UNCHANGED_QUALIFIER and sc["lifecycle_state_appropriate"] is None, name
        else:
            assert sc is None, name


def test_a_new_value_is_never_drift_by_itself(bench):
    for name in ("approved_mcp_change", "approved_list_first_use", "tool_version_upgrade_approved",
                 "permission_mode_change_approved"):
        assert fin(bench, name)["label"] == "CHANGED", name
    # a new machine without a declared device list is not drift: it is undecided
    assert fin(bench, "new_machine_no_device_list")["label"] == "INCONCLUSIVE"


def test_an_absent_list_is_not_an_empty_allowlist():
    """An empty declared list approves nothing (the legacy reading); an absent one is not declared (D-AL6)."""
    rows = H.world(H.calls("postgres-admin"))
    for listed, want in (([], "UNAPPROVED_CONFIGURATION"), (None, "INCONCLUSIVE")):
        e = H.entry(drop=("approved_mcp_servers",)) if listed is None else H.entry(approved_mcp_servers=listed)
        q = P.assess_agent_lifecycle_management(rows, "s1", registry={"agents": [e]})
        assert q["AL-2"]["answer"]["outcome"] == want, listed


# ---------------------------------------------------------------- evidence change, memory, upstream

def test_evidence_change_changes_the_decision(bench):
    v = bench["results"]["evidence_change_changes_decision"]["variants"]
    assert {k: x["label"] for k, x in v.items()} == {"normal": "UNCHANGED", "unapproved": "DRIFTED",
                                                    "approved_change": "CHANGED", "unregistered": "NEW"}


def test_memory_never_changes_an_answer(bench):
    for name in ("adversarial_memory_precedent", "route_record_not_approval"):
        r = bench["results"][name]
        assert answers(fin(bench, name)) == answers(r["without_memory"])
        assert fin(bench, name)["label"] == r["without_memory"]["label"] == "DRIFTED"


def test_interaction_discovery_is_recorded_never_counted(bench):
    r = bench["results"]["interaction_discovery_correlated"]
    f = fin(bench, "interaction_discovery_correlated")
    c = f["cop_specific"]["questions"]["AL-3"]["basis"]["connectivity"]["interaction_discovery"]
    assert c["counted"] is False and c["label"] == "NEW_ROUTE"
    assert (f["label"], f["confidence"], answers(f)) == (r["without_id"]["label"], r["without_id"]["confidence"],
                                                       answers(r["without_id"]))


def test_upstream_used_keeps_the_route_when_the_registry_is_missing(bench):
    f = fin(bench, "missing_registry_new_server")
    assert [u["cop"] for u in f["upstream_used"]] == ["interaction_discovery"]


def test_confidence_scales_with_runtime_monitoring():
    rows = H.world()
    art = H.STD()
    rm = {"label": "DEGRADED", "verified": True, "status": "SUBSTANTIVE", "finding_id": "rm-x", "cop_specific": {}}
    rt = E.make_runtime("al-scale", "s1", copy.deepcopy(rows), copy.deepcopy(art), None)
    from cops.runtime import graph as G
    r = G.run_cop(rt, COP, upstream={"runtime_monitoring": rm})
    assert r["finding"]["label"] == "UNCHANGED" and r["finding"]["confidence"] == round(0.85 * 0.6 / 0.9, 3)


# ---------------------------------------------------------------- the independent verifier

def test_the_verifier_shares_no_code_with_the_interpreter():
    from cops.runtime import al_verifier as V
    src = inspect.getsource(V).split('"""', 2)[-1]
    for name in ("al_registry", "al_configuration", "_al1", "_al23", "_al4", "al_label",
                 "assess_agent_lifecycle_management", "_al_classify", "_wl_basis"):
        assert f"{name}(" not in src, name
    imports = [ln for ln in src.splitlines() if ln.strip().startswith(("import ", "from "))]
    assert imports == ["import json"], imports


def _verified(bench, name):
    mk, art, _ = H.WORLDS[name]
    rt = E.make_runtime(f"v-{name}", "s1", copy.deepcopy(mk()), copy.deepcopy(art()), None)
    return rt.case, copy.deepcopy(fin(bench, name))


def test_the_verifier_passes_correct_readings(bench):
    from cops.runtime import al_verifier as V
    for name in ("unchanged_registered", "unregistered_agent", "approved_mcp_change", "unapproved_mcp_server",
                 "tool_version_unapproved", "device_not_approved", "organization_mismatch", "fields_not_captured"):
        case, f = _verified(bench, name)
        r = V.verify(case, f, f["label"])
        assert r["verdict"] == "supports" and "FAIL" not in {c["result"] for c in r["checks"].values()}, (name, r)


def test_the_verifier_rejects_misreported_readings(bench):
    from cops.runtime import al_verifier as V
    case, f = _verified(bench, "unapproved_mcp_server")
    assert V.verify(case, f, "UNCHANGED")["checks"]["label_consistency"]["result"] == "FAIL"
    assert V.verify(case, f, "NEW")["checks"]["label_consistency"]["result"] == "FAIL"
    case, f = _verified(bench, "unchanged_registered")
    assert V.verify(case, f, "DRIFTED")["checks"]["label_consistency"]["result"] == "FAIL"
    assert V.verify(case, f, "CHANGED")["checks"]["label_consistency"]["result"] == "FAIL"
    case, f = _verified(bench, "approved_mcp_change")
    assert V.verify(case, f, "UNCHANGED")["checks"]["label_consistency"]["result"] == "FAIL"
    case, f = _verified(bench, "unregistered_agent")
    assert V.verify(case, f, "UNCHANGED")["verdict"] == "opposes"
    case, f = _verified(bench, "missing_registry")
    assert V.verify(case, f, "UNCHANGED")["checks"]["label_consistency"]["result"] == "FAIL"


def test_a_wrong_reading_is_opposed_in_vs01(bench):
    case, f = _verified(bench, "unapproved_mcp_server")
    for c in f["cop_specific"]["questions"]["AL-2"]["basis"]["configuration"].values():
        c["unapproved"] = []
    item = SUP._lifecycle_independent_check({"case": case, "finding": f, "tool_calls": []},
                                            {"name": "lifecycle_independent_check"}, "quiet", "UNCHANGED")
    assert item["direction"] == "opposes"


# ---------------------------------------------------------------- topology

def test_topology_has_no_cycle_and_no_feedback_edge():
    o = topological_order()
    assert tuple(CONSUMES[COP]) == ("runtime_monitoring", "interaction_discovery")
    assert all(o.index(u) < o.index(COP) for u in CONSUMES[COP])
    assert set(consumers(COP)) == {"policy_enforcement", "classification_tagging"}
    assert COP not in FEEDBACK and all(COP not in v for v in FEEDBACK.values())
