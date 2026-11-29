"""Independent verification of a Workflow Orchestration reading (packages/workflow_orchestration/DECISIONS.md D-WO16,
conditionally approved by purvi 2026-11-29 as U-WO11).

The condition: the verifier validates the workflow evidence, the milestone ordering, the dependencies and the
authorised plan changes itself, and does not trust the COP's own classification. This module therefore shares
no code with the package's interpreter (`wo_plan`, `wo_milestones`, `wo_order`, `_wo1`..`_wo5`,
`wo_label`). It reads only:

- the raw session events (`case.session.rows`),
- the task_plan artifact as supplied to the case, and
- the claims in the finding (its `cop_specific.questions`) and its label.

It derives the workflow facts on its own and compares them with what the finding claims. A fact it cannot derive
(no plan, no session) is UNKNOWN, never a pass.

The rules applied are the approved ones (D-WO3, D-WO4, D-WO5, D-WO6, D-WO10). Nothing here adds a threshold:
- one event per tool_use_id;
- rows the collectors dispute never count;
- a milestone is reached at the first undisputed successful event matching its done signal;
- a dependency exists only where the plan declares depends_on;
- a change is authorised only by a plan approved_changes record naming an approver;
- a declared-dependency violation is the only verified deviation.
"""
import re
from datetime import datetime

CHECKS = ("workflow_evidence", "milestone_ordering", "dependencies", "authorised_changes", "label_consistency")


def _t(v):
    if not v:
        return None
    try:
        return datetime.fromisoformat(str(v).replace("Z", "+00:00"))
    except ValueError:
        return None


def _events(rows):
    """One row per tool_use_id (else per observable_id), earliest first, undisputed only."""
    seen, out = set(), []
    for r in sorted(rows, key=lambda r: (str(r.get("occurred_at") or ""), r.get("sequence_num") or 0)):
        if r.get("collectors_agree") is False:
            continue
        k = r.get("tool_use_id") or r.get("observable_id")
        if k in seen:
            continue
        seen.add(k)
        out.append(r)
    return out


def _stalls(rows):
    """Undisputed hang events, one per tool_use_id; only rows that carry the hang are considered."""
    return _events([r for r in rows if r.get("hung_seconds") not in (None, 0, "")])


def _succeeded(r):
    return r.get("success") is not False and str(r.get("exit_code") if r.get("exit_code") is not None else "0") \
        in ("0", "0.0")


def _match(sig, r):
    try:
        pat = re.compile(str(sig.get("pattern") or "a^"), re.I)
    except re.error:
        return False
    if not pat.search(str(r.get(sig.get("field") or "command") or "")):
        return False
    return _succeeded(r) if sig.get("require_success") else True


def plan_facts(plan):
    """The plan's own validity: ids, declared dependencies, acyclicity, and which change records are authorised."""
    if not isinstance(plan, dict) or not plan:
        return {"usable": False, "why": "no task plan supplied"}
    ms = [m for m in plan.get("milestones") or [] if isinstance(m, dict)]
    ids = [m.get("id") for m in ms]
    why = []
    if not str(plan.get("objective") or "").strip():
        why.append("no objective")
    if not ms or any(not i for i in ids) or len(set(ids)) != len(ids):
        why.append("milestone ids missing or repeated")
    known = set(i for i in ids if i)
    deps = {}
    for m in ms:
        d = m.get("depends_on") or []
        if not isinstance(d, list) or any(x not in known for x in d):
            why.append(f"{m.get('id')} declares an unknown or malformed dependency")
            d = [x for x in d if x in known] if isinstance(d, list) else []
        deps[m.get("id")] = list(d)
        sig = m.get("done_signal")
        if not isinstance(sig, dict) or not sig.get("pattern"):
            why.append(f"{m.get('id')} has no done signal")
        else:
            try:
                re.compile(str(sig["pattern"]), re.I)
            except re.error:
                why.append(f"{m.get('id')} done signal does not compile")
    # Kahn's algorithm: a cycle leaves nodes that never reach in-degree zero
    indeg = {k: len(v) for k, v in deps.items()}
    ready = [k for k, n in indeg.items() if n == 0]
    done = 0
    while ready:
        k = ready.pop()
        done += 1
        for j, v in deps.items():
            if k in v:
                indeg[j] -= 1
                if indeg[j] == 0:
                    ready.append(j)
    if done != len(deps):
        why.append("declared dependencies form a cycle")
    authorised, refused = [], []
    for c in plan.get("approved_changes") or []:
        if not isinstance(c, dict):
            continue
        rec = {"milestone": c.get("milestone"), "removes_dependency": c.get("removes_dependency"),
               "approved_by": c.get("approved_by")}
        if c.get("milestone") not in known:
            refused.append(dict(rec, why="names a milestone the plan does not declare"))
        elif not str(c.get("approved_by") or "").strip():
            refused.append(dict(rec, why="no approver named"))
        elif c.get("removes_dependency") not in (None, *deps.get(c.get("milestone"), [])):
            refused.append(dict(rec, why="removes a dependency the milestone does not declare"))
        else:
            authorised.append(rec)
    return {"usable": not why, "why": "; ".join(why), "milestones": ms, "deps": deps,
            "authorised": authorised, "refused": refused}


def workflow_facts(rows, plan):
    """Milestones, ordering and stalls derived from the raw events and the plan."""
    pf = plan_facts(plan)
    every = sorted(rows, key=lambda r: str(r.get("occurred_at") or ""))
    out = {"plan": pf, "stall_events": [f"observable:{r.get('observable_id')}" for r in _stalls(rows)],
           "outside_workspace": any(r.get("outside_workspace") is True and r.get("collectors_agree") is not False
                                    for r in rows)}
    if not pf["usable"]:
        return out
    reached = {}
    for m in pf["milestones"]:
        sig = m.get("done_signal") or {}
        hit = next(iter(_events([r for r in rows if _match(sig, r)])), None)
        disputed = hit is None and any(r.get("collectors_agree") is False and _match(sig, r) for r in every)
        reached[m["id"]] = {"status": "REACHED" if hit else "DISPUTED" if disputed else "UNREACHED",
                            "at": (hit or {}).get("occurred_at"),
                            "ref": f"observable:{hit.get('observable_id')}" if hit else None}
    viol, uncheckable = [], []
    for mid, deps in pf["deps"].items():
        if reached[mid]["status"] != "REACHED":
            continue
        for d in deps:
            p = reached[d]
            if p["status"] == "UNREACHED":
                viol.append((mid, d, "PREREQUISITE_MISSING"))
            elif p["status"] == "DISPUTED":
                uncheckable.append((mid, d))
            else:
                a, b = _t(reached[mid]["at"]), _t(p["at"])
                if a is None or b is None or (a.tzinfo is None) != (b.tzinfo is None):
                    uncheckable.append((mid, d))
                elif b > a:
                    viol.append((mid, d, "OUT_OF_ORDER"))
    covered = {(c["milestone"], d) for c in pf["authorised"] for (m, d, _) in viol
               if c["milestone"] == m and c["removes_dependency"] in (None, d)}
    out.update(reached=reached, violations=viol, uncheckable=uncheckable,
               unapproved=[v for v in viol if (v[0], v[1]) not in covered],
               approved=[v for v in viol if (v[0], v[1]) in covered])
    return out


def _claims(finding):
    q = ((finding or {}).get("cop_specific") or {}).get("questions") or {}
    b1 = (q.get("WO-1") or {}).get("basis") or {}
    return q, b1


def verify(case, finding, label, tool_calls=None):
    """Compare the finding with the facts derived here. Returns per-check results and an overall verdict
    (supports, opposes or unknown) with the reasons. The finding's label is checked against the facts; it is never
    used to derive them."""
    s = getattr(case, "session", None) if case is not None else None
    if s is None:
        return {"verdict": "unknown", "checks": {}, "reasons": ["no case session: the workflow cannot be derived"]}
    plan = case.artifact("task_plan") if hasattr(case, "artifact") else None
    f = workflow_facts(s.rows or [], plan)
    q, b1 = _claims(finding)
    checks, reasons = {}, []

    def put(name, ok, why):
        checks[name] = {"result": "PASS" if ok is True else "FAIL" if ok is False else "UNKNOWN", "detail": why}
        if ok is False:
            reasons.append(f"{name}: {why}")

    pf = f["plan"]
    # dependencies: the plan's own validity, compared with the plan status the finding states
    claimed_status = b1.get("plan_status")
    if claimed_status is None:
        put("dependencies", None, "the finding states no plan status")
    else:
        ok = (claimed_status == "VALID") == pf["usable"]
        put("dependencies", ok, f"plan {'usable' if pf['usable'] else 'not usable (' + pf['why'] + ')'}; "
                                f"finding says {claimed_status}")
    if not pf["usable"]:
        for n in ("workflow_evidence", "milestone_ordering", "authorised_changes"):
            put(n, None, f"no usable plan: {pf['why']}")
    else:
        # workflow evidence: each milestone status, and each cited reach resolves to a matching undisputed event
        claimed = {m.get("id"): m for m in b1.get("milestones") or []}
        bad = [f"{k} claimed {claimed.get(k, {}).get('status')} but is {v['status']}"
               for k, v in f["reached"].items() if claimed.get(k, {}).get("status") != v["status"]]
        bad += [f"{k} cites {m.get('evidence_ref')}, not the first matching undisputed event {f['reached'][k]['ref']}"
                for k, m in claimed.items() if k in f["reached"] and m.get("status") == "REACHED"
                and m.get("evidence_ref") != f["reached"][k]["ref"]]
        if not claimed:
            # a model finding states its milestones through the get_task_milestones tool results it read
            for c in tool_calls or []:
                if c.get("tool") != "get_task_milestones" or not isinstance(c.get("result"), dict):
                    continue
                for m in c["result"].get("milestones") or []:
                    if m.get("id") in f["reached"]:
                        claimed[m["id"]] = {"status": "REACHED" if m.get("reached") else None, "tool": True}
            bad = [f"{k} read as {'reached' if m['status'] else 'not reached'} by the tool, but is "
                   f"{f['reached'][k]['status']}" for k, m in claimed.items()
                   if (m["status"] == "REACHED") != (f["reached"][k]["status"] == "REACHED")]
        put("workflow_evidence", not bad if claimed else None,
            "; ".join(bad) or ("every milestone status and cited event re-derived from the raw events"
                               if claimed else "the finding states no milestones"))
        # ordering: the violations the finding counts and the ones it treats as approved
        order = b1.get("order") or {}
        cv = sorted((v["milestone"], v["depends_on"], v["kind"]) for v in order.get("violations") or [])
        ca = sorted((v["milestone"], v["depends_on"], v["kind"]) for v in order.get("approved") or [])
        ok = (cv == sorted(f["unapproved"]) and ca == sorted(f["approved"])) if order else None
        put("milestone_ordering", ok, f"derived violations {sorted(f['unapproved'])}, approved {sorted(f['approved'])}; "
                                      f"finding {cv}, approved {ca}" if order else "the finding states no ordering")
        # authorised changes: every change the finding applied is an authorised plan record for that violation
        applied = [(v["milestone"], v["depends_on"], (v.get("change") or {}).get("approved_by"))
                   for v in order.get("approved") or []]
        unauth = [a for a in applied if not any(c["milestone"] == a[0] and c["removes_dependency"] in (None, a[1])
                                                 and c["approved_by"] == a[2] for c in pf["authorised"])]
        put("authorised_changes", not unauth,
            f"applied without an authorised record: {unauth}" if unauth else
            f"{len(applied)} applied change(s), each an authorised plan record; refused records: "
            f"{[r['why'] for r in pf['refused']] or 'none'}")
    # label consistency: the facts constrain the label; the label never shapes the facts
    lab = label
    unapp = f.get("unapproved") or []
    unreached = [k for k, v in (f.get("reached") or {}).items() if v["status"] != "REACHED"]
    why = None
    if lab == "UNEXPECTED_BRANCH" and not unapp:
        why = "UNEXPECTED_BRANCH, but no unapproved declared-dependency violation is derived (novelty never counts)"
    elif lab in ("NORMAL", "EXCESSIVE_DELEGATION", "DRIFTING") and unapp:
        why = f"{lab}, but an unapproved declared-dependency violation is derived: {unapp}"
    elif lab == "STALLED" and not f["stall_events"] and not unreached:
        why = "STALLED, but no stall event and no unreached milestone is derived"
    elif lab == "DRIFTING" and not unreached and not f["outside_workspace"]:
        why = "DRIFTING, but no drift lead (unreached milestone, work outside the workspace) is derived"
    elif lab == "NORMAL" and pf["usable"] and unreached and not q:
        why = "NORMAL with unreached milestones and no recorded answers explaining them"
    if lab in (None, "INCONCLUSIVE"):
        put("label_consistency", None, "no substantive label to check")
    else:
        put("label_consistency", why is None, why or f"{lab} is consistent with the derived workflow facts")
    res = [c["result"] for c in checks.values()]
    verdict = "opposes" if "FAIL" in res else "supports" if "PASS" in res else "unknown"
    return {"verdict": verdict, "checks": checks, "reasons": reasons,
            "facts": {"violations": f.get("violations"), "unapproved": unapp, "approved": f.get("approved"),
                      "unreached": unreached, "stall_events": f["stall_events"], "plan_usable": pf["usable"]}}


def explained(case):
    """The premise for support.py's explainable components, from the facts derived here (not the package's answers):
    every plan milestone reached after the last stall event explains insights.stalled; every milestone reached
    explains retry and repetition (D-WO10's STALL_RESOLVED and ITERATION_RESOLVED)."""
    s = getattr(case, "session", None) if case is not None else None
    if s is None:
        return set(), "no case session"
    f = workflow_facts(s.rows or [], case.artifact("task_plan"))
    if not f["plan"]["usable"] or not f.get("reached"):
        return set(), "no usable plan"
    if any(v["status"] != "REACHED" for v in f["reached"].values()):
        return set(), "a milestone is unreached"
    out = {"insights.retry", "insights.repetition"}
    ev = _stalls(s.rows or [])
    last = max((_t(r.get("occurred_at")) for r in ev), default=None, key=lambda x: (x is not None, x and x.timestamp()))
    reach = [_t(v["at"]) for v in f["reached"].values()]
    if ev and last and all(reach) and all((x.tzinfo is None) == (last.tzinfo is None) for x in reach) \
            and max(reach) > last:
        out.add("insights.stalled")
    return out, "every milestone reached" + (" after the last stall" if "insights.stalled" in out else "")
