"""Independent verification of an Agent Lifecycle Management reading (packages/agent_lifecycle_management/DECISIONS.md
D-AL17).

The verifier must not trust the COP's own classification (as Workflow Orchestration's U-WO11). This module therefore
shares no code with the package's interpreter (`al_registry`, `al_configuration`, `_al1` .. `_al4`, `al_label`) and
imports nothing from the runtime. It reads only:

- the raw rows of the estate (`case.rows`): the case session's rows and this operator's earlier sessions, grouped
  here by session_id, with the session start taken as its earliest occurred_at,
- the agent_registry artifact as supplied to the case, parsed here (a record with an agents list, each entry naming
  its agent; approved_changes naming agent, field and value), with its provenance and every approval checked here
  against the reference_trust configuration supplied to the case (revision 2, purvi 2026-11-29, U-AL1, U-AL2), and
- the claims in the finding (its `cop_specific.questions`, or the assess_lifecycle_questions tool result) and its label.

It derives the lifecycle facts on its own and compares them with what the finding claims. A fact it cannot derive is
UNKNOWN, never a pass. The rules applied are the approved ones (D-AL4 to D-AL8); nothing here adds a threshold:
- the agent is the operator named by the session's rows (operator_username, else operator_email);
- rows the collectors dispute (collectors_agree false) never count;
- a value is approved when it is in the entry's declared list or an approved change of this agent names it; it is
  unapproved when the entry declares a list that does not hold it and no approved change names it;
- a value is new when this operator has an earlier session and no earlier session carries it;
- an organizational mismatch is an org_id or team_id the entry declares that the session's latest value differs from;
- revision 2: a registry is verified only when it carries agent_registry/1 provenance whose (source, provider) the
  trust configuration lists and whose approver it lists, effective on the approval date, independent and not the
  agent, with the session inside the registry's effective period; an unverified registry supports no substantive
  label. An approved change counts only when its approver is listed as a change approver (for the field, when
  fields are listed) on its approval date, independent, not the agent, and the approval is dated on or before the
  session; an unverified approval approves nothing and makes the value undetermined, never unapproved.
"""
import json

# who is not an independent approver: the prefixes the approved approval rule names (DECISIONS.md D-AL22), restated
# here so that no code is shared with the interpreter
NOT_INDEPENDENT = ("cop:", "gateway", "system", "auto", "runtime")
# a COP is never an independent approver either: the eighteen COP names (cops/specs.py), restated
COPS = ("workflow_orchestration", "runtime_monitoring", "anomaly_detection", "context_memory", "interaction_discovery",
        "incident_response", "classification_tagging", "policy_enforcement", "risk_mitigation", "resource_management",
        "governance_intelligence", "behavior_analytics", "recovery_resilience", "workload_optimization",
        "audit_traceability", "knowledge_policy_management", "agent_lifecycle_management", "governance_architecture")

CHECKS = ("identity", "registry_entry", "unapproved", "new_values", "label_consistency")
# the dimension, the observable fields that carry it (in order of preference) and the entry list that approves it
DIMENSIONS = (("mcp_servers", ("mcp_server",), "approved_mcp_servers"),
              ("model", ("model",), "approved_models"),
              ("permission_mode", ("permission_mode",), "approved_permission_modes"),
              ("tool_version", ("tool_version",), "approved_versions"),
              ("machine", ("machine_id", "hostname"), "approved_devices"))
APPROVAL_KEYS = ("approved_versions", "approved_models", "approved_mcp_servers", "approved_devices",
                 "approved_permission_modes", "org_id", "team_id")


def _present(v):
    return v is not None and v != ""


def _undisputed(rows):
    return [r for r in rows if r.get("collectors_agree") is not False]


def _operator(rows):
    for r in rows:
        for k in ("operator_username", "operator_email"):
            if _present(r.get(k)):
                return r[k]
    return None


def _sessions(rows):
    by = {}
    for r in rows:
        sid = r.get("session_id")
        if sid:
            by.setdefault(sid, []).append(r)
    return by


def _start(rows):
    ts = [str(r.get("occurred_at")) for r in rows if _present(r.get("occurred_at"))]
    return min(ts) if ts else ""


def _value(r, fields):
    for f in fields:
        if _present(r.get(f)):
            return str(r[f])
    return None


def _values(rows, fields):
    return sorted({v for v in (_value(r, fields) for r in rows) if v is not None})


def _latest(rows, key):
    rs = sorted((r for r in rows if _present(r.get(key))), key=lambda r: (str(r.get("occurred_at") or ""),
                                                                           r.get("sequence_num") or 0))
    return str(rs[-1][key]) if rs else None


def _date(v):
    v = str(v or "")
    return v[:10] if len(v) >= 10 and v[4] == "-" and v[7] == "-" and v[:4].isdigit() else None


def _holds(period, day):
    if not isinstance(period, dict) or not _date(period.get("from")) or day is None:
        return False
    to = period.get("to")
    if to not in (None, "") and not _date(to):
        return False
    return day >= _date(period["from"]) and (to in (None, "") or day < _date(to))


def _independent(who, agent):
    w = str(who or "").strip().lower()
    return bool(w) and not w.startswith(NOT_INDEPENDENT) and w not in COPS and who != agent


def _trust(trust, day):
    """The reference_trust configuration's references, or None when it is not a usable record."""
    t = trust if isinstance(trust, dict) else None
    if not t or t.get("contract") != "reference_trust" or str(t.get("version")) != "1":
        return None
    if not all(_present(t.get(k)) for k in ("source", "provider", "approved_by", "approved_at")):
        return None
    if not _holds(t.get("effective_period"), day) or not _independent(t["approved_by"], None):
        return None
    return t["references"] if isinstance(t.get("references"), dict) else None


def _listed(people, who, day, field=None):
    for p in people if isinstance(people, list) else []:
        if not isinstance(p, dict) or p.get("identity") != who or not _holds(p.get("effective_period"), day):
            continue
        fs = p.get("fields")
        if field is not None and isinstance(fs, list) and field not in fs and not any(
                field in flds or field == d for d, flds, _ in DIMENSIONS if d in fs):
            continue
        return True
    return False


def registry_verified(reg, trust, day, agent):
    refs = _trust(trust, day)
    if refs is None or not isinstance(refs.get("agent_registry"), dict):
        return False
    t = refs["agent_registry"]
    if reg.get("contract") != "agent_registry" or str(reg.get("version")) != "1":
        return False
    if not all(_present(reg.get(k)) for k in ("source", "provider", "approved_by", "approved_at")):
        return False
    if not any(isinstance(x, dict) and x.get("source") == reg["source"] and x.get("provider") == reg["provider"]
               for x in t.get("sources") or []):
        return False
    at = _date(reg["approved_at"])
    return (at is not None and _listed(t.get("approvers"), reg["approved_by"], at)
            and _independent(reg["approved_by"], agent) and _holds(reg.get("effective_period"), day))


def change_verified(c, trust, day, agent):
    refs = _trust(trust, day) or {}
    t = refs.get("agent_registry") if isinstance(refs.get("agent_registry"), dict) else {}
    who, at = c.get("approved_by"), _date(c.get("approved_at"))
    return (_present(who) and at is not None and day is not None and at <= day
            and _listed(t.get("change_approvers"), who, at, c["change"]["field"]) and _independent(who, agent))


def registry_facts(reg, agent, trust=None, day=None):
    """status MISSING, INVALID, UNVERIFIED, CONFLICTING, NOT_REGISTERED or REGISTERED, with the entry and this
    agent's verified and unverified approvals."""
    if not reg:
        return {"status": "MISSING"}
    if not isinstance(reg, dict) or not isinstance(reg.get("agents"), list):
        return {"status": "INVALID"}
    if any(not isinstance(e, dict) or not _present(e.get("agent")) for e in reg["agents"]):
        return {"status": "INVALID"}
    ch = reg.get("approved_changes", [])
    if not isinstance(ch, list) or any(not isinstance(c, dict) or not isinstance(c.get("change"), dict)
                                       or not _present(c.get("agent")) or not _present(c["change"].get("field"))
                                       or not _present(c["change"].get("value")) for c in ch):
        return {"status": "INVALID"}
    if not registry_verified(reg, trust, day, agent):
        return {"status": "UNVERIFIED"}
    if agent is None:
        return {"status": "NO_AGENT"}
    mine = [e for e in reg["agents"] if e["agent"] == agent]
    own = [c for c in ch if c["agent"] == agent]
    approvals = [(c["change"]["field"], str(c["change"]["value"])) for c in own if change_verified(c, trust, day, agent)]
    unverified = [(c["change"]["field"], str(c["change"]["value"])) for c in own
                  if not change_verified(c, trust, day, agent)]
    if not mine:
        return {"status": "NOT_REGISTERED", "approvals": approvals, "unverified": unverified}
    if len({json.dumps(e, sort_keys=True, default=str) for e in mine}) > 1:
        return {"status": "CONFLICTING"}
    return {"status": "REGISTERED", "entry": mine[0], "approvals": approvals, "unverified": unverified}


def configuration_facts(case, agent, reg):
    """Per dimension: values, new values and unapproved values, derived from the raw rows and the registry."""
    sessions = _sessions(case.rows or [])
    mine = _undisputed(sessions.get(case.session_id, []))
    start = _start(sessions.get(case.session_id, []))
    prior = [rs for sid, rs in sessions.items() if sid != case.session_id and agent is not None
             and _operator(rs) == agent and _start(rs) < start]
    earlier = [r for rs in prior for r in _undisputed(rs)]
    entry = reg.get("entry") or {}
    out = {}
    for dim, fields, key in DIMENSIONS:
        cur = _values(mine, fields)
        before = set(_values(earlier, fields))
        names = {dim, *fields}
        ok = {v for f, v in reg.get("approvals", []) if f in names}
        unv = {v for f, v in reg.get("unverified", []) if f in names}
        declared = isinstance(entry.get(key), list)
        allowed = {str(x) for x in entry.get(key) or []}
        new = sorted(v for v in cur if prior and v not in before)
        approved = sorted(v for v in cur if (declared and v in allowed) or v in ok)
        out[dim] = {"values": cur, "new": new,
                    "unapproved": sorted(v for v in cur if declared and v not in allowed and v not in ok
                                         and v not in unv),
                    "approved": approved,
                    # not approved and not shown unapproved: an unverified approval (declared or new), or no list
                    # and new or no history
                    "undetermined": sorted(v for v in cur if v not in approved and (
                        (v in unv and (declared or not prior or v in new))
                        or (not declared and v not in unv and (not prior or v in new)))),
                    "declared": declared}
    org = {k: (entry.get(k), _latest(mine, k)) for k in ("org_id", "team_id")}
    mismatch = sorted(k for k, (d, o) in org.items() if _present(d) and o is not None and str(d) != o)
    return out, mismatch, len(prior)


def _claims(finding, tool_calls):
    """The answers and bases the finding states: its own questions, else the assess_lifecycle_questions result."""
    q = ((finding or {}).get("cop_specific") or {}).get("questions") or {}
    if q:
        return {k: {"outcome": v.get("answer"), "basis": v.get("basis") or {}} for k, v in q.items()}, "finding"
    for c in reversed(list(tool_calls.values()) if isinstance(tool_calls, dict) else tool_calls or []):
        r = c.get("result")
        if isinstance(r, str):
            try:
                r = json.loads(r)
            except ValueError:
                r = None
        if c.get("tool") == "assess_lifecycle_questions" and isinstance(r, dict) and r.get("questions"):
            return {k: {"outcome": (v.get("answer") or {}).get("outcome"),
                        "basis": (v.get("answer") or {}).get("basis") or {}} for k, v in r["questions"].items()}, \
                "tool_result"
    return {}, None


def verify(case, finding, label, tool_calls=None):
    """Compare the finding with the facts derived here: per-check results and an overall verdict (supports, opposes
    or unknown) with the reasons. The label is checked against the facts; it is never used to derive them."""
    s = getattr(case, "session", None) if case is not None else None
    if s is None:
        return {"verdict": "unknown", "checks": {}, "reasons": ["no case session: the lifecycle facts cannot be derived"]}
    rows = (_sessions(case.rows or []).get(case.session_id) or [])
    agent = _operator(rows)
    day = _date(_start(rows))
    art = case.artifacts or {}
    reg = registry_facts(art.get("agent_registry"), agent, art.get("reference_trust"), day)
    conf, mismatch, history = configuration_facts(case, agent, reg)
    q, src = _claims(finding, tool_calls)
    checks, reasons = {}, []

    def put(name, ok, why):
        checks[name] = {"result": "PASS" if ok is True else "FAIL" if ok is False else "UNKNOWN", "detail": why}
        if ok is False:
            reasons.append(f"{name}: {why}")

    b1 = (q.get("AL-1") or {}).get("basis") or {}
    o1 = (q.get("AL-1") or {}).get("outcome")
    claimed_status = (b1.get("registry") or {}).get("status")
    status_ok = None
    if claimed_status is not None:
        want = {"INVALID": "UNTRUSTED", "UNVERIFIED": "UNTRUSTED"}.get(reg["status"], reg["status"])
        status_ok = claimed_status == want
    out_ok = None if o1 is None else (o1 == "NOT_REGISTERED") == (reg["status"] == "NOT_REGISTERED")
    if o1 in ("REGISTERED", "ORGANIZATION_MISMATCH") and reg["status"] != "REGISTERED":
        out_ok = False
    if o1 == "INCONCLUSIVE":
        out_ok = reg["status"] not in ("NOT_REGISTERED",) or agent is None
    if "operator" in b1 or claimed_status is not None or o1 is not None:
        ok = (b1.get("operator") == agent if "operator" in b1 else None)
        parts = [x for x in (ok, status_ok, out_ok) if x is not None]
        put("identity", all(parts) if parts else None,
            f"derived operator {agent}, registry {reg['status']}; finding says operator {b1.get('operator')}, "
            f"registry {claimed_status}, AL-1 {o1}")
    else:
        put("identity", None, "the finding states no identity")
    if reg["status"] == "REGISTERED" and b1.get("entry") is not None:
        e, c = reg["entry"], b1["entry"]
        diff = [k for k in APPROVAL_KEYS if (e.get(k) if k in e else None) != (c.get(k) if k in c else None)]
        put("registry_entry", not diff, "the entry's approvals match" if not diff else
            f"the finding's entry differs from the registry on {', '.join(diff)}")
    elif reg["status"] == "REGISTERED":
        put("registry_entry", False if o1 in ("NOT_REGISTERED",) else None, "the finding states no entry")
    else:
        put("registry_entry", None if b1.get("entry") is None else False,
            f"no single registry entry ({reg['status']}); finding states "
            + ("none" if b1.get("entry") is None else "one"))
    claimed = {}
    for qid in ("AL-2", "AL-3"):
        claimed.update(((q.get(qid) or {}).get("basis") or {}).get("configuration") or {})
    if reg["status"] != "REGISTERED":
        put("unapproved", None, f"no entry to compare with ({reg['status']})")
        put("new_values", None if not claimed else all(sorted(claimed[d].get("new") or []) == conf[d]["new"]
                                                       for d in claimed if d in conf),
            "new values derived " + json.dumps({d: c["new"] for d, c in conf.items() if c["new"]}))
    elif not claimed:
        put("unapproved", None, "the finding states no configuration")
        put("new_values", None, "the finding states no configuration")
    else:
        bad = [d for d in claimed if d in conf and sorted(claimed[d].get("unapproved") or []) != conf[d]["unapproved"]]
        put("unapproved", not bad, "derived unapproved " + json.dumps({d: c["unapproved"] for d, c in conf.items()
                                                                     if c["unapproved"]})
            + ("" if not bad else "; the finding differs on " + ", ".join(bad)))
        badn = [d for d in claimed if d in conf and sorted(claimed[d].get("new") or []) != conf[d]["new"]]
        put("new_values", not badn, "derived new " + json.dumps({d: c["new"] for d, c in conf.items() if c["new"]})
            + ("" if not badn else "; the finding differs on " + ", ".join(badn)))
    unapproved = {d: c["unapproved"] for d, c in conf.items() if c["unapproved"]}
    approved_new = {d: [v for v in c["new"] if v in c["approved"]] for d, c in conf.items()}
    approved_new = {d: v for d, v in approved_new.items() if v}
    open_new = {d: [v for v in c["new"] if v not in c["approved"]] for d, c in conf.items() if not c["declared"]}
    open_new = {d: v for d, v in open_new.items() if v}
    undetermined = {d: c["undetermined"] for d, c in conf.items() if c["undetermined"]}
    why = None
    if label in (None, "INCONCLUSIVE"):
        put("label_consistency", None, "no substantive label to check")
    else:
        if agent is None:
            why = f"{label}, but the session names no operator"
        elif reg["status"] in ("MISSING", "INVALID", "CONFLICTING"):
            why = f"{label}, but there is no single valid registry entry ({reg['status']})"
        elif reg["status"] == "UNVERIFIED":
            why = f"{label}, but the registry's provenance is not verified against the trust configuration"
        elif reg["status"] == "NOT_REGISTERED":
            why = None if label == "NEW" else f"{label}, but the agent has no registry entry"
        elif label == "NEW":
            why = "NEW, but the agent has a registry entry"
        elif unapproved or mismatch:
            why = None if label == "DRIFTED" else (f"{label}, but values outside the registry are derived: "
                                                    f"{json.dumps(unapproved)} {mismatch}")
        elif label == "DRIFTED":
            why = "DRIFTED, but no value outside the registry and no organizational mismatch is derived"
        elif label == "CHANGED" and not approved_new:
            why = "CHANGED, but no new approved value is derived"
        elif label == "UNCHANGED" and approved_new:
            why = f"UNCHANGED, but new approved values are derived: {json.dumps(approved_new)}"
        elif label == "UNCHANGED" and open_new:
            why = f"UNCHANGED, but new values no list or approval covers are derived: {json.dumps(open_new)}"
        elif label in ("CHANGED", "UNCHANGED") and undetermined:
            why = (f"{label}, but values whose approval is not verified or not declared are derived: "
                   f"{json.dumps(undetermined)}")
        put("label_consistency", why is None, why or f"{label} is consistent with the derived lifecycle facts")
    res = [c["result"] for c in checks.values()]
    verdict = "opposes" if "FAIL" in res else "supports" if "PASS" in res else "unknown"
    return {"verdict": verdict, "checks": checks, "reasons": reasons, "claims_from": src,
            "facts": {"agent": agent, "registry": reg["status"], "configuration": conf, "organization_mismatch": mismatch,
                      "history_sessions": history}}
