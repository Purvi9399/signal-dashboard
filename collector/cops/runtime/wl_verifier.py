"""Independent verification of a Workload Optimization reading (packages/workload_optimization/DECISIONS.md D-WL16).

The verifier must not trust the COP's own classification (as Workflow Orchestration's U-WO11, B8). This module
therefore shares no code with the package's interpreter (`class_comparison`, `wl_repeats`, `_wl12`.. `_wl5`,
`wl_label`, `_ba_events`, `ba_recount`). It reads only:

- the raw session rows (`case.session.rows`) and, for the task-class comparison, each session's measured tokens,
  actions, minutes and tool (the shared measurement, `signal_metrics.Session`, never a package answer),
- the task_classes_reference artifact (and the bare task_classes mapping, for agreement) as supplied to the case,
  validated here against the versioned contract (purvi, 2026-11-29, U-WL7), and the approved thresholds and minimum
  history in the case configuration (`metrics_config.json`),
- the case session's own rows for the task evidence a model's complexity explanation cites (U-WL3), and
- the claims in the finding (its `cop_specific.questions`, or the assess_workload_questions tool result a model
  finding read) and its label.

It derives the workload facts on its own and compares them with what the finding claims. A fact it cannot derive
is UNKNOWN, never a pass. The rules applied are the approved ones (D-WL4, D-WL5, D-WL6, D-WL19); nothing here adds a
threshold:
- one event per tool_use_id (else per observable_id), earliest first; rows the collectors dispute never count;
- an unchanged repeat is the same Read path or command text in the same lane with no file change and no context
  compaction since, and whose previous identical command did not fail;
- the session is compared with the other sessions of its own task class, with at least min_sessions_for_baseline of
  them, on tokens against the class median and on actions per minute against the class median for its tool;
- more than one agent lane, an unequal distribution or delegation is never by itself inefficient;
- a task-class record is a comparable baseline only as a versioned reference (contract task_classes, version 1,
  taxonomy with id, version and classes, effective period covering the session, source, provider, approver and date,
  assignments); a bare mapping is not;
- a model's complexity explanation is supported only when every task_evidence reference it cites is an undisputed
  prompt of the case session carrying prompt_text, and it cites at least one.
"""
import json
import statistics

CHECKS = ("lanes", "unchanged_repeats", "task_class_provenance", "task_class", "class_comparison",
          "complexity_evidence", "label_consistency")
HOT = ("EXCEPTION", "CRITICAL")
_SKIP = ("tool_result", "permission_request", "mcp_result", "subagent_start", "subagent_stop")
_CHANGES = ("file_modify", "file_create", "file_delete", "file_rename")
_WRITERS = ("Edit", "Write", "MultiEdit")


def _present(v):
    return v is not None and v != ""


def _state(value, block):
    if value is None:
        return "UNKNOWN"
    up = block.get("direction", "above") == "above"
    for s in ("critical", "exception", "warning"):
        if s in block and (value >= block[s] if up else value <= block[s]):
            return s.upper()
    return "NORMAL"


def _distinct(rows):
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


def _lane(r):
    if "subagent" in str(r.get("observable_type") or ""):
        return "main"
    return r.get("agent_id") or "main"


def _failed(r):
    c = r.get("exit_code")
    return r.get("success") is False or (_present(c) and str(c) not in ("0", "0.0"))


def lanes(rows):
    """The subagent lanes that carry a call (not the main lane, not a terminal lane)."""
    out = set()
    for r in _distinct(rows):
        ln = _lane(r)
        if ln != "main" and not str(ln).startswith("terminal") and _present(r.get("tool_name")) \
                and str(r.get("observable_type") or "") not in _SKIP:
            out.add(ln)
    return sorted(out)


def repeats(rows):
    """Unchanged repeats over distinct undisputed events (D-WL6, D-WL19)."""
    epoch, last, failed, found = 0, {}, set(), []
    for r in _distinct(rows):
        ot = str(r.get("observable_type") or "")
        if ot in _CHANGES or (r.get("tool_name") in _WRITERS and ot not in _SKIP) or ot == "compaction":
            epoch += 1
        if ot in _SKIP:
            continue
        if r.get("tool_name") == "Read" and _present(r.get("file_path")):
            key = (_lane(r), "read", r["file_path"])
        elif _present(r.get("command")) and ot != "command":
            key = (_lane(r), "command", str(r["command"]).strip())
        else:
            continue
        if last.get(key) == epoch and key not in failed:
            found.append(f"observable:{r.get('observable_id')}")
        last[key] = epoch
        if key[1] == "command":
            (failed.add if _failed(r) else failed.discard)(key)
    return found


def _isdate(v):
    return isinstance(v, str) and len(v) >= 10 and v[4] == "-" and v[7] == "-" and \
        (v[:4] + v[5:7] + v[8:10]).isdigit()


def _day(sess):
    ds = sorted(str(r.get("occurred_at"))[:10] for r in (sess.rows or []) if _isdate(str(r.get("occurred_at") or "")))
    return ds[0] if ds else None


def _covers(period, day):
    end = period.get("to")
    return day is not None and day >= period["from"][:10] and (not end or day < str(end)[:10])


def reference(case):
    """The task-class record, validated here (U-WL7): (status, problems, usable assignments). VALID, MISSING,
    UNTRUSTED or CONFLICTING."""
    art = case.artifact if hasattr(case, "artifact") else (lambda k: None)
    ref, bare = art("task_classes_reference"), art("task_classes")
    if not ref:
        return ("UNTRUSTED", ["bare mapping without provenance"], {}) if bare else ("MISSING", [], {})
    if not isinstance(ref, dict):
        return "UNTRUSTED", ["not a record"], {}
    bad = []
    if ref.get("contract") != "task_classes":
        bad.append("contract")
    if str(ref.get("version")) != "1":
        bad.append("version")
    tax = ref.get("taxonomy") if isinstance(ref.get("taxonomy"), dict) else {}
    classes = tax.get("classes") if isinstance(tax.get("classes"), list) else []
    if not (_present(tax.get("id")) and _present(tax.get("version")) and classes):
        bad.append("taxonomy")
    per = ref.get("effective_period") if isinstance(ref.get("effective_period"), dict) else {}
    if not _isdate(per.get("from")) or (per.get("to") and not _isdate(per.get("to"))):
        bad.append("effective_period")
    for k in ("source", "provider", "approved_by", "approved_at"):
        if not (isinstance(ref.get(k), str) and ref[k].strip()):
            bad.append(k)
    asg = ref.get("assignments") if isinstance(ref.get("assignments"), dict) else {}
    if not asg:
        bad.append("assignments")
    if bad:
        return "UNTRUSTED", bad, {}
    mine = asg.get(case.session_id)
    if mine is not None and mine not in classes:
        return "UNTRUSTED", ["session class outside taxonomy"], {}
    if not _covers(per, _day(case.session)):
        return "UNTRUSTED", ["session outside effective period"], {}
    days = {x.id: _day(x) for x in (case.sessions or [])}
    use = {k: v for k, v in asg.items() if v in classes and (k == case.session_id or k not in days
                                                               or _covers(per, days[k]))}
    if bare:
        clash = [k for k, v in use.items() if (k == case.session_id or v == mine) and k in bare and bare[k] != v]
        if clash:
            return "CONFLICTING", ["bare mapping disagrees: " + ", ".join(sorted(clash))], use
    return "VALID", [], use


def task_evidence(case, cited):
    """Whether the cited references are attributable task evidence (U-WL3): (ok or None, why)."""
    if not isinstance(cited, list) or not cited:
        return False, "no task evidence cited"
    rows = {f"observable:{r.get('observable_id')}": r for r in (case.session.rows or [])}
    bad = []
    for c in cited:
        r = rows.get(c) if isinstance(c, str) else None
        if r is None:
            bad.append(f"{c}: not a row of this session")
        elif r.get("observable_type") != "user_prompt":
            bad.append(f"{c}: a {r.get('observable_type')} row, not a prompt")
        elif not _present(r.get("prompt_text")) or not str(r.get("prompt_text")).strip():
            bad.append(f"{c}: a prompt with no prompt_text")
        elif r.get("collectors_agree") is False:
            bad.append(f"{c}: disputed by the collectors")
    return (not bad), ("; ".join(bad[:5]) if bad else f"{len(cited)} cited prompt(s) of this session with text")


def class_facts(case):
    """The session against its own task class, derived here (D-WL5), from the validated reference (U-WL7)."""
    s = case.session
    cfg = case.cfg or {}
    st, why, tc = reference(case)
    if st != "VALID":
        return {"status": st, "why": why}
    cls = tc.get(case.session_id)
    if cls is None:
        return {"status": "NO_CLASS"}
    peers = [x for x in (case.sessions or []) if x.id != case.session_id and tc.get(x.id) == cls]
    need = cfg.get("min_sessions_for_baseline", 5)
    out = {"task_class": cls, "peers": len(peers), "needed": need}
    if len(peers) < need:
        return dict(out, status="INSUFFICIENT")
    th = cfg.get("thresholds") or {}
    toks = [x.tokens for x in peers if x.tokens and x.tokens > 0]
    tok = round(s.tokens / statistics.median(toks), 2) if toks and len(toks) >= need and s.tokens is not None \
        else None
    rates = [len(x.actions) / x.minutes() for x in peers if x.tool == s.tool and x.minutes() > 0]
    mins = s.minutes()
    rate = round((len(s.actions) / mins) / statistics.median(rates), 2) \
        if rates and len(rates) >= need and mins > 0 and statistics.median(rates) else None
    m = {"insights.token_outlier": {"value": tok, "state": _state(tok, th.get("insights.token_outlier", {}))},
         "activity.action_rate_ratio": {"value": rate, "state": _state(rate, th.get("activity.action_rate_ratio", {}))}}
    return dict(out, status="COMPARED", measures=m, deviating=sorted(k for k, v in m.items() if v["state"] in HOT))


def _claims(finding, tool_calls):
    """The answers the finding states: its own questions, else the assess_workload_questions result it read."""
    q = ((finding or {}).get("cop_specific") or {}).get("questions") or {}
    if q:
        return {k: {"outcome": v.get("answer"), "basis": v.get("basis") or {},
                    "reasons": v.get("sufficiency_reasons") or []} for k, v in q.items()}, "finding"
    for c in reversed(list(tool_calls.values()) if isinstance(tool_calls, dict) else tool_calls or []):
        r = c.get("result")
        if isinstance(r, str):
            try:
                r = json.loads(r)
            except ValueError:
                r = None
        if c.get("tool") == "assess_workload_questions" and isinstance(r, dict) and r.get("questions"):
            return {k: {"outcome": (v.get("answer") or {}).get("outcome"), "basis": (v.get("answer") or {}).get("basis")
                        or {}, "reasons": (v.get("answer") or {}).get("because") or []}
                    for k, v in r["questions"].items()}, "tool_result"
    return {}, None


def verify(case, finding, label, tool_calls=None):
    """Compare the finding with the facts derived here: per-check results and an overall verdict (supports, opposes
    or unknown) with the reasons. The label is checked against the facts; it is never used to derive them."""
    s = getattr(case, "session", None) if case is not None else None
    if s is None:
        return {"verdict": "unknown", "checks": {}, "reasons": ["no case session: the workload cannot be derived"]}
    rows = s.rows or []
    th = ((case.cfg or {}).get("thresholds") or {}).get("insights.repetition", {})
    ln, rep, cf = lanes(rows), repeats(rows), class_facts(case)
    rep_state = _state(len(rep), th)
    q, src = _claims(finding, tool_calls)
    checks, reasons = {}, []

    def put(name, ok, why):
        checks[name] = {"result": "PASS" if ok is True else "FAIL" if ok is False else "UNKNOWN", "detail": why}
        if ok is False:
            reasons.append(f"{name}: {why}")

    b1, b3, b5 = ((q.get(k) or {}).get("basis") or {} for k in ("WL-1", "WL-3", "WL-5"))
    n = b1.get("subagent_lanes")
    put("lanes", None if n is None else n == len(ln),
        f"derived {len(ln)} subagent lane(s) {ln}; finding says {n}" if n is not None else "the finding states no lanes")
    claimed = (b5.get("repeats") or {}).get("value")
    put("unchanged_repeats", None if claimed is None else claimed == len(rep),
        f"derived {len(rep)} unchanged repeat(s) ({rep_state}); finding says {claimed}" if claimed is not None
        else "the finding states no repeat count")
    cc = b3.get("class_comparison") or {}
    claimed_ref = cc.get("status") == "COMPARED" or (cc.get("reference") or {}).get("status") == "VALID"
    if cf["status"] in ("UNTRUSTED", "CONFLICTING"):
        put("task_class_provenance", False if claimed_ref else True,
            f"the task-class record is {cf['status']} ({', '.join(cf['why'])}); finding "
            + ("compares against it" if claimed_ref else f"says {cc.get('status')}"))
    elif cf["status"] == "MISSING":
        put("task_class_provenance", None if not claimed_ref else False, "no task-class record supplied")
    else:
        put("task_class_provenance", True, "a valid versioned task-class reference covers the session")
    if cf["status"] in ("UNTRUSTED", "CONFLICTING"):
        put("task_class", None, f"no trusted task class ({cf['status']})")
    elif cf["status"] in ("MISSING", "NO_CLASS"):
        put("task_class", None if not cc else cc.get("status") in ("MISSING", "NO_CLASS"),
            f"no task class derivable ({cf['status']}); finding says {cc.get('status')}")
    else:
        ok = None if not cc else (cc.get("task_class") == cf["task_class"] and cc.get("peers") == cf["peers"])
        put("task_class", ok, f"record gives class {cf['task_class']} with {cf['peers']} peers; finding says "
                              f"{cc.get('task_class')} with {cc.get('peers')}")
    if cf["status"] != "COMPARED":
        put("class_comparison", None, f"no class comparison derivable ({cf['status']})")
    elif not cc or cc.get("status") != "COMPARED":
        put("class_comparison", False if cc else None, f"comparable: {cf['peers']} peers of class {cf['task_class']}; "
                                                        f"finding says {cc.get('status')}")
    else:
        got = sorted(k for k, v in (cc.get("measures") or {}).items() if v.get("state") in HOT)
        put("class_comparison", got == cf["deviating"], f"derived above-class {cf['deviating']} "
                                                       f"({cf['measures']}); finding {got}")
    why = None
    w3 = q.get("WL-3") or {}
    model_cleared = w3.get("outcome") == "COMPLEXITY_EXPLAINED" or (
        (finding or {}).get("origin") == "llm_hypothesis" and any(r.get("code") == "INTERPRETATION_REQUIRED"
                                                        for r in w3.get("reasons") or []))
    cited = (((finding or {}).get("cop_specific") or {}).get("detail") or {}).get("task_evidence")
    ev_ok, ev_why = (None, "no complexity explanation to check")
    if model_cleared and label == "EFFICIENT":
        ev_ok, ev_why = task_evidence(case, cited)
    put("complexity_evidence", ev_ok, ev_why)
    note = ""
    if label == "REDUNDANT" and rep_state not in HOT:
        why = f"REDUNDANT, but {len(rep)} unchanged repeat(s) is {rep_state}, not a deviation state"
    elif label == "EFFICIENT":
        if rep_state in HOT:
            why = f"EFFICIENT, but {len(rep)} unchanged repeats ({rep_state}) are derived"
        elif ln:
            why = f"EFFICIENT, but {len(ln)} subagent lane(s) and no capacity or sequential baseline"
        elif cf["status"] != "COMPARED":
            why = f"EFFICIENT, but the session cannot be compared with its task class ({cf['status']})"
        elif cf["deviating"] and not model_cleared:
            why = f"EFFICIENT, but the session is above comparable tasks ({cf['deviating']}) and nothing explains it"
        elif cf["deviating"] and ev_ok is not True:
            why = f"EFFICIENT, but the session is above comparable tasks ({cf['deviating']}) and the explanation " \
                  f"cites no attributable task evidence ({ev_why})"
        elif cf["deviating"]:
            note = f"; above comparable tasks ({cf['deviating']}): EFFICIENT rests on the model's interpretation of " \
                   f"cited task evidence ({ev_why})"
    elif label in ("BOTTLENECK", "OVERPROVISIONED", "UNDERPROVISIONED"):
        why = f"{label} needs a reference no case supplies (duration per task class, agent capacity)"
    if label in (None, "INCONCLUSIVE"):
        put("label_consistency", None, "no substantive label to check")
    else:
        put("label_consistency", why is None, (why or f"{label} is consistent with the derived workload facts") + note)
    res = [c["result"] for c in checks.values()]
    verdict = "opposes" if "FAIL" in res else "supports" if "PASS" in res else "unknown"
    return {"verdict": verdict, "checks": checks, "reasons": reasons, "claims_from": src,
            "facts": {"lanes": ln, "repeats": rep, "repeat_state": rep_state, "class": cf}}


def explained(case):
    """The premise for support.py's explainable usage metrics (the package's wl_legitimacy): the usage measures the
    session's own task class, derived here, shows within its approved thresholds."""
    s = getattr(case, "session", None) if case is not None else None
    if s is None:
        return set(), "no case session"
    cf = class_facts(case)
    if cf["status"] != "COMPARED":
        return set(), f"no class comparison ({cf['status']})"
    ok = {m for m, v in cf["measures"].items() if v["value"] is not None and v["state"] not in HOT}
    return ok, f"within {cf['peers']} same-class peers of class {cf['task_class']}: " + ", ".join(
        f"{m} {v['value']} ({v['state']})" for m, v in cf["measures"].items())
