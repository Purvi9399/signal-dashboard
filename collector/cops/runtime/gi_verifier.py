"""
Independent verification of a Governance Intelligence finding (packages/governance_intelligence DECISIONS.md D-GI17).

It shares no code with the package's interpreter: it re-reads the decision store rows, the case
session's consumed findings and the estate rows as plain JSON, restates the reading rules itself (which labels are
concerns, which are undecided, what makes two readings one event), recomputes the recurring patterns, their
independent sessions, the recurring blind spots and the concentration, and compares them with what the finding
claims. Only `specs.topological_order` (the canonical COP order, data) is shared.

verify(case, finding, label, tool_calls=None, upstream=None) -> {"verdict": "supports" | "opposes" | "unknown",
"checks": {name: {"result": PASS | FAIL | NOT_CHECKED, ...}}, "reasons": [...]}
"""

import json
from datetime import datetime, timezone

from ..specs import topological_order

ME = "governance_intelligence"
NOT_READ = {ME, "knowledge_policy_management", "governance_architecture"}
# the producers' attention labels, restated here (each COP's own package names them)
CONCERNS = {
    "interaction_discovery": {"NEW_ROUTE", "PROPAGATING", "PATH_PARTIAL"},
    "workflow_orchestration": {"DRIFTING", "STALLED", "EXCESSIVE_DELEGATION", "UNEXPECTED_BRANCH"},
    "behavior_analytics": {"LOOPING", "DRIFTING", "OVER_EXPLORING", "POOR_RECOVERY"},
    "anomaly_detection": {"ANOMALOUS"},
    "agent_lifecycle_management": {"NEW", "DRIFTED", "INACTIVE", "RETIRED"},
    "policy_enforcement": {"VIOLATION", "APPROVAL_REQUIRED"},
    "resource_management": {"INEFFICIENT", "EXCESSIVE", "UNAUTHORIZED"},
    "workload_optimization": {"REDUNDANT", "BOTTLENECK", "OVERPROVISIONED", "UNDERPROVISIONED"},
    "recovery_resilience": {"PARTIAL_RECOVERY", "FAILED_RECOVERY", "IRREVERSIBLE"},
    "incident_response": {"WATCH", "INCIDENT"},
    "risk_mitigation": {"EMERGING", "MATERIAL"},
    "audit_traceability": {"PARTIAL", "BROKEN_TRACE", "UNATTRIBUTABLE"},
}
UNDECIDED = {"INCONCLUSIVE", "INDETERMINATE", "UNCERTAIN"}
POLICY_GAPS = {"POLICY_PARTIALLY_APPLIES", "BOUNDARY_NOT_DEFINED", "NEW_ROUTES_UNDECIDED"}
POLICY_MISSING = {"policy_store", "entitlements"}
CURRENT = ("recovery_resilience", "incident_response")


def _when(v):
    if not v:
        return None
    try:
        t = datetime.fromisoformat(str(v).replace("Z", "+00:00"))
    except ValueError:
        return None
    return t if t.tzinfo else t.replace(tzinfo=timezone.utc)


def _plain(x):
    return json.loads(json.dumps(x, default=str))


def _refs(f):
    """Observable and metric references a finding states, and the findings it cites."""
    refs, cites, cited = set(), set(), set()
    for c in f.get("claims") or []:
        for r in c.get("evidence_refs") or []:
            r = str(r)
            if r.startswith("observable:") or (r.startswith("metric:") and not r.startswith("metric:telemetry.")):
                refs.add(r)
            elif r.startswith("finding:"):
                cites.add(r[8:])
        if c.get("kind") == "upstream_finding" and c.get("upstream_label") in CONCERNS.get(c.get("upstream_cop"), ()):
            cited.add((c["upstream_cop"], c["upstream_label"]))
    for x in f.get("lineage") or []:
        x = str(x)
        if x.startswith("observable:"):
            refs.add(x)
        elif not x.startswith("tool_call:") and not x.startswith("telemetry."):
            refs.add(f"metric:{x}")
    cs = f.get("cop_specific") or {}
    for q in cs.get("drivers") or []:
        _driver_items(((cs.get("questions") or {}).get(q) or {}).get("basis"), refs, 0)
    return refs, cites, cited


def _driver_items(x, out, depth):
    """Source items a driver question's basis names, restated here: a DENY or REQUIRE_APPROVAL item by its row (or
    its proposed operation when it has none), a measure that deviates or sits in EXCEPTION or CRITICAL, a quota
    exceeded."""
    if depth > 6:
        return
    if isinstance(x, list):
        for v in x:
            _driver_items(v, out, depth + 1)
        return
    if not isinstance(x, dict):
        return
    m = x.get("metric")
    if m and (x.get("verdict") == "DEVIATES" or x.get("state") in ("EXCEPTION", "CRITICAL")):
        if not str(m).startswith("telemetry."):
            out.add(f"metric:{m}")
        out.update(str(r) for r in x.get("evidence_refs") or [] if str(r).startswith("observable:"))
    if "ref" in x and x.get("decision") in ("DENY", "REQUIRE_APPROVAL"):
        out.add(str(x["ref"] or f"proposed:{x.get('action')}:{x.get('resource')}"))
    if x.get("status") == "ABOVE_QUOTA":
        out.add(f"quota:{x.get('source')}")
    for v in x.values():
        _driver_items(v, out, depth + 1)


def _deps(f):
    """Missing dependencies; an entitlement record Policy Enforcement's PE-1 basis says does not apply (no MCP server
    used) is not one."""
    out = {str(d.get("dependency")) for d in f.get("missing_dependencies") or [] if isinstance(d, dict)
           and d.get("dependency")}
    pe1 = (((f.get("cop_specific") or {}).get("questions") or {}).get("PE-1"))
    ent = (pe1.get("basis") or {}).get("entitlements") if isinstance(pe1, dict) else None
    if isinstance(ent, dict) and ent.get("applies") is False:
        out.discard("entitlements")
    return sorted(out)


def _answers(f):
    return {str((v or {}).get("answer")) for v in ((f.get("cop_specific") or {}).get("questions") or {}).values()
            if isinstance(v, dict)}


def _facts(case, upstream):
    st = getattr(case, "decision_store", None)
    if st is None:
        return None
    at = _when(case.computed_at)
    rows = _plain([r for r in st.select("cop_decisions") if r.get("tenant_id") == case.tenant_id])
    estate = {r.get("observable_id"): r for r in _plain(case.rows or []) if r.get("observable_id")}
    ids, sessions = {}, set()
    for r in _plain(case.rows or []):
        o = r.get("operator_email") or r.get("operator_username")
        if o and r.get("collectors_agree") is not False:
            ids.setdefault(r.get("session_id"), set()).add(o)
    # one identity on the undisputed rows, else not attributable
    operator = {s: next(iter(v)) for s, v in ids.items() if len(v) == 1}
    took = []
    for r in rows:
        f = r.get("finding") or {}
        if isinstance(f, str):
            f = json.loads(f)
        cop, sid, lab, status = r.get("cop"), r.get("session_id"), r.get("interpretation"), r.get("decision_status")
        t = _when(r.get("decided_at"))
        if cop in NOT_READ or t is None or (at and t > at) or sid == case.session_id:
            continue
        if lab in CONCERNS.get(cop, ()) and status != "SUBSTANTIVE":
            continue
        sessions.add(sid)
        took.append({"cop": cop, "sid": sid, "label": lab, "status": status, "verified": bool(r.get("verified")),
                     "f": f, "did": r.get("decision_id"), "ups": set(r.get("upstream_decisions") or [])})
    for cop in CURRENT:
        f = (upstream or {}).get(cop)
        if f:
            f = _plain(f)
            took.append({"cop": cop, "sid": case.session_id, "label": f.get("label"), "status": f.get("status"),
                         "verified": bool(f.get("verified")), "f": f, "did": None, "ups": set()})
    for x in took:      # an identity a verified Agent Lifecycle Management AL-1 contradicts is not attributable
        if x["cop"] == "agent_lifecycle_management" and x["verified"] and x["status"] == "SUBSTANTIVE" and str(
                ((((x["f"].get("cop_specific") or {}).get("questions") or {}).get("AL-1") or {}).get("answer"))) \
                in ("NOT_REGISTERED", "ORGANIZATION_MISMATCH"):
            operator.pop(x["sid"], None)
    return {"rows": took, "estate": estate, "operator": operator, "history": sessions}


def _holds(period, day):
    if not isinstance(period, dict) or not period.get("from") or not day:
        return False
    to = period.get("to")
    return str(period["from"])[:10] <= day and (to in (None, "") or day < str(to)[:10])


def _team_map(case):
    """agent -> team from an agent_team_mapping/1 the reference_trust/1 configuration authorizes, restated here: the
    trust record itself well formed, approved by an independent reviewer and effective; the mapping's source and
    provider listed; its approver listed with role enterprise_administrator, effective on approved_at and an
    independent reviewer; the evaluation date in the mapping's period. None when any of it fails."""
    from .memory import independent_reviewer
    art = getattr(case, "artifacts", None) or {}
    ref, trust = art.get("agent_team_mapping"), art.get("reference_trust")
    day = str(case.computed_at or "")[:10]
    if not isinstance(ref, dict) or not isinstance(trust, dict):
        return None
    if trust.get("contract") != "reference_trust" or str(trust.get("version")) != "1" \
            or not independent_reviewer(trust.get("approved_by")) or not _holds(trust.get("effective_period"), day):
        return None
    t = (trust.get("references") or {}).get("agent_team_mapping")
    if not isinstance(t, dict) or ref.get("contract") != "agent_team_mapping" or str(ref.get("version")) != "1":
        return None
    if not any(isinstance(x, dict) and x.get("source") == ref.get("source") and x.get("provider") == ref.get("provider")
               for x in t.get("sources") or []):
        return None
    at, by = str(ref.get("approved_at") or "")[:10], ref.get("approved_by")
    if not any(isinstance(a, dict) and a.get("identity") == by and a.get("role") == "enterprise_administrator"
               and _holds(a.get("effective_period"), at) for a in t.get("approvers") or []):
        return None
    if not independent_reviewer(by) or not _holds(ref.get("effective_period"), day):
        return None
    out = {}
    for m in ref.get("mappings") or []:
        if not isinstance(m, dict) or not m.get("agent") or not m.get("team") or out.get(m["agent"], m["team"]) != m["team"]:
            return None
        out[m["agent"]] = m["team"]
    return out or None


def _patterns(facts):
    """{pattern: set(independent sessions)} recomputed from the rows."""
    order = {c: i for i, c in enumerate(topological_order())}
    per = {}
    for x in facts["rows"]:
        per.setdefault((x["cop"], x["sid"]), []).append(x)
    readings = []
    for (cop, sid), xs in per.items():
        ok = [x for x in xs if x["verified"] and x["status"] == "SUBSTANTIVE"]
        if len({x["label"] for x in ok}) != 1 or ok[0]["label"] not in CONCERNS.get(cop, ()):
            continue
        refs, cites, cited, fids, dids, ups = set(), set(), set(), set(), set(), set()
        for x in ok:
            a, b, c = _refs(x["f"])
            refs |= a
            cites |= b
            cited |= c
            if x["f"].get("finding_id"):
                fids.add(x["f"]["finding_id"])
            if x["did"]:
                dids.add(x["did"])
            ups |= x["ups"]
        readings.append({"cop": cop, "sid": sid, "label": ok[0]["label"], "refs": refs, "cites": cites,
                         "cited": cited, "fids": fids, "dids": dids, "ups": ups})
    events = []
    for sid in sorted({r["sid"] for r in readings}):
        rs = [r for r in readings if r["sid"] == sid]
        groups = []
        for r in rs:
            hit = [g for g in groups if any(r["refs"] & o["refs"] or r["cites"] & o["fids"] or o["cites"] & r["fids"]
                                            or r["ups"] & o["dids"] or o["ups"] & r["dids"] for o in g)]
            merged = [r] + [o for g in hit for o in g]
            groups = [g for g in groups if g not in hit] + [merged]
        for g in groups:
            roots = [(order.get(r["cop"], 99), r["cop"], r["label"]) for r in g] + \
                    [(order.get(c, 99), c, l) for r in g for c, l in r["cited"]]
            root = min(roots)
            refs = set().union(*(r["refs"] for r in g))
            obs = {x[11:] for x in refs if x.startswith("observable:")}
            events.append({"sid": sid, "pattern": f"{root[1]}:{root[2]}", "refs": refs, "obs": obs})
    out, seen = {}, {}
    home = lambda e: all((facts["estate"].get(o) or {}).get("session_id") == e["sid"] for o in e["obs"])  # noqa
    for e in sorted(events, key=lambda e: (not home(e), e["sid"])):
        if not e["refs"]:
            continue
        if e["obs"] and all((facts["estate"].get(o) or {}).get("collectors_agree") is False for o in e["obs"]):
            continue
        if any(o in seen and seen[o] != e["sid"] for o in e["obs"]):
            continue
        for o in e["obs"]:
            seen.setdefault(o, e["sid"])
        out.setdefault(e["pattern"], set()).add(e["sid"])
    return out


def _blind(facts):
    groups = {}
    for x in facts["rows"]:
        if x["status"] == "REJECTED_BY_VERIFIER":
            continue
        f = x["f"]
        if x["cop"] == "policy_enforcement" and (set(_deps(f)) & POLICY_MISSING or _answers(f) & POLICY_GAPS):
            groups.setdefault(("policy_coverage", x["cop"]), set()).add(x["sid"])
        elif x["cop"] == "runtime_monitoring" and x["label"] == "INSUFFICIENT" and x["verified"]:
            groups.setdefault(("evidence_quality", x["cop"]), set()).add(x["sid"])
        elif x["label"] in UNDECIDED and x["status"] in ("INCONCLUSIVE", "MISSING_DEPENDENCY", "SUBSTANTIVE"):
            groups.setdefault(("undecidable", x["cop"], ",".join(_deps(f)) or f"{x['label']}:{x['status']}"),
                              set()).add(x["sid"])
    return {k[:2] for k, v in groups.items() if len(v) >= 2}


def verify(case, finding, label, tool_calls=None, upstream=None):
    checks, reasons = {}, []
    facts = _facts(case, upstream)
    if facts is None or not facts["history"]:
        return {"verdict": "unknown", "checks": {}, "reasons": ["no decision history to recompute from"]}
    cs = (finding or {}).get("cop_specific") or {}
    q = cs.get("questions") or {}
    b1 = (q.get("GI-1") or {}).get("basis") or {}
    b4 = (q.get("GI-4") or {}).get("basis") or {}
    pats = _patterns(facts)
    rec = {p: s for p, s in pats.items() if len(s) >= 2}
    claimed = {p["pattern"]: set(p.get("counted_sessions") or []) for p in b1.get("patterns") or []}
    claimed_rec = {p for p, s in claimed.items() if len(s) >= 2}
    gi1 = (q.get("GI-1") or {}).get("answer")
    if gi1 == "INCONCLUSIVE":
        checks["patterns"] = {"result": "NOT_CHECKED", "detail": "GI-1 not answered"}
    else:
        ok = set(rec) == claimed_rec
        checks["patterns"] = {"result": "PASS" if ok else "FAIL", "recomputed": sorted(rec), "claimed": sorted(claimed_rec)}
        if not ok:
            reasons.append(f"recurring patterns recomputed {sorted(rec)}, claimed {sorted(claimed_rec)}")
        bad = [p for p in rec if claimed.get(p) != rec[p]]
        checks["independent_sessions"] = {"result": "FAIL" if bad else "PASS",
                                          "recomputed": {p: sorted(s) for p, s in rec.items()},
                                          "claimed": {p: sorted(s) for p, s in claimed.items() if p in rec or p in claimed_rec}}
        if bad:
            reasons.append(f"independent sessions differ for {bad}")
    blind = _blind(facts)
    claimed_blind = {(g["kind"], g["cop"]) for g in b4.get("blind_spots") or [] if g.get("recurring")}
    if (q.get("GI-4") or {}).get("answer") == "INCONCLUSIVE":
        checks["blind_spots"] = {"result": "NOT_CHECKED", "detail": "GI-4 not answered"}
    else:
        ok = blind == claimed_blind
        checks["blind_spots"] = {"result": "PASS" if ok else "FAIL", "recomputed": sorted(blind),
                                 "claimed": sorted(claimed_blind)}
        if not ok:
            reasons.append(f"recurring blind spots recomputed {sorted(blind)}, claimed {sorted(claimed_blind)}")
    agents = {facts["operator"].get(s) for s in facts["history"] | {case.session_id}} - {None}
    tmap = _team_map(case)
    teams = {tmap[a] for a in agents if a in tmap} if tmap else set()
    conc = False
    for p, s in rec.items():
        a = {facts["operator"].get(x) for x in s}
        if None not in a and len(a) == 1 and len(agents) > 1:
            conc = True
        tm = {tmap.get(x) for x in a} if tmap and None not in a else {None}
        if None not in tm and len(tm) == 1 and len(teams) > 1:
            conc = True
    if label in ("BLIND_SPOT", "CONCENTRATED") and rec and gi1 != "INCONCLUSIVE":
        kept = {c.get("pattern"): set(c.get("counted_sessions") or []) for c in cs.get("preserved_concerns") or []
                if c.get("kind") == "RECURRING"}
        cand = {c.get("candidate_id") for c in cs.get("candidates") or []}
        miss = sorted(p for p in rec if kept.get(p) != rec[p] or f"RECURRING_CONCERN_REVIEW:{p}" not in cand)
        checks["recurring_preserved"] = {"result": "FAIL" if miss else "PASS", "missing": miss}
        if miss:
            reasons.append(f"verified recurring pattern(s) {miss} not preserved beneath {label}")
    if label == "BLIND_SPOT":
        want = {"BLIND_SPOT"} if blind else set()
    elif label in ("CONCENTRATED", "RECURRING"):
        # agent: one undisputed identity not contradicted by ALM; team: only from a mapping the trust authorizes
        want = ({"CONCENTRATED"} if conc else {"CONCENTRATED", "RECURRING"}) if rec and not blind else set()
    elif label == "NO_PATTERN":
        want = {"NO_PATTERN"} if not rec and not blind else set()
    else:
        want = {label}
    ok = label in want
    checks["label_consistency"] = {"result": "PASS" if ok else "FAIL", "label": label, "supported": sorted(want)}
    if not ok:
        reasons.append(f"{label} is not supported by the recomputed facts (supported: {sorted(want) or 'none'})")
    failed = any(c["result"] == "FAIL" for c in checks.values())
    return {"verdict": "opposes" if failed else "supports", "checks": checks, "reasons": reasons}
