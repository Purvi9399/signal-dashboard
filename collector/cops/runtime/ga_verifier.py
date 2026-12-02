"""
Independent verification of a Governance Architecture finding (packages/governance_architecture DECISIONS.md D-GA16).

It shares no code with the package's interpreter: it re-reads the case rows, the field lists (signal_metrics.METRICS
and the packages' METRICS.yaml files, as data), the repository's consumption lists (specs.CONSUMES, data) and the
consumed findings of this cycle as plain JSON, restates the rules itself (which observed fields and event types have
an owner, how many sessions an uncovered one occurs in, whether the topology has a cycle or an unknown producer,
whether a verified candidate reached a recipient that accounts for it, which recurring blind spots name a metric that
was specified and never built), and compares them with what the finding claims.

verify(case, finding, label, tool_calls=None, upstream=None) -> {"verdict": "supports" | "opposes" | "unknown",
"checks": {name: {"result": PASS | FAIL | NOT_CHECKED, ...}}, "reasons": [...]}
"""

import json
import os

import yaml

HERE = os.path.dirname(os.path.abspath(__file__))
PKGS = os.path.join(os.path.dirname(HERE), "packages")
GA, GI, KP = "governance_architecture", "governance_intelligence", "knowledge_policy_management"


def _plain(x):
    return json.loads(json.dumps(x, default=str))


def _yaml(cop):
    p = os.path.join(PKGS, cop, "METRICS.yaml")
    if not os.path.exists(p):
        return None
    with open(p) as f:
        return yaml.safe_load(f)


def _owned():
    import signal_metrics
    own = {f for m in signal_metrics.METRICS for f in m[4]}
    ga = _yaml(GA)
    own |= set(ga["always_read_fields"])
    for cop in sorted(os.listdir(PKGS)):
        if cop == GA:
            continue
        y = _yaml(cop)
        for q in ((y or {}).get("questions") or {}).values():
            own |= set(q.get("fields") or [])
    return own, set(ga["known_observable_types"]), int(ga["recurrence"]["min_independent_sessions"])


def _filled(r):
    return {k for k, v in r.items() if v not in (None, "", [], {})}


def _uncovered(case):
    own, known, need = _owned()
    rows = _plain(case.rows or [])
    mine = [r for r in rows if r.get("session_id") == case.session_id]
    out = {}
    for f in sorted({k for r in mine for k in _filled(r)} - own):
        out[f"field:{f}"] = sorted({r.get("session_id") for r in rows if f in _filled(r)})
    for t in sorted({r.get("observable_type") for r in mine if r.get("observable_type")} - known):
        out[f"observable_type:{t}"] = sorted({r.get("session_id") for r in rows if r.get("observable_type") == t})
    return out, need


def _ok(f):
    return bool(f) and f.get("verified") is True and f.get("status") == "SUBSTANTIVE"


def _topology():
    from ..specs import CONSUMES, SPECS
    cops = {s.key for s in SPECS}
    unknown = sorted(f"{u}->{c}" for c, us in CONSUMES.items() for u in us if u not in cops)
    state, cyc = {}, []

    def walk(k, path):
        if state.get(k) == 1:
            cyc.append(k)
            return
        if state.get(k) == 2:
            return
        state[k] = 1
        for u in CONSUMES.get(k, ()):
            walk(u, path + [k])
        state[k] = 2
    for k in sorted(CONSUMES):
        walk(k, [])
    packaged = {c for c in os.listdir(PKGS) if _yaml(c)}
    return {"cycle": bool(cyc), "unknown": unknown, "no_contract": sorted(cops - packaged), "consumes": CONSUMES}


def _unaccounted(upstream, consumes):
    """(producer, candidate, recipient) of a verified candidate addressed to a recipient that ran, verified, and does
    not list it: only Governance Intelligence's POLICY_COVERAGE_REVIEW to Knowledge & Policy Management is read."""
    up = _plain(upstream or {})
    gi, kp = up.get(GI), up.get(KP)
    if not (_ok(gi) and _ok(kp)):
        return []
    seen = {(g.get("reported") or {}).get("candidate_id")
            for g in (((kp.get("cop_specific") or {}).get("questions") or {}).get("KP-2") or {}).get("basis", {})
            .get("gaps") or [] if isinstance(g, dict)}
    return [c.get("candidate_id") for c in (gi.get("cop_specific") or {}).get("candidates") or []
            if isinstance(c, dict) and c.get("recipient") == KP and c.get("kind") == "POLICY_COVERAGE_REVIEW"
            and c.get("candidate_id") not in seen]


def _designed_not_built(upstream):
    """Recurring undecidable blind spots of a verified Governance Intelligence finding whose missing requirement is a
    specs.py missing metric of that COP, not computed by signal_metrics, and not a supplied artifact or evidence."""
    import signal_metrics
    from ..specs import BY_KEY
    from .requirements import AVAILABLE_IF
    gi = _plain((upstream or {}).get(GI) or {})
    if not _ok(gi) or gi.get("label") == "INCONCLUSIVE":
        return []
    c = _yaml(GA)["classification"]
    skip = set(c["evidence_inputs"]) | set(c["reference_artifacts"]) | set(AVAILABLE_IF)
    built = set(signal_metrics.METRIC_IDS) | set(getattr(signal_metrics, "CATALOGUE_IDS", ()))
    out = []
    for g in ((((gi.get("cop_specific") or {}).get("questions") or {}).get("GI-4") or {}).get("basis") or {}) \
            .get("blind_spots") or []:
        if g.get("recurring") and g.get("kind") == "undecidable" and g.get("cop") in BY_KEY:
            for n in str(g.get("requirement") or "").split(","):
                if n in BY_KEY[g["cop"]].missing_metrics and n not in built and n not in skip:
                    out.append(f"{g['kind']}:{g['cop']}:{g['requirement']}")
    return sorted(set(out))


def verify(case, finding, label, tool_calls=None, upstream=None):
    checks, reasons = {}, []
    if case is None or not getattr(case, "rows", None):
        return {"verdict": "unknown", "checks": {}, "reasons": ["no case rows to recompute from"]}
    finding = _plain(finding or {})
    cs = finding.get("cop_specific") or {}
    q = cs.get("questions") or {}
    unc, need = _uncovered(case)
    a2 = (q.get("GA-2") or {}).get("answer")
    claimed = set((cs.get("detail") or {}).get("uncovered_responsibilities") or [])
    if a2 in (None, "INCONCLUSIVE"):
        checks["coverage"] = {"result": "NOT_CHECKED", "recomputed": sorted(unc), "detail": "GA-2 not answered"}
    else:
        ok = claimed == set(unc) and (a2 == "GAP") == bool(unc)
        checks["coverage"] = {"result": "PASS" if ok else "FAIL", "recomputed": sorted(unc), "claimed": sorted(claimed),
                              "answer": a2}
        if not ok:
            reasons.append(f"uncovered recomputed {sorted(unc)}, claimed {sorted(claimed)} ({a2})")
    repeated = sorted(k for k, s in unc.items() if len(s) >= need)
    dnb = _designed_not_built(upstream)
    topo = _topology()
    topo_gap = topo["cycle"] or topo["unknown"] or topo["no_contract"]
    unacc = _unaccounted(upstream, topo["consumes"])
    a3 = (q.get("GA-3") or {}).get("answer")
    want3 = "COORDINATION_GAP" if topo_gap else "COORDINATION_INEFFECTIVE" if unacc else "COORDINATION_DEFINED"
    if a3 is None:
        checks["coordination"] = {"result": "NOT_CHECKED"}
    else:
        # an UNROUTED_CANDIDATE gap is not recomputed here: a GAP answer is accepted when it names one
        unrouted = any("UNROUTED_CANDIDATE" in x for x in (cs.get("detail") or {}).get("inconsistent_dependencies")
                       or [])
        ok = a3 == want3 or (a3 == "COORDINATION_GAP" and unrouted)
        checks["coordination"] = {"result": "PASS" if ok else "FAIL", "recomputed": want3, "claimed": a3,
                                  "unaccounted": unacc, "topology": {k: topo[k] for k in ("cycle", "unknown",
                                                                                         "no_contract")}}
        if not ok:
            reasons.append(f"coordination recomputed {want3}, claimed {a3}")
    # GI lineage kept as Governance Intelligence states it
    gi = _plain((upstream or {}).get(GI) or {})
    if _ok(gi):
        spots = {f"blind_spot:{g['kind']}:{g['cop']}:{g['requirement']}": sorted(g.get("sessions") or [])
                 for g in ((((gi.get("cop_specific") or {}).get("questions") or {}).get("GI-4") or {}).get("basis")
                           or {}).get("blind_spots") or [] if g.get("recurring")}
        mine = {i["item_id"]: i for i in cs.get("items") or [] if i.get("source") == GI}
        bad = [k for k, s in spots.items() if gi.get("label") != "INCONCLUSIVE" and (
            k not in mine or sorted(mine[k]["lineage"].get("sessions") or []) != s
            or mine[k]["lineage"].get("finding_id") != gi.get("finding_id"))]
        checks["lineage"] = {"result": "FAIL" if bad else "PASS", "altered_or_missing": bad}
        if bad:
            reasons.append(f"Governance Intelligence blind spots missing or altered: {bad}")
    else:
        checks["lineage"] = {"result": "NOT_CHECKED", "detail": "no verified Governance Intelligence finding"}
    gs = cs.get("governance_status") or {}
    acted = [k for k in ("topology_changed", "responsibilities_reassigned", "policies_changed", "thresholds_changed",
                         "permissions_changed", "configuration_changed", "recommendations_applied",
                         "findings_redecided") if gs.get(k)]
    bad_c = [c.get("candidate_id") for c in cs.get("candidates") or [] if c.get("approved") is not False
             or c.get("status") != "PROPOSED" or c.get("applied") is not False]
    ok = not acted and not bad_c and finding.get("action") in ("NONE", "WATCH", None)
    checks["authority"] = {"result": "PASS" if ok else "FAIL", "acted": acted, "candidates_not_proposed": bad_c}
    if not ok:
        reasons.append(f"authority exceeded: {acted or bad_c or finding.get('action')}")
    # the labels the recomputed facts allow (the coverage gate is not recomputed: INCONCLUSIVE stays allowed)
    if repeated or dnb:
        want = {"STRUCTURAL_CHANGE_RECOMMENDED", "INCONCLUSIVE"}
    elif unc or want3 != "COORDINATION_DEFINED" or (a3 == "COORDINATION_GAP" and checks["coordination"].get(
            "result") == "PASS"):
        want = {"GAP", "INCONCLUSIVE"}
    else:
        want = {"ADEQUATE", "INCONCLUSIVE"}
    ok = label in want
    checks["label_consistency"] = {"result": "PASS" if ok else "FAIL", "label": label, "supported": sorted(want),
                                   "repeated": repeated, "designed_not_built": dnb}
    if not ok:
        reasons.append(f"{label} is not supported by the recomputed facts (supported: {sorted(want)})")
    failed = any(c["result"] == "FAIL" for c in checks.values())
    return {"verdict": "opposes" if failed else "supports", "checks": checks, "reasons": reasons}
