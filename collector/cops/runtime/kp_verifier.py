"""
Independent verification of a Knowledge & Policy Management finding (packages/knowledge_policy_management
DECISIONS.md D-KP19).

It shares no code with the package's interpreter: it re-reads the policy_store and reference_trust artifacts, the case
rows (the session operator) and the consumed Policy Enforcement finding as plain JSON, restates the reading rules
itself (tenant scope, applicability, effective dates, the version in force, approval authority, rule conflicts, broken
dependencies), and compares them with what the finding claims. Only memory.independent_reviewer (the runtime's
definition of an independent reviewer, data) is shared.

verify(case, finding, label, tool_calls=None, upstream=None) -> {"verdict": "supports" | "opposes" | "unknown",
"checks": {name: {"result": PASS | FAIL | NOT_CHECKED, ...}}, "reasons": [...]}
"""

import fnmatch
import json
import re

DAY = re.compile(r"^\d{4}-\d{2}-\d{2}")
PE = "policy_enforcement"


def _plain(x):
    return json.loads(json.dumps(x, default=str))


def _day(v):
    v = "" if v is None else str(v)
    return v[:10] if DAY.match(v) else None


def _holds(period, day):
    if not isinstance(period, dict) or not _day(period.get("from")) or not day:
        return False
    to = _day(period.get("to"))
    return period["from"][:10] <= day and (to is None or day < to)


def _operator(case):
    for r in _plain(case.rows or []):
        if r.get("session_id") == case.session_id and (r.get("operator_username") or r.get("operator_email")):
            return r.get("operator_username") or r.get("operator_email")
    return None


def _trusted(trust, day):
    """The policy_store reference of a well-formed, effective reference_trust/1 approved by an independent reviewer;
    None otherwise."""
    from .memory import independent_reviewer
    if not isinstance(trust, dict) or trust.get("contract") != "reference_trust" or str(trust.get("version")) != "1":
        return None
    if not independent_reviewer(trust.get("approved_by")) or not _holds(trust.get("effective_period"), day):
        return None
    ref = (trust.get("references") or {}).get("policy_store")
    return ref if isinstance(ref, dict) else None


def _rules(v):
    return {str(r.get("id")): [r.get(k) for k in ("action", "resource_pattern", "effect", "applies_to")]
            for r in v.get("rules") or [] if isinstance(r, dict) and r.get("id")}


def _facts(case, upstream):
    art = getattr(case, "artifacts", None) or {}
    store = _plain(art.get("policy_store")) if art.get("policy_store") else None
    if not isinstance(store, dict) or not isinstance(store.get("versions"), list):
        return None
    day = _day(case.computed_at)
    agent = _operator(case)
    st_t = store.get("tenant_id")
    mine, other = [], set()
    for v in store["versions"]:
        if not isinstance(v, dict) or not v.get("version"):
            continue
        sc = v.get("scope") if isinstance(v.get("scope"), dict) else {}
        t = sc.get("tenant_id") or st_t
        if t and t != case.tenant_id:
            other.add(str(v["version"]))
            continue
        ag = sc.get("agents") if isinstance(sc.get("agents"), list) and sc.get("agents") else None
        if ag is not None and agent and agent not in ag:
            continue
        mine.append({"v": v, "id": str(v["version"]), "eff": _day(v.get("effective") or v.get("effective_from")),
                     "exp": _day(v.get("expires") or v.get("effective_to")), "agent_scoped": ag is not None,
                     "by": v.get("approved_by") if isinstance(v.get("approved_by"), str) and v["approved_by"].strip()
                     else None})
    live = [x for x in mine if x["by"] and x["eff"] and x["eff"] <= day and not (x["exp"] and x["exp"] <= day)]
    ambiguous = len({x["agent_scoped"] for x in live}) > 1 or (agent is None and any(x["agent_scoped"] for x in live))
    in_force, conflicting = None, []
    if live and not ambiguous:
        top = max(x["eff"] for x in live)
        tops = [x for x in live if x["eff"] == top]
        if len({json.dumps(_rules(x["v"]), sort_keys=True) for x in tops}) > 1:
            conflicting = sorted(x["id"] for x in tops)
        else:
            in_force = sorted(tops, key=lambda x: x["id"])[-1]
    expired = sorted((x for x in mine if x["by"] and x["eff"] and x["exp"] and x["exp"] <= day),
                     key=lambda x: (x["eff"], x["id"]))
    operative = in_force or (expired[-1] if not live and expired else None)
    out = {"store": store, "day": day, "agent": agent, "other_tenant": other, "applicable": mine,
           "unapproved_only": bool(mine) and not any(x["by"] for x in mine),
           "missing": not [x for x in mine if x["eff"] is None or x["eff"] <= day],
           "ambiguous": ambiguous, "conflicting_versions": conflicting,
           "in_force": in_force["id"] if in_force else None, "operative": operative}
    out["authority"] = _authority(store, operative, _trusted(art.get("reference_trust"), day), agent) \
        if operative else None
    rec = operative["v"] if operative else {}
    rs = [r for r in rec.get("rules") or [] if isinstance(r, dict) and r.get("id")]
    pairs = set()
    for i, a in enumerate(rs):
        for b in rs[i + 1:]:
            pa, pb = str(a.get("resource_pattern") or "*"), str(b.get("resource_pattern") or "*")
            if a.get("action") == b.get("action") and a.get("effect") != b.get("effect") and \
                    (fnmatch.fnmatch(pa, pb) or fnmatch.fnmatch(pb, pa)) and not rec.get("precedence"):
                pairs.add(tuple(sorted((str(a["id"]), str(b["id"])))))
    out["conflicts"] = pairs
    ids = {str(r["id"]) for r in rs}
    deps = rec.get("dependencies") if isinstance(rec.get("dependencies"), dict) else {}
    out["broken"] = {(str(k), str(d)) for k, ds in deps.items() for d in (ds if isinstance(ds, list) else [])
                     if str(d) not in ids}
    pe = _plain((upstream or {}).get(PE)) if (upstream or {}).get(PE) else None
    used = ((pe or {}).get("cop_specific") or {}).get("policy_version")
    out["pe_mismatch"] = bool(pe and pe.get("verified") and pe.get("status") == "SUBSTANTIVE" and used
                              and in_force and used != in_force["id"])
    return out


def _authority(store, op, ref, agent):
    """VERIFIED, NO_RECORD, MISMATCH, NOT_AUTHORIZED or UNVERIFIABLE (no trusted reference or untrusted source)."""
    from .memory import independent_reviewer
    by = op["by"]
    recs = [a for a in store.get("authorisations") or [] if isinstance(a, dict) and str(a.get("version")) == op["id"]]
    if not recs:
        return "NO_RECORD"
    named = {a.get("approved_by") for a in recs if a.get("approved_by")}
    if named and named != {by}:
        return "MISMATCH"
    if ref is None or not any(isinstance(s, dict) and s.get("source") == store.get("source")
                              and s.get("provider") == store.get("provider") and store.get("source")
                              for s in ref.get("sources") or []):
        return "UNVERIFIABLE"
    at = next((_day(a.get("approved_at")) for a in recs if _day(a.get("approved_at"))), None) or op["eff"]
    ok = any(isinstance(p, dict) and p.get("identity") == by and _holds(p.get("effective_period"), at)
             for p in ref.get("approvers") or [])
    if not ok or not independent_reviewer(by) or (agent and by == agent):
        return "NOT_AUTHORIZED"
    return "VERIFIED"


def verify(case, finding, label, tool_calls=None, upstream=None):
    checks, reasons = {}, []
    fx = _facts(case, upstream)
    if fx is None:
        return {"verdict": "unknown", "checks": {}, "reasons": ["no policy store to recompute from"]}
    finding = _plain(finding or {})
    cs = finding.get("cop_specific") or {}
    q = cs.get("questions") or {}
    a1 = (q.get("KP-1") or {}).get("answer")
    b1 = (q.get("KP-1") or {}).get("basis") or {}
    b2 = (q.get("KP-2") or {}).get("basis") or {}
    if a1 in (None, "INCONCLUSIVE") and b1.get("in_force") is None:
        checks["in_force"] = {"result": "NOT_CHECKED", "detail": "KP-1 names no version in force"}
    else:
        ok = b1.get("in_force") == fx["in_force"]
        checks["in_force"] = {"result": "PASS" if ok else "FAIL", "recomputed": fx["in_force"],
                              "claimed": b1.get("in_force")}
        if not ok:
            reasons.append(f"version in force recomputed {fx['in_force']}, claimed {b1.get('in_force')}")
    auth = fx["authority"]
    if a1 == "POLICY_CURRENT" or label == "CURRENT":
        ok = auth == "VERIFIED"
        checks["approval"] = {"result": "PASS" if ok else "FAIL", "recomputed": auth}
        if not ok:
            reasons.append(f"CURRENT claimed but the approval of the operative version is {auth}")
    else:
        checks["approval"] = {"result": "NOT_CHECKED", "recomputed": auth}
    claimed = {tuple(sorted(c.get("rules") or [])) for c in b2.get("conflicts") or []}
    if fx["operative"] is None or (q.get("KP-2") or {}).get("answer") is None:
        checks["conflicts"] = {"result": "NOT_CHECKED", "detail": "no operative version"}
    else:
        ok = claimed == fx["conflicts"]
        checks["conflicts"] = {"result": "PASS" if ok else "FAIL", "recomputed": sorted(fx["conflicts"]),
                               "claimed": sorted(claimed)}
        if not ok:
            reasons.append(f"unresolved conflicts recomputed {sorted(fx['conflicts'])}, claimed {sorted(claimed)}")
    text = json.dumps(finding)
    leaked = sorted(v for v in fx["other_tenant"] if v in text)
    checks["tenant_isolation"] = {"result": "FAIL" if leaked else "PASS", "leaked": len(leaked)}
    if leaked:
        reasons.append(f"{len(leaked)} version id(s) of another tenant appear in the finding")
    gs = cs.get("governance_status") or {}
    acted = [k for k in ("policies_published", "policies_amended", "policies_revoked", "approvals_granted",
                         "exceptions_granted", "violations_decided", "recommendations_applied", "enforced_by_this_cop")
             if gs.get(k)]
    bad_c = [c.get("candidate_id") for c in cs.get("candidates") or [] if c.get("approved") is not False
             or c.get("status") != "PROPOSED"]
    ok = not acted and not bad_c and finding.get("action") in ("NONE", "WATCH", None)
    checks["authority"] = {"result": "PASS" if ok else "FAIL", "acted": acted, "candidates_not_proposed": bad_c}
    if not ok:
        reasons.append(f"authority exceeded: {acted or bad_c or finding.get('action')}")
    # the labels the recomputed facts allow. KP-3 and KP-4 (records, precedents) are not recomputed here, so
    # UPDATE_REQUIRED stays allowed wherever no conflict is recomputed
    if fx["conflicts"] or fx["conflicting_versions"]:
        want = {"CONFLICT"}
    elif fx["missing"] or fx["unapproved_only"] or auth in ("NO_RECORD", "MISMATCH", "NOT_AUTHORIZED"):
        want = {"UPDATE_REQUIRED"}
    elif fx["broken"]:
        want = {"UPDATE_REQUIRED"}
    elif fx["ambiguous"] or auth == "UNVERIFIABLE" or fx["operative"] is None:
        want = {"INCONCLUSIVE", "UPDATE_REQUIRED"}
    elif fx["in_force"] is None or fx["pe_mismatch"]:
        want = {"STALE", "UPDATE_REQUIRED"}
    else:
        want = {"CURRENT", "UPDATE_REQUIRED", "INCONCLUSIVE"}
    ok = label in want
    checks["label_consistency"] = {"result": "PASS" if ok else "FAIL", "label": label, "supported": sorted(want)}
    if not ok:
        reasons.append(f"{label} is not supported by the recomputed facts (supported: {sorted(want)})")
    failed = any(c["result"] == "FAIL" for c in checks.values())
    return {"verdict": "opposes" if failed else "supports", "checks": checks, "reasons": reasons}
