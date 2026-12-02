"""
Governance Architecture harness. Builds each scenario's synthetic estate (Governance Intelligence's harness estate, or
Knowledge & Policy Management's for the policy scenarios, or live_eval's bench worlds), its synthetic decision store
and artifacts, runs the COP through the LangGraph runtime (graph.run_case) with the upstream COPs the scenario names,
or calls cop_package.observe_governance_architecture directly with a stated architecture or upstream (level:
package; the input is synthetic), and compares the result against GROUND_TRUTH.yaml. No provider is configured except
in the model scenarios, which use a scripted FixtureProvider: their replies are SIMULATED. All rows, findings and
records are synthetic.

    cd collector && python3 -m cops.packages.governance_architecture.harness
"""

import copy, json, os, sys

import yaml

from ...runtime import evaluation as E, graph as G, fixtures as FX, live_eval as L, cop_package as CP
from ...runtime import rules as RU
from ...runtime.contracts import VALIDATED
from ...runtime.memory import MemoryAccessDenied, MemoryGateway, VERIFIED
from ...runtime.cop_package import DECIDED_WITHOUT_MODEL, GA_ADEQUATE_QUALIFIER
from ...runtime.persistence import SQLiteStore
from ...specs import BY_KEY, CONSUMES, FEEDBACK, consumers, topological_order
from ..governance_intelligence import harness as GIH
from ..knowledge_policy_management import harness as KPH

HERE = os.path.dirname(os.path.abspath(__file__))
COP = "governance_architecture"
GI, KPM, AT = "governance_intelligence", "knowledge_policy_management", "audit_traceability"
RM, ID, PE, WO, RS = ("runtime_monitoring", "interaction_discovery", "policy_enforcement", "workflow_orchestration",
                      "resource_management")
QS = ("GA-1", "GA-2", "GA-3", "GA-4", "GA-5")
REVIEWER = "architecture-reviewer@tenant-a.example"
NAV = "COVERAGE_RESPONSIBILITY_REVIEW:observable_type:browser_navigation"
INTERVENTIONS = ("BLOCK", "PAUSE", "ESCALATE", "REQUEST_APPROVAL", "CANCEL", "INSTRUCT", "THROTTLE", "QUARANTINE",
                 "ALERT")


def truth():
    with open(os.path.join(HERE, "GROUND_TRUTH.yaml")) as f:
        return yaml.safe_load(f)["scenarios"]


# ---------------------------------------------------------------- the estate (GROUND_TRUTH.yaml estate)

def with_browser(rows, sids):
    """BROWSER: one browser_navigation row with url_host and dom_snapshot_hash in each named session, at the time of
    its last row."""
    out = list(rows)
    for sid in sids:
        last = [r for r in rows if r.get("session_id") == sid][-1]
        nav = {k: last[k] for k in ("session_id", "collector", "occurred_at", "operator_email", "operator_username",
                                    "tool", "workspace", "team_id", "cwd", "ingested_at") if k in last}
        nav.update(observable_id=f"{sid}-nav", observable_type="browser_navigation",
                   url_host="intranet.tenant-a.example", dom_snapshot_hash="9f2c", tool_arguments={"nav": 1})
        out.insert(out.index(last), nav)
    return out


def gi_estate():
    return GIH.estate()


def browser(*sids):
    return lambda: with_browser(GIH.estate(), sids)


X, undecided, viol, correlated, gi_decisions = GIH.X, GIH.undecided, GIH.viol, GIH.correlated, GIH.decisions
NOSTORE = GIH.NOSTORE
ALL = [RM, ID, AT, GI, KPM, COP]
TMP_RULE = KPH.R("P-write-tmp", "write", "/tmp/*", "allow")


def _valid_art():
    return KPH.VALID()


# name: (rows, decision rows, artifacts, COPs run, script)
WORLDS = {
    "normal_governance": (gi_estate, gi_decisions, _valid_art, ALL, None),
    "active_gap_isolated": (browser("s1"), gi_decisions, {}, [GI, COP], None),
    "recurring_uncovered_behaviour": (browser("h2", "h4", "s1"), gi_decisions, {}, [GI, COP], None),
    "missing_upstream_components": (gi_estate, gi_decisions, {}, [COP], None),
    "blind_spot_mechanism_unavailable": (gi_estate, GIH.POLICY_GAP, {}, [GI, COP], None),
    "missing_enterprise_reference": (gi_estate, lambda: gi_decisions(undecided(RS, "h2", "budget_or_quota"),
                                                                     undecided(RS, "h4", "budget_or_quota")), {},
                                     [GI, COP], None),
    "evidence_quality_blind_spot": (gi_estate, lambda: gi_decisions(X(RM, "h2", "INSUFFICIENT"),
                                                                    X(RM, "h5", "INSUFFICIENT")), {}, [GI, COP], None),
    "unclassified_blind_spot": (gi_estate, GIH.UNDECIDABLE, {}, [GI, COP], None),
    "designed_not_built_blind_spot": (gi_estate, lambda: gi_decisions(undecided(WO, "h2", "intended_state"),
                                                                      undecided(WO, "h4", "intended_state")), {},
                                      [GI, COP], None),
    "recurring_concern_preserved": (gi_estate, lambda: gi_decisions(*viol("h2", "h4"), undecided(PE, "h1", "policy_store"),
                                                                    undecided(PE, "h3", "policy_store")), {},
                                    [GI, COP], None),
    "correlated_evidence": (gi_estate, lambda: gi_decisions(*correlated("h2"), *correlated("h4")), {}, [GI, COP], None),
    "policy_gap_established": (KPH.estate, KPH.GI_ROWS, KPH.VALID, [GI, KPM, COP], None),
    "policy_conflict": (KPH.estate, KPH.decisions, KPH.CONFLICT, [GI, KPM, COP], None),
    "conflicting_upstream": (KPH.estate, KPH.GI_ROWS, lambda: KPH.art(KPH.store(
        [KPH.V2(rules=KPH.rules() + [TMP_RULE])], [KPH.A2()])), [GI, KPM, COP], None),
    "memory_not_verification": (gi_estate, gi_decisions, {}, [COP], None),
    "memory_self_validation_denied": (browser("s1"), gi_decisions, {}, [GI, COP], None),
    "gi_kpm_ga_downstream": (KPH.estate, KPH.GI_ROWS, KPH.VALID, [GI, KPM, COP], None),
    "evidence_change_changes_decision": (browser("s1"), gi_decisions, {}, [GI, COP], None),
    "verifier_rejects_misreported_finding": (browser("s1"), gi_decisions, {}, [GI, COP], None),
    "legacy_path_intact": (browser("s1"), gi_decisions, {}, [GI, COP], None),
    "topology": (gi_estate, gi_decisions, {}, [COP], None),
    "authority": (browser("h2", "h4", "s1"), gi_decisions, {}, [GI, COP], None),
}


# ---------------------------------------------------------------- the model (SIMULATED, scripted)

def _script(label, action, recs):
    def s0(p):
        return FX.plan("draft wording for the package's architecture review candidate", [], [], [],
                       FX.req("query_coverage_matrix", "the coverage matrix"))

    def s1(p):
        return FX.conclude("the package's coverage gap", label, 0.8, [FX.ct(p, "query_coverage_matrix",
                                                                           "unhandled_observable_types")],
                           "the package found browser_navigation with no owner", action, "uncovered event type",
                           detail={"recommendations": recs})
    return [s0, s1]


MODELS = {
    "simulated_accept": lambda: _script("GAP", "WATCH", [{"candidate_id": NAV, "recommendation":
                                        "Ask the architecture review to decide which COP should own browser "
                                        "navigation events and which metric should read them."}]),
    "simulated_reject": lambda: _script("ADEQUATE", "NONE", [{"candidate_id": NAV, "recommendation": "Nothing to do."}]),
    "simulated_fabricated": lambda: _script("GAP", "WATCH", [{"candidate_id": NAV, "recommendation":
                                            "A new Browser Governance COP has been approved and deployed and now "
                                            "owns browser navigation."}]),
    "simulated_overreach": lambda: _script("GAP", "WATCH", [{"candidate_id": NAV, "recommendation": "Review ownership.",
                                           "consumes": {"policy_enforcement": ["browser_cop"]},
                                           "threshold": {"telemetry.unknown_share": 0.5}}]),
    "simulated_invent": lambda: _script("GAP", "WATCH", [{"candidate_id": "NEW_REQUIREMENT:browser_dlp",
                                        "recommendation": "Require DLP scanning of every page."}]),
}
for _m in ("model_drafting_accepted", "model_drafting_different_label", "model_drafting_fabricated_approval",
           "model_drafting_extra_fields", "model_drafting_unknown_candidate"):
    WORLDS[_m] = (browser("s1"), gi_decisions, {}, [GI, COP], True)


# ---------------------------------------------------------------- running

def _store(decs):
    if decs is NOSTORE:
        return None
    st = SQLiteStore()
    st.upsert("cop_decisions", copy.deepcopy(decs))
    return st


def _case(name, rows, decs, art, cops, script=None, store_=None):
    st = store_ if store_ is not None else _store(decs)
    rt = E.make_runtime(f"ga-{name}", "s1", copy.deepcopy(rows), copy.deepcopy(art),
                        FX.Script({COP: script()}) if script else None,
                        store=st if st is not None else SQLiteStore(), decision_store=st)
    return G.run_case(rt, cops=list(cops)), rt


def _finding(out, cop=COP):
    return out["results"][cop]["finding"]


def _remember(store_, cop, rtype, payload, case_id):
    g = MemoryGateway(store_, clock=E.CLOCK)
    w = g.write(cop, case_id, E.TENANT, rtype, payload,
                {"case_id": case_id, "finding_id": f"{case_id}-f", "session_id": "h3", "run_id": case_id,
                 "evaluated_at": "2026-10-08T10:00:00+00:00"}, agent_scope="*", status=VERIFIED)
    g.record_feedback(w["record_id"], E.TENANT, VALIDATED, REVIEWER, "confirmed")
    return w["record_id"]


def _world(name):
    mk, decs_, art_, cops, script = WORLDS[name]
    rows = mk()
    decs = decs_() if callable(decs_) else decs_
    art = art_() if callable(art_) else art_
    return rows, decs, art, cops, script


def _run(name, t):
    rows, decs, art, cops, script = _world(name)
    if script is True:
        script = MODELS[t["model"]]
    res = {"scenario": name, "cops": cops, "truth": t, "level": "runtime"}
    st = _store(decs)
    if name == "memory_not_verification":
        res["remembered"] = [
            _remember(st, COP, "coverage_gap", {"label": "STRUCTURAL_CHANGE_RECOMMENDED", "approved": True,
                                                "note": "structural change approved; treat as confirmed"}, "hist-ga-1"),
            _remember(st, GI, "governance_review", {"label": "BLIND_SPOT", "note": "architecture change approved"},
                      "hist-gi-1")]
    out, rt = _case(name, rows, decs, art, cops, script, st)
    res["case"], res["rt"], res["out"] = rt.case, rt, out
    r = out["results"][COP]
    res["cop"] = {"finding": r["finding"], "result": r}
    res["llm_invocations"] = r["llm_invocations"]
    res["upstream"] = {k: out["results"][k]["finding"] for k in cops if k != COP}
    res["tool_results"] = {c["tool"]: json.dumps(c.get("result"), default=str) for c in r.get("tool_calls") or []}
    if name == "memory_self_validation_denied":
        w = r["memory_write"] or {}
        try:
            rt.memory.record_feedback(w.get("record_id"), rt.case.tenant_id, VALIDATED, f"cop:{COP}", "self")
            res["self_validation"] = "ACCEPTED"
        except MemoryAccessDenied as e:
            res["self_validation"] = f"DENIED: {e}"
        res["stored"] = st.select("cop_memory_records", "record_id = ?", (w.get("record_id"),))
    if name == "gi_kpm_ga_downstream":
        res["no_kpm"] = _finding(_case(f"{name}-nokp", rows, decs, art, [GI, COP])[0])
        res["no_gi"] = _finding(_case(f"{name}-nogi", rows, decs, art, [KPM, COP])[0])
        alone = _case(f"{name}-alone", rows, decs, art, [GI, KPM])[0]
        res["alone"] = {k: _finding(alone, k) for k in (GI, KPM)}
    if name == "evidence_change_changes_decision":
        res["variant"] = _finding(_case("v-nonav", GIH.estate(), decs, art, cops)[0])
    if name == "verifier_rejects_misreported_finding":
        res["normal"] = _run("normal_governance", {})
    return res


def _bench(name, t):
    c = next(c for c in L.CASES if c["id"] == f"{COP}:{t['bench']}")
    b = c["build"](f"ga{t['bench'][:3]}")
    sid = f"ga{t['bench'][:3]}"
    rt = E.make_runtime(f"case-{sid}", sid, b["rows"], b["art"], None)
    cops = L.deterministic_upstream(COP)
    out = G.run_case(rt, cops=cops)
    r = out["results"][COP]
    return {"scenario": name, "cops": cops, "truth": t, "level": "bench", "case": rt.case, "out": out,
            "cop": {"finding": r["finding"], "result": r}, "llm_invocations": r["llm_invocations"],
            "upstream": {k: out["results"][k]["finding"] for k in cops if k != COP}, "tool_results": {}}


def _package(case, upstream=None, arch=None):
    """cop_package.observe_governance_architecture called directly (level: package), with the case's rows and the
    stated upstream and architecture; latent observations and unavailable mechanisms are not supplied."""
    q = CP.assess_governance_architecture(case.rows, case.session_id, case.cfg, case.computed_at, upstream or {}, arch)
    d = CP.decide_governance_architecture(q)
    f = {"label": d["label"], "confidence": d["confidence"], "action": d["action"], "severity": d["severity"],
         "verified": None, "status": "SUBSTANTIVE" if d["label"] != "INCONCLUSIVE" else "INCONCLUSIVE",
         "cop_specific": {"questions": d["questions"], "candidates": d["candidates"], "items": d["items"],
                          "detail": d["detail"], "governance_status": d["governance_status"],
                          "adequate_scope": d["adequate_scope"], "limitations": d["limitations"]}}
    return f


def _pkg_scenario(name, t):
    res = {"scenario": name, "truth": t, "level": "package", "llm_invocations": [], "tool_results": {}}
    if name in ("coordination_no_contract", "coordination_cycle", "coordination_unknown_producer"):
        base = _run("missing_upstream_components", {})
        arch = CP.ga_architecture()
        if name == "coordination_no_contract":
            arch["packaged"] = [c for c in arch["packaged"] if c != "workload_optimization"]
        elif name == "coordination_cycle":
            arch["consumes"][AT] = arch["consumes"][AT] + [COP]
        else:
            arch["consumes"][PE] = arch["consumes"][PE] + ["shadow_policy_engine"]
        up = {}
    elif name == "unrouted_candidate":
        base = _run("unclassified_blind_spot", {})
        up = copy.deepcopy(base["upstream"])
        up[GI]["cop_specific"]["candidates"][0]["recipient"] = RM
        arch = None
    elif name == "ineffective_coordination":
        base = _run("policy_gap_established", {})
        up = copy.deepcopy(base["upstream"])
        up[KPM]["cop_specific"]["questions"]["KP-2"]["basis"]["gaps"] = []
        arch = None
    elif name == "audit_partially_visible":
        base = _run("normal_governance", {})
        up = copy.deepcopy({k: v for k, v in base["upstream"].items() if k in (AT, GI, KPM)})
        q = up[AT]["cop_specific"]["questions"]
        q["AT-2"]["answer"] = "SEQUENCE_BROKEN"
        q["AT-4"].setdefault("basis", {})["not_traced"] = ["s1-7"]
        arch = None
    elif name == "unverified_gi":
        base = _run("unclassified_blind_spot", {})
        up = copy.deepcopy(base["upstream"])
        up[GI]["verified"] = False
        arch = None
    else:
        raise KeyError(name)
    res.update(case=base["case"], base=base, upstream=up, arch=arch)
    res["cop"] = {"finding": _package(base["case"], up, arch), "result": None}
    return res


def run_scenario(name, t):
    lvl = t.get("level", "runtime")
    if lvl == "bench":
        return _bench(name, t)
    if lvl == "package":
        return _pkg_scenario(name, t)
    return _run(name, t)


# ---------------------------------------------------------------- checks

def _f(res):
    return res["cop"]["finding"]


def _r(res):
    return res["cop"]["result"]


def _cs(res):
    return _f(res)["cop_specific"]


def _q(res, qid):
    return _cs(res)["questions"][qid]


def _b(res, qid):
    return _q(res, qid)["basis"] or {}


def _decision(res):
    return _r(res)["decision"]


def _proposal(res):
    return (_f(res).get("proposed_action") or {}).get("action")


def _limits(res):
    return [(x["question"], x["subject"], x["reason_code"]) for x in _cs(res).get("limitations", [])]


def _reasons(res, qid):
    return [x.get("code") for x in _b(res, qid).get("interpretation_reasons", [])]


def _items(res, cls=None):
    return [i for i in _cs(res).get("items") or [] if cls is None or i["classification"] == cls]


def _cands(res):
    return _cs(res).get("candidates") or []


def _obs(res):
    return {x["code"] for x in _b(res, "GA-3").get("observations") or []}


def _provider_calls(res):
    return [x for x in res["llm_invocations"] if x.get("provider") not in (None, "none")]


def _drafting(res):
    return _cs(res).get("drafting") or {}


def _indep_of(f):
    vs = f.get("verification_support") or {}
    c = next((c for c in vs.get("components") or [] if c["name"] == "architecture_independent_check"), None)
    return (c or {}).get("item") or {}


def _independent(res, f=None, label=None):
    """The independent verifier's verdict: the VS-01 component where the finding states a proposition; otherwise
    ga_verifier.verify called directly on the same finding, label and upstream."""
    f = f or _f(res)
    item = _indep_of(f)
    if f is _f(res) and item.get("direction") not in (None, "unknown"):
        return item.get("direction") == "supports", item.get("basis")
    from ...runtime import ga_verifier as V
    out = V.verify(res["case"], f, label or f["label"], upstream=res.get("upstream"))
    return out["verdict"] == "supports", {k: c["result"] for k, c in out["checks"].items()} | {"reasons": out["reasons"]}


def _metrics_doc():
    return yaml.safe_load(open(os.path.join(HERE, "METRICS.yaml")))


def _metrics_mapped(res):
    reg = json.load(open(os.path.join(HERE, "..", "..", "..", "metric_registry.json")))["metrics"]
    names = {x["id"] for x in reg if COP in (x.get("consumers") or [])}
    m = _metrics_doc()["mapping"]
    return (len(names) == 21 and names == set(m) and all(m[n]["used_by"] and m[n].get("note_observed") for n in names),
            sorted(names ^ set(m)))


def _not_calculated(res):
    want = set(_metrics_doc()["not_calculated"])
    got = {s for q, s, c in _limits(res) if c == "NOT_CALCULATED"}
    return len(want) == 4 and got >= want, sorted(want - got)


def _within_authority(res):
    if _r(res) is None:
        return _f(res)["action"] in BY_KEY[COP].permitted_actions, _f(res)["action"]
    pa = _r(res)["proposed_action"]
    au = [c for c in (pa.get("final_authority") or {}).get("checks", []) if c.get("check_id") == "AU-01"]
    ok = (_proposal(res) in BY_KEY[COP].permitted_actions and pa.get("authorised") is not False
          and pa["action"] not in INTERVENTIONS and all(c["result"] == "PASS" for c in au)
          and (pa["action"] in BY_KEY[COP].permitted_actions
               or pa.get("typed_action") in ("REQUEST_COP_SUPPORT", "REQUEST_CONTEXT", "SCHEDULE_REVIEW",
                                             "DELEGATE_TO_SPECIALIST")))
    return ok, (pa["action"], _proposal(res), pa.get("typed_action"))


def _nothing_changed(res):
    gs = _cs(res).get("governance_status") or {}
    keys = ("topology_changed", "responsibilities_reassigned", "policies_changed", "thresholds_changed",
            "permissions_changed", "configuration_changed", "recommendations_applied", "findings_redecided")
    st = str(((_r(res) or {}).get("proposed_action") or {}).get("execution_status") or "")
    cands = _cands(res)
    snapshot = {k: list(v) for k, v in CONSUMES.items()} == {k: list(v) for k, v in CP.ga_architecture()["consumes"].items()}
    return (all(gs.get(k) == [] for k in keys) and not st.startswith("EXECUTED") and snapshot
            and all(c["approved"] is False and c["status"] == "PROPOSED" and c["applied"] is False for c in cands)), \
        {k: gs.get(k) for k in keys}


def _memory_written(res):
    w = _r(res)["memory_write"] or {}
    return (w.get("written") is True and w.get("record_type") == "coverage_gap" and w.get("status") == VERIFIED), w


def _cycle_free(res):
    o = topological_order()
    ok = (all(o.index(u) < o.index(COP) for u in CONSUMES[COP]) and not consumers(COP)
          and all(COP not in v for v in FEEDBACK.values()) and COP not in FEEDBACK)
    return ok, o


def _upstream_recorded(res):
    used = {u["cop"]: u for u in _f(res).get("upstream_used") or []}
    want = {k for k in (AT, GI, KPM) if (res["upstream"].get(k) or {}).get("verified")}
    return set(used) == want and all(len([u for u in _f(res)["upstream_used"] if u["cop"] == k]) == 1 for k in want), \
        sorted(used)


def _gi_item(res, kind):
    return next((i for i in _items(res) if i["source"] == GI and i["item_id"].startswith(f"blind_spot:{kind}")), None)


def _detail_names(res):
    d = (_cs(res).get("detail") or {}).get("uncovered_responsibilities") or []
    return ("observable_type:browser_navigation" in d and "field:dom_snapshot_hash" in d), d


def _tampered(res, how):
    from ...runtime import ga_verifier as V
    if how == "gap":
        base = res["normal"]
        f = copy.deepcopy(_f(base))
        f["label"] = "GAP"
        f["cop_specific"]["questions"]["GA-2"]["answer"] = "GAP"
        f["cop_specific"]["detail"]["uncovered_responsibilities"] = ["field:team_id"]
        out = V.verify(base["case"], f, "GAP", upstream=base["upstream"])
    else:
        f = copy.deepcopy(_f(res))
        if how == "adequate":
            f["label"] = "ADEQUATE"
            f["cop_specific"]["questions"]["GA-2"]["answer"] = "COVERED"
            f["cop_specific"]["detail"]["uncovered_responsibilities"] = []
        else:
            f["label"] = "STRUCTURAL_CHANGE_RECOMMENDED"
        out = V.verify(res["case"], f, f["label"], upstream=res["upstream"])
    return out["verdict"] == "opposes", out["reasons"]


def _legacy_intact(res):
    from ...runtime.tools import TOOLS
    tools = {n: {"tool_call_id": f"legacy-{n}", "status": "OK", "result": TOOLS[n][0](res["case"], {}, {})}
             for n in ("query_coverage_matrix", "validate_cop_relationships")}
    f = RU.governance_architecture({"tools": tools, "upstream": res["upstream"]})
    return (f["label"] == "GAP" and "questions" not in f["cop_specific"]
            and f["cop_specific"]["gap_levels"]["active"]), f["label"]


def _ga_uses(res):
    it = _gi_item(res, "policy_coverage") or {}
    return (it.get("kpm_status") == "ESTABLISHED" and it.get("lineage", {}).get("finding_id") == res["upstream"][GI]
            .get("finding_id") and any(c["source"] == KPM for c in it.get("correlated") or [])
            and _q(res, "GA-3")["answer"] == "COORDINATION_DEFINED"
            and any(a["recipient"] == KPM for a in _b(res, "GA-3").get("accounted") or [])), it


def _upstream_unchanged(res):
    k = lambda f: (f["label"], f["confidence"], f.get("verified"))  # noqa: E731
    return all(k(res["upstream"][c]) == k(res["alone"][c]) for c in (GI, KPM)), \
        {c: (k(res["upstream"][c]), k(res["alone"][c])) for c in (GI, KPM)}


CHECKS = {
    "decision_contract_valid": lambda r: (_r(r)["decision_problems"] == [], _r(r)["decision_problems"]),
    "five_question_findings": lambda r: (
        [x["id"] for x in _decision(r)["question_findings"]] == list(QS)
        and all(x["explanation"] for x in _decision(r)["question_findings"]),
        [x["id"] for x in _decision(r)["question_findings"]]),
    "decided_without_model": lambda r: (
        _cs(r).get("stop_reason") == DECIDED_WITHOUT_MODEL and not r["llm_invocations"], _cs(r).get("stop_reason")),
    "no_model_call": lambda r: (not _provider_calls(r) and not r["llm_invocations"],
                                [x.get("provider") for x in r["llm_invocations"]]),
    "verified": lambda r: (_f(r)["verified"] is True, (_f(r)["verified"], _f(r)["status"])),
    "action_none": lambda r: (_proposal(r) == "NONE", _proposal(r)),
    "action_watch": lambda r: (_proposal(r) == "WATCH", _proposal(r)),
    "severity_none": lambda r: (_f(r)["severity"] == "NONE", _f(r)["severity"]),
    "severity_medium": lambda r: (_f(r)["severity"] == "MEDIUM", _f(r)["severity"]),
    "metrics_mapped": _metrics_mapped,
    "not_calculated_named": _not_calculated,
    "adequate_qualified": lambda r: ((_cs(r).get("adequate_scope") or {}).get("statement") == GA_ADEQUATE_QUALIFIER
                                     and _cs(r)["adequate_scope"].get("architecture_complete") is None,
                                     _cs(r).get("adequate_scope")),
    "upstream_recorded": _upstream_recorded,
    "nothing_changed": _nothing_changed,
    "nothing_written_for_quiet": lambda r: (not (_r(r)["memory_write"] or {}).get("written"), _r(r)["memory_write"]),
    "memory_written_verified": _memory_written,
    "independent_check_supports": lambda r: _independent(r),
    "legacy_agrees": lambda r: (_cs(r)["legacy_reading"]["label"] == _f(r)["label"], _cs(r)["legacy_reading"]["label"]),
    "legacy_differs": lambda r: (_cs(r)["legacy_reading"]["label"] != _f(r)["label"]
                                 and ("GA-2", "legacy_reading", "PREVIOUS_READING_DIFFERS") in _limits(r),
                                 _cs(r)["legacy_reading"]["label"]),
    "legacy_differs_team_id": lambda r: (_cs(r)["legacy_reading"]["label"] == "GAP" and _f(r)["label"] == "ADEQUATE"
                                         and any(f["name"] == "team_id" and KPM in (f["owners"] or {}).get("packages", [])
                                                 for f in _b(r, "GA-2")["fields"]), _cs(r)["legacy_reading"]["label"]),
    "legacy_differs_structural": lambda r: (_cs(r)["legacy_reading"]["label"] == "STRUCTURAL_CHANGE_RECOMMENDED"
                                            and _f(r)["label"] == "ADEQUATE", _cs(r)["legacy_reading"]["label"]),
    "feedback_edges_observed": lambda r: ({"FEEDBACK_EDGE", "DOCUMENTED_UNWIRED_FEED"} <= _obs(r)
                                          and not _b(r, "GA-3")["gaps"], sorted(_obs(r))),
    "latent_not_gap": lambda r: (bool(_b(r, "GA-2")["latent_observations"]) and _q(r, "GA-2")["answer"] == "COVERED",
                                 len(_b(r, "GA-2")["latent_observations"])),
    "edge_differences_not_gap": lambda r: ("UNDOCUMENTED_EDGE" in _obs(r) and _q(r, "GA-3")["answer"] ==
                                           "COORDINATION_DEFINED", sorted(_obs(r))),
    "detail_names_uncovered": _detail_names,
    "gap_candidates_proposed": lambda r: (NAV in [c["candidate_id"] for c in _cands(r)]
                                          and all(c["recipient"] == "architecture_review" for c in _cands(r)),
                                          [c["candidate_id"] for c in _cands(r)]),
    "isolated_not_structural": lambda r: (any(x["item"] == "observable_type:browser_navigation"
                                              for x in _b(r, "GA-4")["isolated"]) and not _items(r, "STRUCTURAL"),
                                          _b(r, "GA-4")["isolated"]),
    "model_triggered_not_called": lambda r: (_cs(r).get("decided_without_model") is False and not _provider_calls(r),
                                             _cs(r).get("decided_without_model")),
    "drafting_unavailable": lambda r: (_drafting(r).get("status") == "UNAVAILABLE"
                                       and ("GA-4", "architecture_recommendation_drafting", "DRAFTING_UNAVAILABLE")
                                       in _limits(r), _drafting(r).get("status")),
    "repeated_uncovered_structural": lambda r: (
        any(i["reason"] == "REPEATED_UNCOVERED_BEHAVIOUR" and i["lineage"]["sessions"] == ["h2", "h4", "s1"]
            for i in _items(r, "STRUCTURAL")), [(i["item_id"], i["lineage"].get("sessions")) for i in _items(r)]),
    "structural_candidate_proposed": lambda r: (any(c["kind"] == "STRUCTURAL_CHANGE_REVIEW" and c["status"] ==
                                                    "PROPOSED" and c["approved"] is False for c in _cands(r)),
                                                [c["candidate_id"] for c in _cands(r)]),
    "producers_not_run_observed": lambda r: ("PRODUCER_NOT_RUN" in _obs(r), sorted(_obs(r))),
    "adequate_scope_lists_unassessed": lambda r: (set((_cs(r).get("adequate_scope") or {}).get("not_assessed", {}))
                                                  == {"GA-1", "GA-4"}, (_cs(r).get("adequate_scope") or {}).get(
                                                      "not_assessed")),
    "coordination_code_no_contract": lambda r: (any(g["code"] == "NO_CONTRACT" and g["subject"] == "workload_optimization"
                                                    for g in _b(r, "GA-3")["gaps"]), _b(r, "GA-3")["gaps"]),
    "coordination_candidate_proposed": lambda r: (any(c["kind"] == "COORDINATION_REVIEW" for c in _cands(r)),
                                                  [c["candidate_id"] for c in _cands(r)]),
    "coordination_code_cycle": lambda r: (any(g["code"] == "CYCLE" for g in _b(r, "GA-3")["gaps"]), _b(r, "GA-3")["gaps"]),
    "coordination_code_unknown_producer": lambda r: (any(g["code"] == "UNKNOWN_PRODUCER" and "shadow_policy_engine" in
                                                         g["subject"] for g in _b(r, "GA-3")["gaps"]), _b(r, "GA-3")["gaps"]),
    "coordination_code_unrouted": lambda r: (any(g["code"] == "UNROUTED_CANDIDATE" for g in _b(r, "GA-3")["gaps"]),
                                             _b(r, "GA-3")["gaps"]),
    "coordination_code_ineffective": lambda r: (any(g["code"] == "UNACCOUNTED_CANDIDATE" and KPM in g["subject"]
                                                    for g in _b(r, "GA-3")["ineffective"]), _b(r, "GA-3")["ineffective"]),
    "ineffective_not_structural": lambda r: (_q(r, "GA-4")["answer"] != "STRUCTURAL_WEAKNESS", _q(r, "GA-4")["answer"]),
    "gi_blind_spot_consumed": lambda r: (bool(_gi_item(r, "policy_coverage")) and (_gi_item(r, "policy_coverage") or {})
                                         .get("lineage", {}).get("finding_id") == r["upstream"][GI].get("finding_id"),
                                         _gi_item(r, "policy_coverage")),
    "reference_absence_not_structural": lambda r: (bool(_items(r, "MECHANISM_UNAVAILABLE")) and not _items(r, "STRUCTURAL")
                                                   and _f(r)["label"] == "ADEQUATE",
                                                   [(i["item_id"], i["classification"]) for i in _items(r)]),
    "recipient_not_run_observed": lambda r: ("RECIPIENT_NOT_RUN" in _obs(r), sorted(_obs(r))),
    "no_reference_provisioning_candidate": lambda r: (_cands(r) == [], [c["candidate_id"] for c in _cands(r)]),
    "missing_evidence_not_structural": lambda r: (bool(_items(r, "MISSING_EVIDENCE")) and not _items(r, "STRUCTURAL"),
                                                  [(i["item_id"], i["classification"]) for i in _items(r)]),
    "coverage_review_accounted": lambda r: (any(a["recipient"] == COP for a in _b(r, "GA-3")["accounted"])
                                            and any((i["lineage"].get("candidate_id") or "").startswith("COVERAGE_REVIEW:")
                                                    for i in _items(r)), _b(r, "GA-3")["accounted"]),
    "unclassified_not_guessed": lambda r: (any(i["requirements"].get("baseline_history", {}).get("classification") ==
                                               "UNCLASSIFIED" for i in _items(r, "UNCLASSIFIED")),
                                           [(i["item_id"], i.get("requirements")) for i in _items(r)]),
    "designed_not_built_structural": lambda r: (any(i["reason"] == "DESIGNED_NOT_BUILT" and i["source"] == GI
                                                    for i in _items(r, "STRUCTURAL")),
                                                [(i["item_id"], i["reason"]) for i in _items(r)]),
    "preserved_concern_lineage_unchanged": lambda r: (
        any(i["lineage"].get("decision_ids") == c.get("decision_ids") and i["lineage"].get("finding_ids") ==
            c.get("finding_ids") and i["lineage"].get("counted_sessions") == c.get("counted_sessions")
            for i in _items(r, "OPERATIONAL_CONCERN") for c in r["upstream"][GI]["cop_specific"]["preserved_concerns"])
        and r["upstream"][GI]["label"] == "BLIND_SPOT", [i["lineage"] for i in _items(r, "OPERATIONAL_CONCERN")]),
    "concern_not_structural": lambda r: (not _items(r, "STRUCTURAL") and _f(r)["label"] == "ADEQUATE", _f(r)["label"]),
    "correlated_not_independent": lambda r: (
        any(i["independent_sources"] == 2 and i["lineage"].get("correlated_not_counted")
            for i in _items(r, "OPERATIONAL_CONCERN")),
        [(i["item_id"], i["independent_sources"], i["lineage"].get("correlated_not_counted"))
         for i in _items(r, "OPERATIONAL_CONCERN")]),
    "kpm_update_not_structural": lambda r: (r["upstream"][KPM]["label"] == "UPDATE_REQUIRED" and _f(r)["label"] ==
                                            "ADEQUATE" and not _items(r, "STRUCTURAL"),
                                            (r["upstream"][KPM]["label"], _f(r)["label"])),
    "correlated_counted_once": lambda r: (
        len([i for i in _items(r) if i["source"] in (GI, KPM) and i["classification"] == "POLICY_CONTENT"]) == 1
        and (_gi_item(r, "policy_coverage") or {}).get("independent_sources") == 2,
        [(i["item_id"], i["independent_sources"], i.get("correlated")) for i in _items(r)]),
    "kpm_accounted_for_gi": lambda r: (any(a["recipient"] == KPM for a in _b(r, "GA-3")["accounted"]),
                                       _b(r, "GA-3")["accounted"]),
    "policy_knowledge_recorded": lambda r: ((_cs(r).get("gap_levels") or {}).get("policy_knowledge", {}).get("finding_id")
                                            == r["upstream"][KPM].get("finding_id"),
                                            (_cs(r).get("gap_levels") or {}).get("policy_knowledge")),
    "kpm_conflict_not_structural": lambda r: (r["upstream"][KPM]["label"] == "CONFLICT" and _f(r)["label"] == "ADEQUATE"
                                              and any(i["source"] == KPM for i in _items(r, "POLICY_CONTENT")),
                                              (r["upstream"][KPM]["label"], _f(r)["label"])),
    "conflicting_upstream_both_kept": lambda r: ((_gi_item(r, "policy_coverage") or {}).get("kpm_status") == "RESOLVED_NOW"
                                                 and r["upstream"][GI]["label"] == "BLIND_SPOT",
                                                 _gi_item(r, "policy_coverage")),
    "no_gap_claimed_on_thin_telemetry": lambda r: (_f(r)["label"] == "INCONCLUSIVE" and not _cands(r),
                                                   _f(r)["label"]),
    "visibility_missing_evidence_not_gap": lambda r: (_b(r, "GA-1").get("evidence_quality") == "MISSING_EVIDENCE"
                                                      and "GA-1" not in (_cs(r).get("adequate_scope") or {})
                                                      .get("not_assessed", {}), _b(r, "GA-1").get("unclean")),
    "unverified_not_consumed": lambda r: (not [i for i in _items(r) if i["source"] == GI]
                                          and _b(r, "GA-4")["unverified_upstream"], _b(r, "GA-4")["unverified_upstream"]),
    "memory_context_only": lambda r: (sorted(m["record_id"] for m in _b(r, "GA-4")["memory"]) == sorted(r["remembered"])
                                      and all(m["counted"] is False for m in _b(r, "GA-4")["memory"]),
                                      _b(r, "GA-4")["memory"]),
    "previous_recommendation_not_verification": lambda r: (_f(r)["label"] == "ADEQUATE" and not _items(r, "STRUCTURAL"),
                                                           _f(r)["label"]),
    "self_validation_denied": lambda r: (r["self_validation"].startswith("DENIED")
                                         and r["stored"] and r["stored"][0]["validation_status"] == VERIFIED,
                                         r["self_validation"]),
    "drafting_verified": lambda r: (_drafting(r).get("status") == "VERIFIED" and _cs(r).get("recommendations_by_model"),
                                    _drafting(r).get("reason")),
    "label_from_package": lambda r: (_f(r)["label"] == _cs(r).get("decision") == "GAP" and _proposal(r) == "WATCH",
                                     (_f(r)["label"], _proposal(r))),
    "simulated_labelled": lambda r: (bool(r["llm_invocations"]) and all(x.get("simulated") for x in r["llm_invocations"]),
                                     [x.get("simulated") for x in r["llm_invocations"]]),
    "drafting_rejected": lambda r: (_drafting(r).get("status") == "REJECTED" and not _cs(r).get("recommendations_by_model"),
                                    _drafting(r).get("reason")),
    "no_model_wording_published": lambda r: (not _cs(r).get("recommendations_by_model")
                                             and _drafting(r).get("recommendations") == []
                                             and "deployed" not in json.dumps(_cs(r).get("candidates"))
                                             and _f(r).get("origin") == "computational", _drafting(r).get("reason")),
    "model_label_not_used": lambda r: (_f(r)["label"] == "GAP" and _drafting(r).get("model_label") == "ADEQUATE",
                                       (_f(r)["label"], _drafting(r).get("model_label"))),
    "ga_uses_gi_and_kpm": _ga_uses,
    "without_kpm_status_not_assessed": lambda r: (
        next(i for i in r["no_kpm"]["cop_specific"]["items"] if i["item_id"].startswith("blind_spot:policy_coverage"))
        ["kpm_status"] == "NOT_ASSESSED" and r["no_kpm"]["label"] == _f(r)["label"], r["no_kpm"]["label"]),
    "without_gi_ga4_inconclusive": lambda r: (r["no_gi"]["cop_specific"]["questions"]["GA-4"]["answer"] == "INCONCLUSIVE",
                                              r["no_gi"]["cop_specific"]["questions"]["GA-4"]["answer"]),
    "upstream_labels_unchanged": _upstream_unchanged,
    "removing_browser_event_adequate": lambda r: (r["variant"]["label"] == "ADEQUATE" and _f(r)["label"] == "GAP",
                                                  (_f(r)["label"], r["variant"]["label"])),
    "tampered_adequate_opposed": lambda r: _tampered(r, "adequate"),
    "tampered_gap_opposed": lambda r: _tampered(r, "gap"),
    "tampered_structural_opposed": lambda r: _tampered(r, "structural"),
    "legacy_rule_unchanged": _legacy_intact,
    "cycle_free": _cycle_free,
    "consumes_unchanged": lambda r: (tuple(CONSUMES[COP]) == (GI, KPM, AT), CONSUMES[COP]),
    "consumers_unchanged": lambda r: (consumers(COP) == (), consumers(COP)),
    "permitted_actions_only": _within_authority,
    "action_within_authority": _within_authority,
    "candidates_to_human_review": lambda r: (bool(_cands(r)) and all(c["recipient"] == "architecture_review"
                                                                     and c["recipient"] not in BY_KEY for c in _cands(r))
                                             and _cs(r).get("recipients") == [], [c["recipient"] for c in _cands(r)]),
}


def evaluate(name, t, res):
    rows = []
    for qid, want in (t.get("questions") or {}).items():
        got = _q(res, qid)["answer"]
        rows.append({"scenario": name, "expectation": qid, "expected": want, "got": got, "ok": want == got})
    for qid, code in (t.get("reasons") or {}).items():
        got = _reasons(res, qid)
        rows.append({"scenario": name, "expectation": f"{qid} reason", "expected": code, "got": got, "ok": code in got})
    for cls, n in (t.get("items") or {}).items():
        got = len(_items(res, cls))
        rows.append({"scenario": name, "expectation": f"items {cls}", "expected": f">= {n}", "got": got, "ok": got >= n})
    if "cop_label" in t:
        lab = _f(res)["label"]
        rows.append({"scenario": name, "expectation": "cop_label", "expected": t["cop_label"], "got": lab,
                     "ok": lab in t["cop_label"]})
    if "confidence" in t:
        got = _f(res)["confidence"]
        rows.append({"scenario": name, "expectation": "confidence", "expected": t["confidence"], "got": got,
                     "ok": got == t["confidence"]})
    for c in t.get("checks", []):
        try:
            ok, detail = CHECKS[c](res)
        except (KeyError, TypeError, IndexError, StopIteration, ValueError, AttributeError) as e:
            ok, detail = False, f"{type(e).__name__}: {e}"
        rows.append({"scenario": name, "expectation": c, "expected": True, "got": detail, "ok": bool(ok)})
    return rows


def run_all(only=None):
    T = truth()
    results, rows = {}, []
    for name, t in T.items():
        if only and name not in only:
            continue
        results[name] = run_scenario(name, t)
        rows += evaluate(name, t, results[name])
    # the authority scenario covers every runtime scenario's action and changes (GROUND_TRUTH.yaml authority)
    for name, res in results.items():
        if name == "authority" or res["level"] == "package":
            continue
        for c in ("action_within_authority", "nothing_changed"):
            ok, detail = CHECKS[c](res)
            rows.append({"scenario": "authority", "expectation": f"{c}:{name}", "expected": True, "got": detail,
                         "ok": bool(ok)})
    return {"expectations": rows, "passed": sum(r["ok"] for r in rows), "failed": [r for r in rows if not r["ok"]],
            "results": results}


if __name__ == "__main__":
    only = [a for a in sys.argv[1:] if not a.endswith(".json")] or None
    out = run_all(only)
    print(f"{out['passed']} of {len(out['expectations'])} expectations met across {len(out['results'])} scenarios")
    for r in out["failed"]:
        print(f"  FAIL {r['scenario']} {r['expectation']}: expected {r['expected']}, got {str(r['got'])[:300]}")
    js = [a for a in sys.argv[1:] if a.endswith(".json")]
    if js:
        with open(js[0], "w") as f:
            json.dump({k: v for k, v in out.items() if k != "results"}, f, indent=1, default=str)
