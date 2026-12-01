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


def _trusted_ref(trust, day, name):
    """A reference of a well-formed, effective reference_trust/1 approved by an independent reviewer; None
    otherwise."""
    from .memory import independent_reviewer
    if not isinstance(trust, dict) or trust.get("contract") != "reference_trust" or str(trust.get("version")) != "1":
        return None
    if not independent_reviewer(trust.get("approved_by")) or not _holds(trust.get("effective_period"), day):
        return None
    ref = (trust.get("references") or {}).get(name)
    return ref if isinstance(ref, dict) else None


def _listed(ref, who, at, subject):
    from .memory import independent_reviewer
    return bool(isinstance(who, str) and who.strip() and at and independent_reviewer(who) and who != subject and any(
        isinstance(p, dict) and p.get("identity") == who and _holds(p.get("effective_period"), at)
        for p in (ref or {}).get("approvers") or []))


def _live(e, day):
    eff = _day(e.get("effective") or e.get("effective_from"))
    exp = _day(e.get("expires") or e.get("effective_to"))
    return bool(eff and day and eff <= day and not (exp and exp <= day))


def _applicability(art, tenant, agent, pid, day):
    """agent_policy_mapping/1 restated (U-KP2): 'YES', 'NO' or None (unresolved), and the agent's groups."""
    m = _plain(art.get("agent_policy_mapping")) if art.get("agent_policy_mapping") else None
    if not isinstance(m, dict) or not agent or not pid or (m.get("tenant_id") and m.get("tenant_id") != tenant):
        return None, set()
    ref = _trusted_ref(art.get("reference_trust"), day, "agent_policy_mapping")
    if ref is None or not any(isinstance(x, dict) and x.get("source") == m.get("source") and m.get("source")
                              and x.get("provider") == m.get("provider") for x in ref.get("sources") or []):
        return None, set()

    def ok(e):
        if e.get("tenant_id") and e.get("tenant_id") != tenant:
            return False
        at = _day(e.get("authorized_at")) or _day(e.get("effective") or e.get("effective_from"))
        return _live(e, day) and _listed(ref, e.get("authorized_by"), at, agent)
    groups = {str(g.get("group")) for g in m.get("memberships") or []
              if isinstance(g, dict) and g.get("agent") == agent and g.get("group") and ok(g)}
    says = {e["applies"] for e in m.get("mappings") or [] if isinstance(e, dict) and str(e.get("policy_id")) == pid
            and isinstance(e.get("applies"), bool) and ok(e)
            and ((e.get("subject_type") == "agent" and e.get("subject") == agent)
                 or (e.get("subject_type") == "group" and str(e.get("subject")) in groups))}
    if says == {True}:
        return "YES", groups
    if says == {False}:
        return "NO", groups
    return None, groups


def _records(store, tenant, day, trust, agent, held):
    """Record problems restated (D-KP12, U-KP1, U-KP3): (improper ids, unverifiable) for exceptions, overrides
    and declared supersessions. Override effects are never read."""
    ref = _trusted_ref(trust, day, "policy_store")
    bad, unverifiable = set(), False

    def grant(who, at, subject):
        nonlocal unverifiable
        if ref is None:
            unverifiable = True
            return True
        return _listed(ref, who, at, subject)
    for e in store.get("exceptions") or []:
        if not isinstance(e, dict):
            continue
        frm, to = _day(e.get("valid_from")), _day(e.get("valid_to") or e.get("valid_until"))
        by = e.get("granted_by")
        if not (by and frm and str(e.get("justification") or "").strip()) or (to and to <= frm) \
                or not grant(by, frm, e.get("principal") or agent):
            bad.add(f"exception:{e.get('exception_id')}")
    st_t = store.get("tenant_id")
    for o in store.get("overrides") or []:
        if not isinstance(o, dict):
            continue
        sc = o.get("scope") if isinstance(o.get("scope"), dict) else {}
        if (sc.get("tenant_id") or st_t) and (sc.get("tenant_id") or st_t) != tenant:
            continue
        frm, to, gat = _day(o.get("valid_from")), _day(o.get("valid_until") or o.get("valid_to")), _day(o.get("granted_at"))
        okk = all(o.get(k) for k in ("subject", "policy_id", "rule", "scope")) and frm and to and gat \
            and to > frm and str(o.get("justification") or "").strip() and o.get("granted_by") \
            and grant(o.get("granted_by"), gat, o.get("subject"))
        if okk and any(o.get(k) for k in ("revoked_at", "revoked_by", "revocation_justification")):
            rat = _day(o.get("revoked_at"))
            okk = bool(rat and o.get("revoked_by") and str(o.get("revocation_justification") or "").strip()
                       and rat >= frm and rat >= gat and grant(o.get("revoked_by"), rat, o.get("subject")))
        if not okk:
            bad.add(f"override:{o.get('override_id')}")
    for vid, x in held.items():
        if not x["by"]:
            continue
        for t in x["sup"]:
            if t not in held or (held[t]["eff"] or "") > (x["eff"] or ""):
                bad.add(f"supersession:{vid}")
    return bad, unverifiable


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
    def tenant_of(v):
        return ((v.get("scope") if isinstance(v.get("scope"), dict) else {}).get("tenant_id")) or st_t
    own = [v for v in store["versions"] if isinstance(v, dict) and v.get("version")
           and tenant_of(v) in (None, case.tenant_id)]
    pids = {str(v.get("policy_id") or store.get("policy_id")) for v in own if v.get("policy_id") or store.get("policy_id")}
    pid = next(iter(pids)) if len(pids) == 1 else None
    applies, groups = _applicability(art, case.tenant_id, agent, pid, day)
    mine, other, held, unresolved = [], set(), {}, False
    for v in store["versions"]:
        if not isinstance(v, dict) or not v.get("version"):
            continue
        sc = v.get("scope") if isinstance(v.get("scope"), dict) else {}
        t = sc.get("tenant_id") or st_t
        if t and t != case.tenant_id:
            other.add(str(v["version"]))
            continue
        ag = [str(a) for a in sc.get("agents") or []] if isinstance(sc.get("agents"), list) else []
        gr = [str(g) for g in sc.get("groups") or []] if isinstance(sc.get("groups"), list) else []
        x = {"v": v, "id": str(v["version"]), "eff": _day(v.get("effective") or v.get("effective_from")),
             "exp": _day(v.get("expires") or v.get("effective_to")), "agent_scoped": bool(ag or gr),
             "by": v.get("approved_by") if isinstance(v.get("approved_by"), str) and v["approved_by"].strip()
             else None, "sup": [str(i) for i in (v.get("supersedes") if isinstance(v.get("supersedes"), list)
                                                 else [v.get("supersedes")] if v.get("supersedes") else [])]}
        held[x["id"]] = x
        if ag or gr:
            # U-KP2: an agent- or group-scoped version applies only through a verified mapping
            if applies is None:
                if x["by"]:
                    unresolved = True
                continue
            if applies == "NO" or not (agent in ag or set(gr) & groups):
                continue
        mine.append(x)
    live = [x for x in mine if x["by"] and x["eff"] and x["eff"] <= day and not (x["exp"] and x["exp"] <= day)]
    ambiguous = len({x["agent_scoped"] for x in live}) > 1 or (agent is None and any(x["agent_scoped"] for x in live)) \
        or (unresolved and any(x["eff"] and x["eff"] <= day for x in held.values() if x["agent_scoped"] and x["by"]))
    in_force, conflicting, sup_conflict = None, [], False
    if len(pids) > 1:
        ambiguous = True
    if live and not ambiguous:
        ids = {x["id"]: x for x in live}
        gone = {t for x in live for t in x["sup"] if t in ids}
        sup_conflict = any(ids[t]["eff"] > x["eff"] for x in live for t in x["sup"] if t in ids)
        rest = [x for x in live if x["id"] not in gone]
        if sup_conflict or not rest:
            sup_conflict = True
        else:
            top = max(x["eff"] for x in rest)
            tops = [x for x in rest if x["eff"] == top]
            if len({json.dumps(_rules(x["v"]), sort_keys=True) for x in tops}) > 1:
                conflicting = sorted(x["id"] for x in tops)
            else:
                in_force = sorted(tops, key=lambda x: x["id"])[-1]
    expired = sorted((x for x in mine if x["by"] and x["eff"] and x["exp"] and x["exp"] <= day),
                     key=lambda x: (x["eff"], x["id"]))
    operative = in_force or (expired[-1] if not live and expired else None)
    if ambiguous or sup_conflict:
        operative = None
    bad, unverifiable = _records(store, case.tenant_id, day, art.get("reference_trust"), agent, held)
    out = {"store": store, "day": day, "agent": agent, "other_tenant": other, "applicable": mine,
           "supersession_conflict": sup_conflict, "multiple_policies": len(pids) > 1,
           "improper_records": bad, "records_unverifiable": unverifiable,
           "unapproved_only": bool(mine) and not any(x["by"] for x in mine),
           "missing": not ambiguous and not sup_conflict and not [x for x in mine if x["eff"] is None
                                                                   or x["eff"] <= day],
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


def _change_problems(q):
    """KP-3's change records (authorisation records of superseding versions), not restated here."""
    b3 = (q.get("KP-3") or {}).get("basis") or {}
    return any(c.get("problems") for c in b3.get("changes") or [])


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
    # KP-3 records (exceptions, overrides, declared supersessions) restated: an improper record must not be
    # reported as properly recorded, nor a proper set as improper when the grantors could be verified
    a3 = (q.get("KP-3") or {}).get("answer")
    if a3 is None:
        checks["records"] = {"result": "NOT_CHECKED"}
    else:
        bad3 = fx["improper_records"]
        ok = not ((bad3 and a3 in ("PROPERLY_RECORDED", "NOTHING_TO_ASSESS"))
                  or (not bad3 and not fx["records_unverifiable"] and a3 == "IMPROPERLY_RECORDED"
                      and not _change_problems(q)))
        checks["records"] = {"result": "PASS" if ok else "FAIL", "recomputed_improper": sorted(bad3), "claimed": a3}
        if not ok:
            reasons.append(f"records recomputed improper {sorted(bad3)}, KP-3 claims {a3}")
    # the labels the recomputed facts allow. KP-4 (precedents) and the change records are not recomputed here, so
    # UPDATE_REQUIRED stays allowed wherever no conflict is recomputed
    if fx["conflicts"] or fx["conflicting_versions"]:
        want = {"CONFLICT"}
    elif fx["missing"] or fx["unapproved_only"] or auth in ("NO_RECORD", "MISMATCH", "NOT_AUTHORIZED"):
        want = {"UPDATE_REQUIRED"}
    elif fx["broken"]:
        want = {"UPDATE_REQUIRED"}
    elif fx["ambiguous"] or fx["supersession_conflict"] or fx["multiple_policies"] or auth == "UNVERIFIABLE" \
            or fx["operative"] is None:
        want = {"INCONCLUSIVE", "UPDATE_REQUIRED"}
    elif fx["in_force"] is None or fx["pe_mismatch"]:
        want = {"STALE", "UPDATE_REQUIRED"}
    else:
        want = {"CURRENT", "UPDATE_REQUIRED", "INCONCLUSIVE"}
    if fx["improper_records"] and want != {"CONFLICT"}:
        want = {"UPDATE_REQUIRED"}
    ok = label in want
    checks["label_consistency"] = {"result": "PASS" if ok else "FAIL", "label": label, "supported": sorted(want)}
    if not ok:
        reasons.append(f"{label} is not supported by the recomputed facts (supported: {sorted(want)})")
    failed = any(c["result"] == "FAIL" for c in checks.values())
    return {"verdict": "opposes" if failed else "supports", "checks": checks, "reasons": reasons}
