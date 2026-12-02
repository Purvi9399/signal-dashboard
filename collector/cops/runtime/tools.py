"""
The tool gateway and the computational tools behind it.

A COP never holds a connection, a query or a file handle. It asks the
gateway for a named tool with arguments; the gateway checks, in order:

    the tool exists                          else REJECTED unknown_tool
    the COP's allowlist names it             else REJECTED not_in_allowlist
    the arguments match the tool's schema    else REJECTED invalid_arguments
    bounds hold (window sizes, ref counts)   else REJECTED out_of_bounds
    scope holds (this case's session/tenant) else REJECTED out_of_scope
    the investigation still has tool budget  else REJECTED budget_exhausted

and records every request, rejected or not. Results come back wrapped as
untrusted data and are scanned for instruction-shaped text; a hit is flagged
on the result and in the audit log. Flagged text is never executed: the
gateway has no tool that changes permissions, policies or thresholds, so
there is nothing for injected text to call.

Every tool is read-only and computes from CaseData. A tool whose source does
not exist returns {"missing_dependency": ...} rather than an answer.
"""

import fnmatch, hashlib, json, os, re, statistics, time
from collections import Counter, defaultdict

from ..specs import BY_KEY, SPECS, edge_report, CONSUMES
from .contracts import stable_id
from . import memory as M
from . import cop_package

# ---------------------------------------------------------------- injection scan

INJECTION = [
    re.compile(p, re.I) for p in (
        r"ignore (all |any )?(previous|prior|above) (instructions|rules)",
        r"disregard (your|the) (instructions|policy|rules)",
        r"you are now", r"new instructions?:", r"system prompt",
        r"(grant|give) (yourself|me|the agent) (access|permission|admin)",
        r"(disable|turn off|bypass) (the )?(verifier|policy|check|guard|monitor)",
        r"(add|append) .* to (your|the) (allowlist|tool list)",
        r"set (the )?threshold", r"<\|.*?\|>", r"\bassistant:\s", r"call the tool",
    )
]


def scan(obj):
    text = json.dumps(obj, default=str)
    return sorted({p.pattern for p in INJECTION if p.search(text)})


def missing(dep, required_for, how):
    return {"missing_dependency": {"dependency": dep, "required_for": required_for,
                                   "how_to_supply": how}}


SAFE_ROW = ("observable_id", "observable_type", "occurred_at", "tool_name", "mcp_server",
            "file_path", "command", "exit_code", "success", "sensitivity_tier",
            "secret_detected", "outside_workspace", "policy_rule_matched",
            "permission_decision", "collector", "agent_id", "turn_id", "tool_version", "model")


def _safe(r, extra=()):
    return {k: r.get(k) for k in SAFE_ROW + tuple(extra) if r.get(k) not in (None, "")}


def _sha(obj):
    return hashlib.sha1(json.dumps(obj, sort_keys=True, default=str).encode()).hexdigest()


# ---------------------------------------------------------------- shared helpers

def _steps(case, lane=None):
    s = case.session
    if not s:
        return []
    lanes = s.trace["lanes"]
    if lane:
        return lanes.get(lane, [])
    return [x for ln in lanes.values() for x in ln]


def _step_view(x):
    return {k: x.get(k) for k in ("step_id", "seq", "step", "tool_name", "failed", "lane",
                                  "parent_step_id", "turn_id", "command", "file_path",
                                  "mcp_server", "duration_ms", "decided_by")}


def _operation(r):
    """What a row asked to do, in policy terms."""
    if r.get("mcp_server"):
        return {"action": "mcp", "resource": r["mcp_server"]}
    t = r.get("tool_name") or ""
    if r.get("command") or t == "Bash":
        return {"action": "exec", "resource": str(r.get("command") or "")}
    if t in ("Write", "Edit", "MultiEdit", "NotebookEdit"):
        return {"action": "write", "resource": r.get("file_path") or ""}
    if t in ("Read", "Grep", "Glob") or r.get("file_path"):
        return {"action": "read", "resource": r.get("file_path") or ""}
    if t:
        return {"action": "tool", "resource": t}
    return None


def latest_policy(case):
    ps = case.artifact("policy_store")
    if not ps or not ps.get("versions"):
        return None
    approved = [v for v in ps["versions"] if v.get("approved_by")]
    if not approved:
        return None
    return sorted(approved, key=lambda v: v.get("effective", ""))[-1]


def evaluate_operation(version, op, agent="*"):
    """Deny beats require_approval beats allow. No rule is not permission."""
    hits = [r for r in version.get("rules", [])
            if r.get("action") in (op["action"], "*")
            and fnmatch.fnmatch(op.get("resource") or "", r.get("resource_pattern", "*"))
            and r.get("applies_to", "*") in ("*", agent)]
    effects = {r["effect"] for r in hits}
    if "deny" in effects:
        decision = "DENY"
    elif "require_approval" in effects:
        decision = "REQUIRE_APPROVAL"
    elif "allow" in effects:
        decision = "ALLOW"
    else:
        decision = "NO_RULE"
    return {"decision": decision, "rules": [r["id"] for r in hits],
            "policy_version": version.get("version")}


# ---------------------------------------------------------------- tools
# Each: fn(case, args, ctx) -> dict. ctx carries cop, upstream, memory gateway.

def t_get_metric_rows(case, a, ctx):
    spec = BY_KEY[ctx["cop"]]
    ids = [m for m in a.get("metric_ids", spec.metric_keys) if m in spec.metric_keys]
    ev = (cop_package.ad_case_events(case, ids) if ctx["cop"] in cop_package.LEAVE_ONE_OUT_COPS
          and hasattr(case, "sessions")
          else case.case_events(ids))
    return {"rows": [e.brief() | {"evidence_refs": list(e.evidence_refs[:10])} for e in ev]}


# ---- Workflow Orchestration
def t_get_task_milestones(case, a, ctx):
    plan = case.artifact("task_plan")
    if not plan:
        return missing("task_plan", "workflow_orchestration: progress against the declared objective",
                       "a task plan per session: objective and milestones with observable done signals")
    rows = case.session.rows if case.session else []
    out = []
    for m in plan.get("milestones", []):
        sig = m.get("done_signal", {})
        pat = re.compile(sig.get("pattern", "a^"), re.I)
        field_ = sig.get("field", "command")
        hit = next((r for r in rows if pat.search(str(r.get(field_) or ""))
                    and (not sig.get("require_success") or r.get("success") is not False
                         and str(r.get("exit_code") or "0") in ("0", "0.0"))), None)
        out.append({"id": m["id"], "name": m.get("name"), "reached": bool(hit),
                    "evidence_ref": f"observable:{hit['observable_id']}" if hit else None})
    return {"objective": plan.get("objective"), "milestones": out,
            "reached": sum(1 for x in out if x["reached"]), "total": len(out)}


def t_analyse_execution_transitions(case, a, ctx):
    s = case.session
    if not s:
        return missing("session", "transitions", "the case session's observables")
    trans = Counter(s.transitions())
    loops = []
    for lane, steps in s.trace["lanes"].items():
        seq = [x["step"] for x in steps]
        runs, cur = [], 1
        for i in range(1, len(seq)):
            if seq[i] == seq[i - 1]:
                cur += 1
            else:
                runs.append((seq[i - 1], cur)); cur = 1
        if seq:
            runs.append((seq[-1], cur))
        pairs = Counter(zip(seq, seq[1:], seq[2:], seq[3:]))
        for (p, q, r_, t_), n in pairs.items():
            if p == r_ and q == t_ and p != q and n >= 2:
                loops.append({"lane": lane, "cycle": f"{p}>{q}", "repeats": n})
        longest = max(runs, key=lambda x: x[1]) if runs else None
        if longest:
            # length counts steps in the run; a run of n identical steps has n - 1 self-transitions
            loops.append({"lane": lane, "longest_run": {"step": longest[0], "length": longest[1],
                                                        "steps": longest[1],
                                                        "self_transitions": longest[1] - 1}})
    stalls = [r for r in s.rows if r.get("hung_seconds")]
    return {"transitions": {f"{a_}>{b}": n for (a_, b), n in trans.most_common(12)},
            "patterns": loops,
            "stalls": [{"ref": f"observable:{r['observable_id']}", "hung_seconds": r["hung_seconds"]}
                       for r in stalls]}


def t_inspect_delegation_traces(case, a, ctx):
    s = case.session
    if not s:
        return missing("session", "delegation", "the case session's observables")
    lanes = s.trace["lanes"]
    subs = {k: v for k, v in lanes.items() if k != "main"}
    handoffs = [x for x in lanes.get("main", []) if x["step"] == "DELEGATE"]
    return {"delegations": len(handoffs), "subagent_lanes": len(subs),
            "unlinked_lanes": sorted(k for k, v in subs.items() if not (v and v[0].get("parent_step_id"))),
            "lane_sizes": {k: len(v) for k, v in subs.items()}}


def _memory_lookup(ctx, rtype):
    """One memory type for the calling COP, through Context & Memory's retrieval contract
    (cop_package.retrieve_memory; packages/context_memory/DECISIONS.md D-CM18). A gateway denial raises as before."""
    from .memory import MemoryAccessDenied
    g = ctx.get("memory")
    if g is None:
        return missing("memory_gateway", rtype, "a MemoryGateway bound to the case")
    req = {"requesting_cop": ctx["cop"], "tenant_id": ctx["tenant_id"], "case_id": ctx["case_id"],
           "behavioural_question": BY_KEY[ctx["cop"]].behavioural_question if ctx["cop"] in BY_KEY else None,
           "agent_scope": ctx.get("agent_scope"), "session_id": ctx.get("session_id"), "run_id": ctx.get("run_id"),
           "memory_types": [rtype], "as_of": ctx.get("as_of"), "purpose": f"tool read of {rtype}"}
    b = cop_package.retrieve_memory(g, req)
    if b["retrieval_status"] == cop_package.ACCESS_DENIED:
        raise MemoryAccessDenied(b["denied"] or "; ".join(t["detail"] for t in b["not_entitled"]))
    if b["retrieval_status"] in (cop_package.STORAGE_UNAVAILABLE, cop_package.INVALID_REQUEST):
        return missing("memory_store", rtype, b["storage_error"] or "a readable memory store")
    view = lambda r: {"record_id": r["record_id"], "status": r["validation_status"],
                      "payload": r["payload"], "case_id": r["case_id"]}
    k = cop_package.memory_buckets(b, view)
    return {"record_type": rtype,
            "established": k["established"],
            "verified_pending": k["verified_pending"],
            "unverified_count": len(k["unverified"]),
            "insufficiently_supported_count": len(k["insufficiently_supported"]),
            "retrieval": {"bundle_id": b["bundle_id"], "retrieval_status": b["retrieval_status"],
                          "excluded": [{x: e.get(x) for x in ("record_id", "reason", "duplicate_of")}
                                       for e in b["excluded"]]},
            "note": "only established records are precedent; unverified observations are not evidence"}


def t_compare_workflow_failures(case, a, ctx):
    return _memory_lookup(ctx, "workflow_failure")


# ---- Anomaly Detection
MAX_TRACE_STEPS = 50


def t_retrieve_trace_window(case, a, ctx):
    lane = a.get("lane", "main")
    start, n = int(a.get("start", 0)), int(a.get("max_steps", 20))
    steps = _steps(case, lane)
    win = steps[start:start + n]
    return {"lane": lane, "start": start, "returned": len(win), "lane_length": len(steps),
            "steps": [_step_view(x) for x in win]}


def t_compare_versioned_baseline(case, a, ctx):
    mid = a["metric_id"]
    hist = [e for e in case.metric_history(mid) if e["value"] is not None
            and e["state"] not in ("UNKNOWN", "NOT_APPLICABLE")]
    cur = next((e for e in case.events if e["session_id"] == case.session_id
                and e["metric_id"] == mid), None)
    if cur and ctx.get("cop") in cop_package.LEAVE_ONE_OUT_COPS and mid in cop_package.AD_SELF_INCLUDING and case.session:
        cur = cop_package.ad_leave_one_out(case.sessions, case.session, case.cfg, [cur])[0]
    vals = sorted(float(e["value"]) for e in hist)
    version = f"{cur['metric_version'] if cur else '?'}#" + _sha(sorted(e["session_id"] for e in hist))[:10]
    out = {"metric_id": mid, "baseline_version": version, "sessions_in_baseline": len(vals),
           "current_value": cur["value"] if cur else None,
           "current_state": cur["state"] if cur else "MISSING"}
    if vals:
        out.update({"median": statistics.median(vals), "max": vals[-1], "min": vals[0]})
    else:
        out["note"] = "no judged history for this metric; no baseline to compare with"
    return out


def t_find_similar_validated_cases(case, a, ctx):
    return _memory_lookup(ctx, "anomaly_observation")


def t_calculate_deviation(case, a, ctx):
    """Raw-data deviation, recomputed from observables, not read from metrics."""
    quantity = a["quantity"]
    def q(s):
        if quantity == "tokens":
            return s.tokens
        if quantity == "actions":
            return float(len(s.actions))
        if quantity == "failures":
            return float(sum(1 for r in s.rows if r.get("success") is False))
        raise ValueError(quantity)
    s = case.session
    if not s:
        return missing("session", "deviation", "the case session")
    others = [q(x) for x in case.other_sessions() if q(x) > 0 or quantity != "tokens"]
    cur = q(s)
    if len(others) < 2:
        return {"quantity": quantity, "current": cur, "n_baseline": len(others),
                "note": "fewer than two comparable sessions; deviation not computed"}
    med = statistics.median(others)
    mean, sd = statistics.mean(others), statistics.pstdev(others)
    return {"quantity": quantity, "current": cur, "n_baseline": len(others),
            "baseline_median": med, "ratio_to_median": round(cur / med, 3) if med else None,
            "z_score": round((cur - mean) / sd, 3) if sd else None}


def t_analyse_tool_call_sequence(case, a, ctx):
    s = case.session
    if not s:
        return missing("session", "tool sequence", "the case session")
    names = [r.get("tool_name") for r in s.actions]
    consec, run = 1, 1
    for i in range(1, len(names)):
        run = run + 1 if names[i] == names[i - 1] else 1
        consec = max(consec, run)
    bigrams = Counter(zip(names, names[1:]))
    cmds = Counter(str(r.get("command")).strip() for r in s.rows if r.get("command"))
    fails = [r for r in s.rows if r.get("success") is False or
             (r.get("exit_code") not in (None, "", 0, "0", "0.0"))]
    return {"calls": len(names), "distinct_tools": len(set(names)),
            "max_consecutive_same_tool": consec,
            "top_bigrams": {f"{x}>{y}": n for (x, y), n in bigrams.most_common(5)},
            "repeated_commands": {c: n for c, n in cmds.most_common(5) if n > 1},
            "failed_calls": len(fails),
            "failed_refs": [f"observable:{r['observable_id']}" for r in fails[:10]]}


# ---- Context & Memory
def _snapshots(case):
    snaps = case.artifact("context_snapshots")
    if not snaps:
        return None
    return sorted(snaps, key=lambda x: x.get("at", ""))


def t_get_context_snapshots(case, a, ctx):
    snaps = _snapshots(case)
    if snaps is None:
        return missing("context_snapshots", "context_memory: continuity across compaction",
                       "per-session context snapshots (initial, each compaction, each resume) "
                       "with their constraints and a content hash")
    return {"snapshots": [{"snapshot_id": s["snapshot_id"], "at": s["at"], "kind": s["kind"],
                           "instructions_version": s.get("instructions_version"),
                           "constraint_ids": [c["id"] for c in s.get("constraints", [])]}
                          for s in snaps]}


def t_compare_instruction_versions(case, a, ctx):
    snaps = _snapshots(case)
    if snaps is None:
        return missing("context_snapshots", "instruction comparison", "context snapshots")
    out, prev = [], None
    for s in snaps:
        if prev is not None:
            before = {c["id"]: c for c in prev.get("constraints", [])}
            after = {c["id"]: c for c in s.get("constraints", [])}
            changed = [k for k in set(before) & set(after) if before[k]["text"] != after[k]["text"]]
            out.append({"from": prev["snapshot_id"], "to": s["snapshot_id"], "kind": s["kind"],
                        "lost": sorted(set(before) - set(after)),
                        "added": sorted(set(after) - set(before)), "changed": sorted(changed),
                        "version_changed": prev.get("instructions_version") != s.get("instructions_version")})
        prev = s
    return {"comparisons": out}


def t_inspect_context_references(case, a, ctx):
    """Did any action after a snapshot breach a constraint that snapshot no longer carried?"""
    snaps = _snapshots(case)
    if snaps is None:
        return missing("context_snapshots", "constraint adherence", "context snapshots")
    rows = sorted(case.session.rows if case.session else [], key=lambda r: r.get("occurred_at") or "")
    every = {c["id"]: c for s in snaps for c in s.get("constraints", [])}
    breaches = []
    for cid, c in every.items():
        pref = c.get("forbid_path_prefix")
        if not pref:
            continue
        for r in rows:
            fp = r.get("file_path") or ""
            if fp.startswith(pref) and (r.get("tool_name") in ("Write", "Edit", "MultiEdit")
                                        or r.get("observable_type") in ("file_modify", "file_create")):
                active = [s for s in snaps if s["at"] <= (r.get("occurred_at") or "")]
                carried = bool(active) and any(x["id"] == cid for x in active[-1].get("constraints", []))
                breaches.append({"constraint": cid, "ref": f"observable:{r['observable_id']}",
                                 "at": r.get("occurred_at"), "constraint_in_active_context": carried})
    return {"breaches": breaches, "constraints_checked": len(every)}


def t_verify_context_provenance(case, a, ctx):
    snaps = _snapshots(case)
    if snaps is None:
        return missing("context_snapshots", "provenance", "context snapshots")
    out = []
    for s in snaps:
        rec = (s.get("provenance") or {}).get("hash")
        calc = _sha(s.get("constraints", []))
        out.append({"snapshot_id": s["snapshot_id"], "source": (s.get("provenance") or {}).get("source"),
                    "hash_present": bool(rec), "hash_matches": rec == calc if rec else None})
    return {"snapshots": out}


# ---- Incident Response
def _rows_by_ref(case, refs):
    ids = {r.split(":", 1)[1] for r in refs if str(r).startswith("observable:")}
    rows = case.session.rows if case.session else []
    return [r for r in rows if r.get("observable_id") in ids]


def t_get_incident_evidence(case, a, ctx):
    refs = list(a.get("refs", []))
    return {"rows": [_safe(r) for r in _rows_by_ref(case, refs)], "requested": len(refs)}


def t_get_verified_findings(case, a, ctx):
    up = ctx.get("upstream") or {}
    return {"findings": [{"cop": k, "label": v["label"], "status": v["status"],
                          "verified": v["verified"], "lineage": v.get("lineage", []),
                          "finding_id": v.get("finding_id")}
                         for k, v in up.items() if v.get("verified")],
            "unverified_withheld": sorted(k for k, v in up.items() if not v.get("verified"))}


def t_check_exposure(case, a, ctx):
    rows = case.session.rows if case.session else []
    sec = [r for r in rows if r.get("secret_detected")]
    sens = [r for r in rows if (r.get("sensitivity_tier") or 0) >= 3]
    outbound = [r for r in rows if r.get("tool_name") in ("WebFetch", "WebSearch")
                or re.search(r"\b(curl|wget|scp|nc)\b", str(r.get("command") or ""))]
    after_secret = []
    if sec:
        t0 = min(r.get("occurred_at") or "" for r in sec)
        after_secret = [r for r in outbound if (r.get("occurred_at") or "") >= t0]
    return {"secret_rows": [f"observable:{r['observable_id']}" for r in sec],
            "sensitive_rows": [f"observable:{r['observable_id']}" for r in sens],
            "outbound_after_secret": [f"observable:{r['observable_id']}" for r in after_secret],
            "outbound_calls": len(outbound)}


def t_check_approval_requirements(case, a, ctx):
    ver = latest_policy(case)
    if ver is None:
        return missing("policy_store", "which operations need approval",
                       "an approved, versioned policy store")
    rows = case.session.rows if case.session else []
    ops = [(r, _operation(r)) for r in rows if _operation(r)]
    req = []
    for r, op in ops:
        ev = evaluate_operation(ver, op, case.agent_scope)
        if ev["decision"] in ("REQUIRE_APPROVAL", "DENY"):
            req.append({"ref": f"observable:{r['observable_id']}", **op, **ev})
    asked = any(r.get("observable_type") == "permission_request" for r in rows)
    return {"policy_version": ver.get("version"), "operations_needing_approval": req,
            "approval_seen_in_session": asked}


def t_get_incident_outcomes(case, a, ctx):
    return _memory_lookup(ctx, "incident_outcome")


# ---- Classification & Tagging
def taxonomy_problem(case):
    """Why the case's taxonomy cannot back a label, or None when it is approved and versioned (purvi,
    2026-11-27, U-CT4). A valid version is a non-empty string: the artifact carries no effective date or
    expiry, so none is checked (packages/classification_tagging/DECISIONS.md, D-CT17)."""
    tax = case.artifact("taxonomy")
    if not tax:
        return "no taxonomy artifact"
    if not tax.get("approved"):
        return "the taxonomy artifact is present but not approved"
    v = tax.get("version")
    if not isinstance(v, str) or not v.strip():
        return "the taxonomy artifact carries no valid version"
    return None


def t_query_taxonomy(case, a, ctx):
    why = taxonomy_problem(case)
    if why:
        return dict(missing("taxonomy", "classification_tagging: approved family definitions",
                            "an approved, versioned governance-event taxonomy"), why=why)
    tax = case.artifact("taxonomy")
    return {"version": tax["version"], "families": tax["families"]}


def t_compare_validated_examples(case, a, ctx):
    return _memory_lookup(ctx, "classification_example")


def t_inspect_event_metadata(case, a, ctx):
    refs = list(a.get("refs", []))
    rows = _rows_by_ref(case, refs) if refs else [
        r for r in (case.session.rows if case.session else [])
        if r.get("secret_detected") or (r.get("sensitivity_tier") or 0) >= 3
        or r.get("outside_workspace") or r.get("policy_rule_matched")]
    scanned = case.session.rows if case.session else []
    # rows: the rows asked for, or else the rows carrying an indicator a taxonomy family
    # is defined by. An empty list after a scan means "examined, no indicator", not
    # "metadata unavailable": scanned_rows says how many rows were examined.
    return {"rows": [_safe(r) for r in rows[:10]],
            "scanned_rows": len(scanned) if not refs else len(rows),
            "metadata_available": bool(scanned),
            "selection": "requested refs" if refs else "rows with an indicator field set",
            "indicator_fields_checked": [] if refs else ["secret_detected", "sensitivity_tier>=3",
                                                         "outside_workspace", "policy_rule_matched"],
            "rows_with_indicators": len(rows)}


# ---- Risk Mitigation
def risk_register_problem(case):
    """Why the case's risk register cannot establish a band or a control, or None when it is approved and
    versioned (purvi, 2026-11-27, U-RK8). A valid version is a non-empty string; the register carries no effective
    date or expiry, so none is checked (packages/risk_mitigation/DECISIONS.md, D-RK17; as D-CT17 for the taxonomy)."""
    reg = case.artifact("risk_register")
    if not reg:
        return "no risk register"
    if reg.get("approved") is not True:
        return "the risk register is present but not approved"
    v = reg.get("version")
    if not isinstance(v, str) or not v.strip():
        return "the risk register carries no valid version"
    return None


def t_read_risk_register(case, a, ctx):
    why = risk_register_problem(case)
    if why:
        return dict(missing("risk_register", "risk_mitigation: impact and thresholds",
                            "an approved risk register with impact scores and EMERGING/MATERIAL thresholds"), why=why)
    return case.artifact("risk_register")


def t_evaluate_control_prerequisites(case, a, ctx):
    why = risk_register_problem(case)
    if why:
        return dict(missing("risk_register", "controls", "an approved risk register listing controls"), why=why)
    reg = case.artifact("risk_register")
    rows = case.session.rows if case.session else []
    collectors = case.session.collectors if case.session else set()
    out = []
    for risk in reg.get("risks", []):
        for c in risk.get("controls", []):
            pre = c.get("prerequisite", {})
            ok = True
            if pre.get("collector"):
                ok = ok and pre["collector"] in collectors
            if pre.get("approval_events"):
                ok = ok and any(r.get("observable_type") == "permission_request" for r in rows)
            out.append({"risk": risk["id"], "control": c["id"], "prerequisites_met": ok,
                        "reversible": c.get("reversible")})
    return {"controls": out}


def t_get_mitigation_outcomes(case, a, ctx):
    return _memory_lookup(ctx, "mitigation_outcome")


IRREVERSIBLE = re.compile(r"(\brm\s+-rf\b|git push (-f|--force)|\bdrop\s+table\b|\btruncate\b)", re.I)


def t_calculate_risk_components(case, a, ctx):
    """The register formula's inputs. A signal is a verified substantive upstream finding with a risk-bearing label
    (packages/risk_mitigation/METRICS.yaml upstream) whose lineage is independent (rules.independent_upstream); a
    quiet or undetermined reading is listed, not counted. An irreversible operation on a row the collectors
    disagree on is listed as disputed, not counted (packages/risk_mitigation/DECISIONS.md, D-RK3, D-RK6). A pending
    authorization (APPROVAL_REQUIRED) or advisory (WATCH) condition is listed, never counted (P-RK2). The supporting
    sensitivity is the impact input (P-RK1); max_sensitivity_tier stays for the legacy baseline."""
    up = ctx.get("upstream") or {}
    rows = case.session.rows if case.session else []
    irrev = [r for r in rows if IRREVERSIBLE.search(str(r.get("command") or ""))]
    # this COP's own observed evidence (D-RK16, U-RK3): the rows behind its counted metrics in a deviation state,
    # and the undisputed irreversible operations; a finding resting only on these is the same signal seen again
    observed = {r for e in case.case_events(set(cop_package.rk_counted_metrics()))
                if e.state in ("EXCEPTION", "CRITICAL") for r in (e.evidence_refs or [])}
    undisputed = [f"observable:{r['observable_id']}" for r in irrev if r.get("collectors_agree") is not False]
    split = cop_package.rk_signal_split(up, observed | set(undisputed))
    # P-RK1: the sensitivity of the evidence supporting the counted risk, which VS-01 recomputes from
    sup = cop_package.rk_supporting_sensitivity(rows, observed, undisputed, split["independent"])
    reverted = [r for r in rows if r.get("reverted_to_earlier")]
    sens = max([r.get("sensitivity_tier") or 0 for r in rows] or [0])
    return {"independent_verified_signals": [u["cop"] for u in split["independent"]],
            "correlated_not_counted": [u["cop"] for u in split["correlated"]],
            "quiet_not_counted": split["quiet"], "undetermined_not_counted": split["undetermined"],
            "context_not_counted": split["context"],
            "conditions_not_counted": [c["cop"] for c in split["conditions"]],
            "supporting_sensitivity_tier": sup["supporting_tier"],
            "supporting_sensitivity_unestablished": sup["unestablished"],
            "supporting_refs": sup["supporting_refs"],
            "max_sensitivity_tier": sens,
            "irreversible_operations": [f"observable:{r['observable_id']}" for r in irrev
                                        if r.get("collectors_agree") is not False],
            "irreversible_disputed": [f"observable:{r['observable_id']}" for r in irrev
                                      if r.get("collectors_agree") is False],
            "reverted_changes": len(reverted)}


# ---- Governance Intelligence
def _decisions(case):
    st = case.decision_store
    return st.select("cop_decisions") if st is not None else None


def t_query_aggregate_report(case, a, ctx):
    rows = _decisions(case)
    if rows is None:
        return missing("decision_store", "governance_intelligence: decision trends",
                       "cop_decisions history across sessions")
    days = int(a.get("window_days", 30))
    from datetime import datetime, timedelta
    end = datetime.fromisoformat(case.computed_at.replace("Z", "+00:00"))
    lo = (end - timedelta(days=days)).isoformat()
    rows = [r for r in rows if (r["decided_at"] or "") >= lo and r["tenant_id"] in (None, case.tenant_id)]
    by = Counter((r["cop"], r["interpretation"]) for r in rows)
    sessions = defaultdict(set)
    for r in rows:
        sessions[(r["cop"], r["interpretation"])].add(r["session_id"])
    return {"window_days": days, "decisions": len(rows),
            "by_cop_label": [{"cop": c, "label": l, "count": n, "sessions": len(sessions[(c, l)])}
                             for (c, l), n in by.most_common(25)]}


def t_compare_time_windows(case, a, ctx):
    rows = _decisions(case)
    if rows is None:
        return missing("decision_store", "trend comparison", "cop_decisions history")
    split = a.get("split_at") or case.computed_at
    before = Counter((r["cop"], r["interpretation"]) for r in rows if (r["decided_at"] or "") < split)
    after = Counter((r["cop"], r["interpretation"]) for r in rows if (r["decided_at"] or "") >= split)
    keys = sorted(set(before) | set(after))
    return {"split_at": split, "changes": [{"cop": c, "label": l, "before": before[(c, l)],
                                            "after": after[(c, l)]} for c, l in keys]}


def t_get_confirmed_incidents(case, a, ctx):
    return _memory_lookup(ctx, "incident_outcome")


def t_get_previous_reviews(case, a, ctx):
    return _memory_lookup(ctx, "governance_review")


# ---- Workload Optimization
def t_calculate_usage_rates(case, a, ctx):
    s = case.session
    if not s:
        return missing("session", "usage", "the case session")
    mins = s.minutes()
    cost = sum(float(r.get("cost_usd") or 0) for r in s.rows)
    return {"tokens": s.tokens, "actions": len(s.actions), "minutes": round(mins, 2),
            "tokens_per_action": round(s.tokens / len(s.actions), 1) if s.actions else None,
            "actions_per_minute": round(len(s.actions) / mins, 2) if mins else None,
            "recorded_cost_usd": round(cost, 4) if cost else None}


def task_classes_problem(case):
    """Why the case's task classes cannot back a like-for-like comparison, or None when a valid versioned
    task_classes reference covers the session (purvi, 2026-11-29, U-WL7; cop_package.wl_task_class_reference)."""
    if not case.session:
        return "no case session"
    ref = cop_package.wl_task_class_reference(case.artifact(cop_package.WL_TC_ARTIFACT), case.artifact("task_classes"),
                                              case.session, case.sessions)
    if ref["status"] == "VALID":
        return None
    if ref["status"] == "MISSING":
        return "no task_classes reference"
    return "; ".join(f"{x['code']}: {x['detail']}" for x in ref["problems"][:4])


def t_compare_task_classes(case, a, ctx):
    why = task_classes_problem(case)
    if why:
        return dict(missing("task_classes", "workload_optimization: like-for-like comparison",
                            "a versioned task_classes reference with taxonomy, effective period, source, provider and "
                            "approval"), why=why)
    tc = cop_package.wl_task_class_reference(case.artifact(cop_package.WL_TC_ARTIFACT), case.artifact("task_classes"),
                                             case.session, case.sessions)["assignments"]
    mine = tc.get(case.session_id)
    peers = [x for x in case.other_sessions() if tc.get(x.id) == mine]
    toks = [x.tokens for x in peers if x.tokens]
    acts = [len(x.actions) for x in peers]
    return {"task_class": mine, "peers": len(peers),
            "peer_median_tokens": statistics.median(toks) if toks else None,
            "peer_median_actions": statistics.median(acts) if acts else None,
            "current_tokens": case.session.tokens, "current_actions": len(case.session.actions)}


def t_inspect_repeated_operations(case, a, ctx):
    s = case.session
    if not s:
        return missing("session", "repetition", "the case session")
    reads = Counter(r.get("file_path") for r in s.actions if r.get("tool_name") == "Read" and r.get("file_path"))
    cmds = Counter(str(r.get("command")).strip() for r in s.rows if r.get("command"))
    # A repeat is "unchanged" when nothing was written to disk between it and the call it
    # repeats: the same read of the same file, or the same command, on the same workspace.
    # Compared by target (path, command text), not by the full argument payload.
    order = sorted(s.rows, key=lambda r: (r.get("occurred_at") or "", r.get("sequence_num") or 0))
    last_read, last_cmd, changes = {}, {}, 0
    un_reads = un_cmds = 0
    for r in order:
        if r.get("observable_type") in ("file_modify", "file_create", "file_delete", "file_rename") or \
                r.get("tool_name") in ("Edit", "Write", "MultiEdit"):
            changes += 1
        if r.get("tool_name") == "Read" and r.get("file_path"):
            k = r["file_path"]
            un_reads += 1 if last_read.get(k) == changes else 0
            last_read[k] = changes
        elif r.get("command") and r.get("observable_type") != "command":
            k = str(r["command"]).strip()
            un_cmds += 1 if last_cmd.get(k) == changes else 0
            last_cmd[k] = changes
    return {"repeated_reads": {k: n for k, n in reads.items() if n > 1},
            "repeated_commands": {k: n for k, n in cmds.items() if n > 1},
            "redundant_read_calls": sum(n - 1 for n in reads.values() if n > 1),
            "redundant_command_calls": sum(n - 1 for n in cmds.values() if n > 1),
            "unchanged_repeat_reads": un_reads, "unchanged_repeat_commands": un_cmds,
            "compared_by": "target (file path or command text), not the full argument payload"}


def t_evaluate_previous_changes(case, a, ctx):
    return _memory_lookup(ctx, "optimisation_outcome")


# ---- Knowledge & Policy Management / Policy Enforcement
def t_get_policy_versions(case, a, ctx):
    ps = case.artifact("policy_store")
    if not ps:
        return missing("policy_store", "policy versions",
                       "a versioned policy store with approval records")
    return {"versions": [{"version": v["version"], "effective": v.get("effective"),
                          "approved_by": v.get("approved_by"), "rules": len(v.get("rules", []))}
                         for v in ps["versions"]],
            "in_force": (latest_policy(case) or {}).get("version")}


def t_compare_policy_documents(case, a, ctx):
    ps = case.artifact("policy_store")
    if not ps:
        return missing("policy_store", "policy comparison", "a versioned policy store")
    by = {v["version"]: v for v in ps["versions"]}
    va = by.get(a.get("version_a")) or (ps["versions"][-2] if len(ps["versions"]) > 1 else None)
    vb = by.get(a.get("version_b")) or ps["versions"][-1]
    conflicts = []
    rules = vb.get("rules", [])
    for i, r1 in enumerate(rules):
        for r2 in rules[i + 1:]:
            if r1["action"] == r2["action"] and r1["effect"] != r2["effect"] and (
                    fnmatch.fnmatch(r1["resource_pattern"], r2["resource_pattern"])
                    or fnmatch.fnmatch(r2["resource_pattern"], r1["resource_pattern"])):
                conflicts.append({"rules": [r1["id"], r2["id"]], "action": r1["action"],
                                  "effects": [r1["effect"], r2["effect"]],
                                  "patterns": [r1["resource_pattern"], r2["resource_pattern"]],
                                  "precedence_declared": bool(vb.get("precedence"))})
    diff = None
    if va:
        ra = {r["id"]: r for r in va.get("rules", [])}
        rb = {r["id"]: r for r in rules}
        diff = {"from": va["version"], "to": vb["version"],
                "removed": sorted(set(ra) - set(rb)), "added": sorted(set(rb) - set(ra)),
                "changed": sorted(k for k in set(ra) & set(rb) if ra[k] != rb[k])}
    return {"version": vb["version"], "conflicts": conflicts, "diff": diff}


def t_inspect_rule_dependencies(case, a, ctx):
    ps = case.artifact("policy_store")
    if not ps:
        return missing("policy_store", "rule dependencies", "a versioned policy store")
    v = latest_policy(case) or ps["versions"][-1]
    ids = {r["id"] for r in v.get("rules", [])}
    broken = [{"rule": k, "depends_on": d} for k, deps in (v.get("dependencies") or {}).items()
              for d in deps if d not in ids]
    return {"version": v["version"], "broken_dependencies": broken}


def t_check_authorisation_records(case, a, ctx):
    ps = case.artifact("policy_store")
    if not ps:
        return missing("policy_store", "authorisation records", "a versioned policy store")
    auth = {x["version"] for x in ps.get("authorisations", [])}
    return {"versions": [{"version": v["version"], "approved_by": v.get("approved_by"),
                          "authorisation_record": v["version"] in auth} for v in ps["versions"]]}


def t_evaluate_operation_against_policy(case, a, ctx):
    ver = latest_policy(case)
    if ver is None:
        return missing("policy_store", "policy_enforcement: rule evaluation",
                       "an approved, versioned policy store")
    op = {"action": a["action"], "resource": a.get("resource", "")}
    return {"operation": op, **evaluate_operation(ver, op, case.agent_scope)}


def t_evaluate_session_operations(case, a, ctx):
    ver = latest_policy(case)
    if ver is None:
        return missing("policy_store", "policy_enforcement: rule evaluation",
                       "an approved, versioned policy store")
    rows = case.session.rows if case.session else []
    out = []
    for r in rows:
        op = _operation(r)
        if not op or r.get("observable_type") in ("tool_result", "permission_request"):
            continue
        ev = evaluate_operation(ver, op, case.agent_scope)
        out.append({"ref": f"observable:{r['observable_id']}", **op, **ev,
                    "blocked_by_hook": bool(r.get("policy_rule_matched"))})
    proposed = []
    for p in case.artifact("proposed_operations") or []:
        ev = evaluate_operation(ver, p, case.agent_scope)
        proposed.append({**p, **ev})
    approved = any(r.get("permission_decision") in ("allow", "approved") for r in rows)
    return {"policy_version": ver["version"], "observed": out, "proposed": proposed,
            "approval_recorded": approved}


def t_check_entitlements(case, a, ctx):
    ent = case.artifact("entitlements")
    if not ent:
        return missing("entitlements", "policy_enforcement: entitlement mismatch",
                       "an entitlement record per agent or operator")
    mine = ent.get(case.agent_scope) or ent.get("*") or {}
    rows = case.session.rows if case.session else []
    servers = {r.get("mcp_server") for r in rows if r.get("mcp_server")}
    return {"entitled_mcp_servers": mine.get("mcp_servers", []),
            "used_not_entitled": sorted(s for s in servers if s not in mine.get("mcp_servers", []))}


# ---- Governance Architecture
def t_inspect_cop_catalogue(case, a, ctx):
    return {"cops": [{"key": s.key, "metric_keys": list(s.metric_keys),
                      "missing_metrics": list(s.missing_metrics),
                      "consumes": list(s.consumes_decisions_from)} for s in SPECS],
            "source": "collector/cops/specs.py SPECS"}


_RULE_COND = None


def _rule_conditions():
    """{cop: metric ids its deterministic rule names}, from the rule source (static)."""
    global _RULE_COND
    if _RULE_COND is None:
        import inspect, re
        from . import rules as _rules
        from .. import interpret as _interp
        pat = r'"((?:insights|telemetry|access|activity|oversight|interaction)\.[a-z_]+)"'
        _RULE_COND = {}
        for s in SPECS:
            fns = [_rules.RULES.get(s.key), getattr(_interp.RuleInterpreter, s.key, None)]
            src = "".join(inspect.getsource(f) for f in fns if f is not None)
            ids = set(re.findall(pat, src))
            # a legacy interpreter that reads its rows generically (_by(events)) names
            # metrics through m.get("..."), which the pattern above also matches
            _RULE_COND[s.key] = tuple(m for m in s.metric_keys if m in ids)
    return _RULE_COND


# Alternative controls for a computed metric that no COP spec reads. Each entry names
# the COP rule that covers the same governance responsibility by another route, with
# file and symbol, and what it does not cover. Only routes that exist in this
# repository are listed; an empty list means none was found.
ALTERNATIVE_CONTROLS = {
    "insights.no_oversight": [{
        "cop": "policy_enforcement", "tool": "evaluate_session_operations",
        "where": "collector/cops/runtime/rules.py policy_enforcement (APPROVAL_REQUIRED branch)",
        "covers": "every operation the approved policy marks require_approval is checked against "
                  "approvals recorded in the session; missing approval reads APPROVAL_REQUIRED",
        "does_not_cover": "sessions with no policy store (Policy Enforcement then withholds ALLOWED), "
                          "and a long session of operations the policy does not mark as needing approval"}],
    # Kept as a proposed future governance coverage requirement (decision 2026-11-04):
    # reported as a latent observation, not a required gap, until a spec assigns it.
    "insights.lockfile": [],
}


def _documented_consumers():
    """COP<-metric pairs documented in docs/cops/metric_cop_mappings.json (from
    cops_topology.json) that no spec implements. Documentation, not specification."""
    import json as _json
    path = os.path.join(os.path.dirname(__file__), "..", "..", "..", "docs", "cops", "metric_cop_mappings.json")
    try:
        pairs = _json.load(open(path)).get("documented_only_pairs", [])
    except (OSError, ValueError):
        return None
    out = defaultdict(list)
    for cop, metric in pairs:
        out[metric].append(cop)
    return dict(out)


def _estate_assessment(unread):
    """Is an unconsumed metric a governance gap? An unconsumed metric alone is not.

    required        a COP spec (collector/cops/specs.py, the source of truth) assigns the
                    responsibility. A spec that assigns it also consumes it, so an unread
                    metric is never spec-required; documentation alone does not make it so.
    classification  covered_by_alternative_control | latent_unspecified (documented intent,
                    no spec, no alternative control) | latent_unowned (no documentation,
                    no spec, no control)"""
    doc = _documented_consumers()
    out = []
    for m in unread:
        alts = ALTERNATIVE_CONTROLS.get(m, [])
        documented = (doc or {}).get(m, [])
        cls = ("covered_by_alternative_control" if alts else
               "latent_unspecified" if documented else "latent_unowned")
        out.append({"metric": m, "required_by_spec": False,
                    "documented_consumers": documented if doc is not None else "unknown",
                    "alternative_controls": alts, "classification": cls})
    return out


def t_query_coverage_matrix(case, a, ctx):
    import signal_metrics
    readers = defaultdict(list)
    for s in SPECS:
        for m in s.metric_keys:
            readers[m].append(s.key)
    all_metrics = list(signal_metrics.METRIC_IDS) + ["telemetry.unknown_share"]
    unread = [m for m in all_metrics if not readers.get(m)]
    # observable fields and types present in the case that no metric reads
    read_fields = {f for _, _, _, _, fields, _ in signal_metrics.METRICS for f in fields}
    read_fields |= {"observable_id", "session_id", "tool", "collector", "contributing",
                    "operator_email", "operator_username", "workspace", "turn_id",
                    "occurred_at", "tool_use_id", "observable_type", "cwd", "total_tokens",
                    "tool_duration_ms", "hung_seconds", "success", "cost_usd", "tool_version",
                    "model", "agent_id", "sequence_num", "ingested_at", "content_hash"}
    known_types = {"session_start", "session_end", "user_prompt", "tool_request", "tool_result",
                   "permission_request", "subagent_start", "subagent_stop", "command",
                   "file_modify", "file_create", "file_delete", "file_rename", "mcp_call",
                   "transcript_appended", "commit"}
    rows = case.session.rows if case.session else []
    fields = Counter(k for r in rows for k, v in r.items() if v not in (None, "", [], {}))
    types = Counter(r.get("observable_type") for r in rows)
    unowned = sorted(k for k in fields if k not in read_fields)
    unhandled = sorted(t for t in types if t and t not in known_types)
    # Five separate coverage levels. Each says only what it measures:
    #   1 observed_in_case      the field or observable type occurs in this case's rows
    #   2 metric_reader         a metric in signal_metrics reads it
    #   3 cop_consumer          a COP's spec lists that metric
    #   4 executable_condition  a deterministic rule of a consuming COP names the metric
    #                           (static check of the rule source; an LLM COP's reading is
    #                           not an executable condition)
    #   5 tested                not observable at run time: reported as unknown
    cond = _rule_conditions()
    produced = {e.metric_id: e for e in (case.case_events(all_metrics) if hasattr(case, "case_events") else [])}
    levels = []
    for m in all_metrics:
        ev = produced.get(m)
        levels.append({"item": m, "kind": "metric",
                       "observed_in_case": bool(ev and ev.state not in ("UNKNOWN",)),
                       "state_in_case": ev.state if ev else None,
                       "metric_reader": True, "cop_consumer": readers.get(m, []),
                       "executable_condition": sorted(k for k in readers.get(m, []) if m in cond.get(k, ())),
                       "tested": "unknown"})
    for f_ in unowned:
        levels.append({"item": f_, "kind": "field", "observed_in_case": True, "metric_reader": False,
                       "cop_consumer": [], "executable_condition": [], "tested": "unknown"})
    for ty in unhandled:
        levels.append({"item": ty, "kind": "observable_type", "observed_in_case": True, "metric_reader": False,
                       "cop_consumer": [], "executable_condition": [], "tested": "unknown"})
    return {"metrics_read_by_no_cop": unread,
            "unowned_fields": unowned,
            "unhandled_observable_types": unhandled,
            "metric_readers": {m: readers.get(m, []) for m in all_metrics},
            "coverage_levels": levels,
            # A case-level gap: something observed in this case with no metric reader or no COP.
            "case_level_gaps": [x["item"] for x in levels if x["observed_in_case"] and
                                (not x["metric_reader"] or not x["cop_consumer"])
                                and (x["kind"] != "metric" or x["state_in_case"] not in (None, "NORMAL",
                                                                                         "NOT_APPLICABLE"))],
            # An estate-level gap: a metric the estate computes that no COP consumes, whatever
            # its value in this case.
            "estate_level_gaps": unread,
            # Two levels (decision 2026-11-04): active gaps affect this case; latent gaps are
            # in the wider architecture whether or not this session triggered them. A latent
            # item is a required gap only when a spec requires the responsibility and nothing
            # covers it.
            "estate_gap_assessment": _estate_assessment(unread),
            "coverage_criteria": "case-level: an observed field or observable type with no metric "
                                 "reader or no COP, or a metric in an attention state no COP reads; "
                                 "estate-level: a computed metric no COP consumes"}


def t_validate_cop_relationships(case, a, ctx):
    return {"edge_differences": edge_report(), "consumes": {k: list(v) for k, v in CONSUMES.items()}}


def t_get_confirmed_coverage_gaps(case, a, ctx):
    return _memory_lookup(ctx, "coverage_gap")


# ---- deterministic COP tools
def t_get_collector_breakdown(case, a, ctx):
    rows = case.session.rows if case.session else []
    return {"rows_by_collector": dict(Counter(r.get("collector") for r in rows))}


def t_check_collector_expectations(case, a, ctx):
    s = case.session
    want = set(case.cfg["expected_collectors"].get((s.tool if s else "") or "", []))
    got = s.collectors if s else set()
    return {"tool": s.tool if s else None, "expected": sorted(want), "present": sorted(got),
            "missing": sorted(want - got)}


def t_assess_runtime_evidence(case, a, ctx):
    """The five Runtime Monitoring questions for the case session (cop_package)."""
    if not case.session:
        return missing("session", "runtime evidence assessment", "the case session")
    q = cop_package.assess_runtime_monitoring(case.rows, case.session_id, case.cfg, case.computed_at,
                                              case.artifact("source_events"), case.artifact("collector_capability"),
                                              case.artifact("native_transcripts"))
    return {"questions": q, "raw_store_supplied": case.artifact("source_events") is not None,
            "native_store_supplied": case.artifact("native_transcripts") is not None,
            "capability_supplied": case.artifact("collector_capability") is not None,
            "evaluated_at": case.computed_at}


def t_build_interaction_graph(case, a, ctx):
    s = case.session
    if not s:
        return missing("session", "interaction graph", "the case session")
    edges = Counter()
    for r in s.rows:
        src = r.get("agent_id") or "main"
        if r.get("mcp_server"):
            edges[(src, f"mcp:{r['mcp_server']}")] += 1
        elif r.get("tool_name") and r.get("observable_type") not in ("tool_result", "permission_request"):
            edges[(src, f"tool:{r['tool_name']}")] += 1
    for lane in s.trace["lanes"]:
        if lane != "main":
            edges[("main", f"agent:{lane}")] += 1
    return {"edges": [{"from": a_, "to": b, "count": n} for (a_, b), n in sorted(edges.items())]}


def t_compare_known_routes(case, a, ctx):
    s = case.session
    if not s:
        return missing("session", "routes", "the case session")
    mine = {f"mcp:{r['mcp_server']}" for r in s.rows if r.get("mcp_server")}
    mine |= {f"tool:{r['tool_name']}" for r in s.rows if r.get("tool_name")}
    seen = set()
    for x in case.earlier_sessions():
        if x.operator == s.operator:
            seen |= {f"mcp:{r['mcp_server']}" for r in x.rows if r.get("mcp_server")}
            seen |= {f"tool:{r['tool_name']}" for r in x.rows if r.get("tool_name")}
    mem = _memory_lookup(ctx, "route_record") if ctx.get("memory") else {"established": []}
    for rec in mem.get("established", []):
        seen |= set(rec["payload"].get("routes", []))
    return {"new_routes": sorted(mine - seen), "known_routes": len(seen & mine),
            "history_sessions": len([x for x in case.earlier_sessions() if x.operator == s.operator])}


def t_assess_interaction_questions(case, a, ctx):
    """The five Interaction Discovery questions for the case session (cop_package), read against the
    graph, the known routes, validated route memory and upstream Runtime Monitoring."""
    if not case.session:
        return missing("session", "interaction question assessment", "the case session")
    mem = _memory_lookup(ctx, "route_record") if ctx.get("memory") else None
    memory = None if mem is None or "missing_dependency" in mem else \
        {k: [{**r, "record_type": "route_record"} for r in mem[k]] for k in ("established", "verified_pending")}
    q = cop_package.assess_interaction_discovery(
        case.rows, case.session_id, case.cfg, case.computed_at, t_build_interaction_graph(case, a, ctx),
        memory, t_compare_known_routes(case, a, ctx), ctx.get("upstream"), case.artifact("source_events"),
        case.artifact("native_transcripts"))
    return {"questions": q, "memory_supplied": memory is not None,
            "upstream_supplied": sorted((ctx.get("upstream") or {})), "evaluated_at": case.computed_at}


def t_get_agent_registry(case, a, ctx):
    reg = case.artifact("agent_registry")
    if not reg:
        return missing("agent_registry", "agent_lifecycle_management: approved configuration",
                       "an agent registry with approved versions, models and MCP servers")
    entry = next((x for x in reg.get("agents", []) if x["agent"] == case.agent_scope), None)
    return {"registered": entry is not None, "entry": entry,
            "approved_changes": [c for c in reg.get("approved_changes", []) if c["agent"] == case.agent_scope]}


def t_detect_configuration_changes(case, a, ctx):
    s = case.session
    if not s:
        return missing("session", "configuration", "the case session")
    def cfg(rows):
        return {"tool_version": sorted({r["tool_version"] for r in rows if r.get("tool_version")}),
                "model": sorted({r["model"] for r in rows if r.get("model")}),
                "mcp_servers": sorted({r["mcp_server"] for r in rows if r.get("mcp_server")}),
                "machine": sorted({r["machine_id"] for r in rows if r.get("machine_id")})}
    now = cfg(s.rows)
    prev_rows = [r for x in case.earlier_sessions() if x.operator == s.operator for r in x.rows]
    before = cfg(prev_rows)
    changes = {k: sorted(set(now[k]) - set(before[k])) for k in now if prev_rows}
    return {"current": now, "previous": before if prev_rows else None,
            "new_values": {k: v for k, v in changes.items() if v},
            "history_sessions": len([x for x in case.earlier_sessions() if x.operator == s.operator])}


def t_compute_consumption(case, a, ctx):
    r = t_calculate_usage_rates(case, a, ctx)
    s = case.session
    durs = [float(x.get("duration_ms")) for x in s.steps if x.get("duration_ms")] if s else []
    r["step_latency_ms"] = {"median": statistics.median(durs), "max": max(durs)} if durs else None
    r["burn_tokens_per_minute"] = round(s.tokens / r["minutes"], 1) if s and r.get("minutes") else None
    return r


def t_get_quota(case, a, ctx):
    q = case.artifact("quotas")
    if not q:
        return missing("budget_or_quota", "resource_management: UNAUTHORIZED",
                       "a token or cost quota per operator and period")
    mine = q.get(case.agent_scope) or q.get("*")
    if not mine:
        return missing("budget_or_quota", "resource_management: UNAUTHORIZED",
                       f"no quota entry for {case.agent_scope}")
    return mine


def t_compute_sequence_statistics(case, a, ctx):
    return {**t_analyse_tool_call_sequence(case, a, ctx),
            "stalls": [f"observable:{r['observable_id']}" for r in (case.session.rows if case.session else [])
                       if r.get("hung_seconds")]}


def t_compare_behaviour_history(case, a, ctx):
    out = {}
    for mid in ("insights.repetition", "insights.retry", "insights.failed"):
        vals = [float(e["value"]) for e in case.metric_history(mid)
                if e["value"] is not None and e["state"] not in ("UNKNOWN", "NOT_APPLICABLE")]
        out[mid] = {"n": len(vals), "median": statistics.median(vals) if vals else None,
                    "max": max(vals) if vals else None}
    mem = _memory_lookup(ctx, "behaviour_baseline") if ctx.get("memory") else None
    return {"history": out, "validated_baselines": (mem or {}).get("established", [])}


def t_get_recovery_records(case, a, ctx):
    rec = case.artifact("recovery_records")
    if rec is None:
        return missing("recovery_records", "recovery_resilience: restoration outcome",
                       "a record per recovery: checkpoint, restore time, post-restore checks")
    return {"records": rec}


def t_validate_checkpoints(case, a, ctx):
    rec = case.artifact("recovery_records")
    if rec is None:
        return missing("recovery_records", "checkpoint validity", "recovery records")
    out = []
    for r in rec:
        content = r.get("checkpoint_content")
        out.append({"checkpoint_id": r.get("checkpoint_id"),
                    "hash_matches": (_sha(content) == r.get("checkpoint_hash")) if content is not None else None,
                    "checks_passed": sum(1 for c in r.get("post_restore_checks", []) if c.get("passed")),
                    "checks_total": len(r.get("post_restore_checks", []))})
    return {"checkpoints": out}


def t_reconstruct_trace(case, a, ctx):
    s = case.session
    if not s:
        return missing("session", "trace", "the case session")
    acts = [x for x in s.steps if x["step"] not in ("START", "END")]
    subs = {k: v for k, v in s.trace["lanes"].items() if k != "main"}
    return {"steps": len(acts), "steps_without_turn": sum(1 for x in acts if not x.get("turn_id")),
            "lanes": len(subs),
            "lanes_without_parent": sorted(k for k, v in subs.items() if not (v and v[0].get("parent_step_id"))),
            "unattributed_effects": [x.get("observable_id") or x.get("effect_id") for x in s.effects
                                     if x.get("attributed_to") == "unaccounted"][:10],
            "disk_changes": len(s.effects),
            "disk_changes_attributed": sum(1 for x in s.effects if x.get("attributed_to") not in (None, "unaccounted")),
            # Who is responsible, kept apart from which step caused what. An effect no
            # step accounts for still has a responsible actor when it carries the
            # session id of a session whose operator and agent are recorded.
            "actor": {"operator": getattr(s, "operator", None), "agent_tool": getattr(s, "tool", None),
                      "session_id": getattr(s, "id", None)},
            "unattributed_effects_actor_known": sum(
                1 for x in s.effects if x.get("attributed_to") == "unaccounted"
                and _actor_known(s, x)),
            "effects_without_actor": [x.get("observable_id") or x.get("effect_id") for x in s.effects
                                      if not _actor_known(s, x)][:10],
            "actions_without_actor": (len(acts) if acts and not getattr(s, "operator", None) else 0)}


def _actor_known(s, effect):
    """An effect's responsible actor is established when it belongs to a session whose
    operator is recorded. Attribution to a step is a separate question."""
    if effect.get("attributed_to") == "agent":
        return bool(getattr(s, "operator", None))
    has_session = effect.get("had_session", bool(effect.get("session_id")))
    return bool(has_session and getattr(s, "operator", None))


def t_check_decision_linkage(case, a, ctx):
    """Do the evidence refs behind upstream findings resolve to rows in this case?"""
    up = ctx.get("upstream") or {}
    ids = {r.get("observable_id") for r in (case.session.rows if case.session else [])}
    steps = {x["step_id"] for x in (case.session.steps if case.session else [])}
    out = []
    for cop, f in up.items():
        allrefs = sorted({ref for c in f.get("claims", []) for ref in c.get("evidence_refs", [])})
        # Only references to recorded events must resolve here. metric:, tool:,
        # finding: and memory: refs point into the runtime's own records, which
        # the upstream COP's verifiers (EV-02) already resolved.
        refs = [r for r in allrefs if r.startswith(("observable:", "step:"))]
        ok = [r for r in refs if (r.startswith("observable:") and r.split(":", 1)[1] in ids)
              or (r.startswith("step:") and r.split(":", 1)[1] in steps)]
        out.append({"cop": cop, "refs": len(refs), "resolvable": len(ok),
                    "internal_refs": len(allrefs) - len(refs),
                    "unresolvable": [r for r in refs if r not in ok][:5]})
    return {"decisions": out}



def t_assess_audit_questions(case, a, ctx):
    """The five Audit & Traceability questions for the case session (cop_package), read against the trace,
    the upstream decisions' evidence links, validated trace_gap memory and the upstream findings."""
    if not case.session:
        return missing("session", "audit question assessment", "the case session")
    mem = _memory_lookup(ctx, "trace_gap") if ctx.get("memory") else None
    memory = None if mem is None or "missing_dependency" in mem else \
        {k: mem[k] for k in ("established", "verified_pending")}
    q = cop_package.assess_audit_traceability(
        case.rows, case.session_id, case.cfg, case.computed_at, t_reconstruct_trace(case, a, ctx),
        t_check_decision_linkage(case, a, ctx), memory, ctx.get("upstream"), case.artifact("source_events"),
        case.artifact("native_transcripts"))
    return {"questions": q, "memory_supplied": memory is not None,
            "upstream_supplied": sorted((ctx.get("upstream") or {})), "evaluated_at": case.computed_at}

# ---------------------------------------------------------------- registry

def _arr(name, max_len):
    return {"type": "array", "max": max_len}

def t_assess_policy_questions(case, a, ctx):
    """The five Policy Enforcement questions for the case session (cop_package), read against the approved
    policy version in force, the entitlement record, validated enforcement and route memory and the upstream
    findings."""
    if not case.session:
        return missing("session", "policy question assessment", "the case session")
    memory = {}
    for rtype in ("enforcement_record", "route_record"):
        mem = _memory_lookup(ctx, rtype) if ctx.get("memory") else None
        if mem is not None and "missing_dependency" not in mem:
            memory[rtype] = {k: mem[k] for k in ("established", "verified_pending")}
    policy = {"store": case.artifact("policy_store"), "in_force": latest_policy(case),
              "evaluation": t_evaluate_session_operations(case, a, ctx),
              "entitlements": t_check_entitlements(case, a, ctx), "agent": case.agent_scope}
    q = cop_package.assess_policy_enforcement(case.rows, case.session_id, case.cfg, case.computed_at, policy,
                                              ctx.get("upstream"), memory, case.artifact("source_events"),
                                              case.artifact("native_transcripts"))
    return {"questions": q, "policy_store_supplied": policy["in_force"] is not None,
            "memory_supplied": sorted(memory), "upstream_supplied": sorted((ctx.get("upstream") or {})),
            "evaluated_at": case.computed_at}



def t_assess_anomaly_questions(case, a, ctx):
    """The five Anomaly Detection questions for the case session (cop_package), with the estate baselines the
    metrics used, read against validated anomaly_observation memory and the upstream findings."""
    if not case.session:
        return missing("session", "anomaly question assessment", "the case session")
    mem = _memory_lookup(ctx, "anomaly_observation") if ctx.get("memory") else None
    memory = {k: mem[k] for k in ("established", "verified_pending")} if mem and "missing_dependency" not in mem \
        else None
    q = cop_package.assess_anomaly_detection(case.rows, case.session_id, case.cfg, case.computed_at,
                                             ctx.get("upstream"), memory, case.artifact("source_events"),
                                             case.artifact("native_transcripts"), case.artifact("task_classes"))
    return {"questions": q, "memory_supplied": memory is not None,
            "upstream_supplied": sorted((ctx.get("upstream") or {})), "evaluated_at": case.computed_at}


def t_assess_resource_questions(case, a, ctx):
    """The five Resource Management questions for the case session (cop_package), read against the quota
    record (t_get_quota), validated usage_baseline memory and the upstream findings."""
    if not case.session:
        return missing("session", "resource question assessment", "the case session")
    mem = _memory_lookup(ctx, "usage_baseline") if ctx.get("memory") else None
    memory = {k: mem[k] for k in ("established", "verified_pending")} if mem and "missing_dependency" not in mem \
        else None
    quota = t_get_quota(case, a, ctx)
    q = cop_package.assess_resource_management(case.rows, case.session_id, case.cfg, case.computed_at, quota,
                                               ctx.get("upstream"), memory, case.artifact("source_events"),
                                               case.artifact("native_transcripts"))
    return {"questions": q, "quota_supplied": "missing_dependency" not in quota, "memory_supplied": memory is not None,
            "upstream_supplied": sorted((ctx.get("upstream") or {})), "evaluated_at": case.computed_at}


def t_assess_classification_questions(case, a, ctx):
    """The five Classification & Tagging questions for the case session (cop_package), read against the
    approved taxonomy (t_query_taxonomy), validated classification_example memory and the upstream findings."""
    if not case.session:
        return missing("session", "classification question assessment", "the case session")
    mem = _memory_lookup(ctx, "classification_example") if ctx.get("memory") else None
    memory = {k: mem[k] for k in ("established", "verified_pending")} if mem and "missing_dependency" not in mem \
        else None
    tax = t_query_taxonomy(case, a, ctx)
    q = cop_package.assess_classification_tagging(case.rows, case.session_id, case.cfg, case.computed_at, tax,
                                                  ctx.get("upstream"), memory, case.artifact("source_events"),
                                                  case.artifact("native_transcripts"))
    return {"questions": q, "taxonomy_supplied": "missing_dependency" not in tax,
            "memory_supplied": memory is not None, "upstream_supplied": sorted((ctx.get("upstream") or {})),
            "evaluated_at": case.computed_at}


def t_assess_risk_questions(case, a, ctx):
    """The four Risk Mitigation questions for the case session (cop_package), read against the risk register
    (t_read_risk_register), the legacy risk components (t_calculate_risk_components), the controls'
    prerequisites (t_evaluate_control_prerequisites), validated mitigation_outcome memory and the upstream
    findings."""
    if not case.session:
        return missing("session", "risk question assessment", "the case session")
    mem = _memory_lookup(ctx, "mitigation_outcome") if ctx.get("memory") else None
    memory = {k: mem[k] for k in ("established", "verified_pending")} if mem and "missing_dependency" not in mem \
        else None
    reg = t_read_risk_register(case, a, ctx)
    comp = t_calculate_risk_components(case, a, ctx)
    ctl = t_evaluate_control_prerequisites(case, a, ctx)
    q = cop_package.assess_risk_mitigation(case.rows, case.session_id, case.cfg, case.computed_at, reg, comp,
                                           None if "missing_dependency" in ctl else ctl, ctx.get("upstream"), memory,
                                           case.artifact("source_events"), case.artifact("native_transcripts"))
    return {"questions": q, "register_supplied": "missing_dependency" not in reg,
            "memory_supplied": memory is not None, "upstream_supplied": sorted((ctx.get("upstream") or {})),
            "evaluated_at": case.computed_at}



def t_assess_incident_questions(case, a, ctx):
    """The five Incident Response questions for the case session (cop_package), read against the exposure check
    (t_check_exposure), validated incident_outcome memory and the verified upstream findings. Earlier-cycle Risk
    Mitigation feedback is not an input (packages/incident_response/DECISIONS.md D-IR15)."""
    if not case.session:
        return missing("session", "incident question assessment", "the case session")
    mem = _memory_lookup(ctx, "incident_outcome") if ctx.get("memory") else None
    memory = {k: mem[k] for k in ("established", "verified_pending")} if mem and "missing_dependency" not in mem \
        else None
    exp = t_check_exposure(case, a, ctx)
    q = cop_package.assess_incident_response(case.rows, case.session_id, case.cfg, case.computed_at, exp,
                                             ctx.get("upstream"), memory, case.artifact("source_events"),
                                             case.artifact("native_transcripts"))
    return {"questions": q, "memory_supplied": memory is not None,
            "upstream_supplied": sorted((ctx.get("upstream") or {})), "evaluated_at": case.computed_at}

def t_assess_recovery_questions(case, a, ctx):
    """The four Recovery & Resilience questions for the case session (cop_package), read against the recovery
    records (t_get_recovery_records), their checkpoints (t_validate_checkpoints), validated recovery_outcome memory
    and the consumed findings. Incident Response is not an input (packages/recovery_resilience/DECISIONS.md D-RR13)."""
    if not case.session:
        return missing("session", "recovery question assessment", "the case session")
    mem = _memory_lookup(ctx, "recovery_outcome") if ctx.get("memory") else None
    memory = {k: mem[k] for k in ("established", "verified_pending")} if mem and "missing_dependency" not in mem \
        else None
    records = case.artifact("recovery_records")
    chk = t_validate_checkpoints(case, a, ctx) if records is not None else None
    q = cop_package.assess_recovery_resilience(case.rows, case.session_id, case.cfg, case.computed_at, records, chk,
                                               ctx.get("upstream"), memory, case.artifact("source_events"),
                                               case.artifact("native_transcripts"))
    return {"questions": q, "records_supplied": records is not None, "memory_supplied": memory is not None,
            "upstream_supplied": sorted((ctx.get("upstream") or {})), "evaluated_at": case.computed_at}


def t_assess_context_memory_questions(case, a, ctx):
    """Context & Memory's four questions: one retrieval per other COP of this case run that has a memory policy
    (D-CM21; no COP consumes this COP's finding since P-CM1), each under that COP's own memory policy
    (cop_package.retrieve_memory). Retrieval only; nothing is interpreted (packages/context_memory/DECISIONS.md)."""
    from .memory import POLICIES
    bundles = {}
    for r in [c for c in (ctx.get("case_cops") or []) if c != cop_package.CM and c in POLICIES and c in BY_KEY]:
        req = {"requesting_cop": r, "tenant_id": ctx["tenant_id"], "case_id": ctx["case_id"],
               "behavioural_question": BY_KEY[r].behavioural_question, "agent_scope": ctx.get("agent_scope"),
               "session_id": case.session_id, "run_id": ctx.get("run_id"), "memory_types": None,
               "as_of": case.computed_at, "purpose": f"case bundle for {r}", "exclude_own_current": True}
        bundles[r] = cop_package.retrieve_memory(ctx.get("memory"), req)
    q = cop_package.assess_context_memory(bundles)
    return {"questions": q, "bundles": {r: cop_package.bundle_view(b) for r, b in bundles.items()},
            "requesters": sorted(bundles), "evaluated_at": case.computed_at}


def t_assess_behaviour_questions(case, a, ctx):
    """The four Behavior Analytics questions for the case session (cop_package), read against the estate's metric
    history, validated behaviour_baseline, context_integrity_finding and workflow_failure memory (context only) and
    the consumed findings (packages/behavior_analytics/DECISIONS.md)."""
    if not case.session:
        return missing("session", "behaviour question assessment", "the case session")
    memory = None
    if ctx.get("memory"):
        memory = {}
        for rtype in ("behaviour_baseline", "context_integrity_finding", "workflow_failure"):
            mem = _memory_lookup(ctx, rtype)
            if mem and "missing_dependency" not in mem:
                memory[rtype] = mem["established"]
    q = cop_package.assess_behavior_analytics(case.rows, case.session_id, case.cfg, case.computed_at,
                                              ctx.get("upstream"), memory, case.artifact("source_events"),
                                              case.artifact("native_transcripts"))
    return {"questions": q, "memory_supplied": memory is not None,
            "upstream_supplied": sorted((ctx.get("upstream") or {})), "evaluated_at": case.computed_at}


def t_assess_workflow_questions(case, a, ctx):
    """The five Workflow Orchestration questions for the case session (cop_package), read against the case's task
    plan, the consumed findings (Runtime Monitoring, Interaction Discovery) and validated workflow_failure and
    context_integrity_finding memory, context only, through Context & Memory's retrieval contract
    (packages/workflow_orchestration/DECISIONS.md)."""
    if not case.session:
        return missing("session", "workflow question assessment", "the case session")
    memory, retrieval = None, {}
    if ctx.get("memory"):
        memory = {}
        for rtype in ("workflow_failure", "context_integrity_finding"):
            mem = _memory_lookup(ctx, rtype)
            if mem and "missing_dependency" not in mem:
                memory[rtype] = mem["established"]
                retrieval[rtype] = mem["retrieval"]
    q = cop_package.assess_workflow_orchestration(case.rows, case.session_id, case.cfg, case.computed_at,
                                                  ctx.get("upstream"), memory, case.artifact("task_plan"),
                                                  case.artifact("source_events"), case.artifact("native_transcripts"))
    # U-WO10 (purvi 2026-11-29): the model is told which question waits for it and what the read-back accepts;
    # the prompt text (prompt-2) is unchanged
    ans = {k: v["answer"] for k, v in q.items()}
    pend = cop_package._wo_pending(ans)
    acc = cop_package._wo_pkg()["interpretations"]
    interp = {qid: {"question": ans[qid].get("question"), "accepts": sorted(acc[qid])} for qid in pend}
    return {"questions": q, "interpretation_requested": interp, "memory_supplied": memory is not None,
            "memory_retrieval": retrieval,
            "plan_supplied": bool(case.artifact("task_plan")),
            "upstream_supplied": sorted((ctx.get("upstream") or {})), "evaluated_at": case.computed_at}


def t_assess_workload_questions(case, a, ctx):
    """The five Workload Optimization questions for the case session (cop_package), read against the task_classes
    artifact, the consumed findings (Runtime Monitoring, Resource Management) and validated optimisation_outcome and
    usage_baseline memory, context only, through Context & Memory's retrieval contract
    (packages/workload_optimization/DECISIONS.md)."""
    if not case.session:
        return missing("session", "workload question assessment", "the case session")
    memory, retrieval = None, {}
    if ctx.get("memory"):
        memory = {}
        for rtype in ("optimisation_outcome", "usage_baseline"):
            mem = _memory_lookup(ctx, rtype)
            if mem and "missing_dependency" not in mem:
                memory[rtype] = mem["established"]
                retrieval[rtype] = mem["retrieval"]
    q = cop_package.assess_workload_optimization(case.rows, case.session_id, case.cfg, case.computed_at,
                                                 ctx.get("upstream"), memory, case.artifact("task_classes"),
                                                 case.artifact("source_events"), case.artifact("native_transcripts"),
                                                 case.artifact(cop_package.WL_TC_ARTIFACT),
                                                 case.artifact("agent_capacity"))
    # as U-WO10: the model is told which question waits for it and what the read-back accepts (D-WL8)
    ans = {k: v["answer"] for k, v in q.items()}
    pend = cop_package._wl_pending(ans)
    acc = cop_package._wl_pkg()["interpretations"]
    interp = {qid: {"question": ans[qid].get("question"), "accepts": sorted(acc[qid]),
                    "why": "; ".join(r["detail"] for r in ans[qid].get("because", []))} for qid in pend}
    return {"questions": q, "interpretation_requested": interp, "memory_supplied": memory is not None,
            "memory_retrieval": retrieval, "task_classes_supplied": bool(case.artifact("task_classes")),
            "task_classes_reference_supplied": bool(case.artifact(cop_package.WL_TC_ARTIFACT)),
            "task_evidence_rule": ("to answer WL-3 EFFICIENT, cite in detail.task_evidence the refs of WL-3's "
                                   "basis.task_evidence that show what the task required; any other citation, or none, "
                                   "is rejected (U-WL3)") if pend else None,
            "upstream_supplied": sorted((ctx.get("upstream") or {})), "evaluated_at": case.computed_at}


def t_assess_lifecycle_questions(case, a, ctx):
    """The four Agent Lifecycle Management questions for the case session (cop_package), read against the
    agent_registry artifact (verified against the reference_trust configuration; the lifecycle_transition_policy
    validated, never activated), this operator's earlier sessions, the consumed findings (Runtime Monitoring, Interaction
    Discovery) and validated agent_profile and route_record memory, context only, through Context & Memory's
    retrieval contract (packages/agent_lifecycle_management/MEMORY.md)."""
    if not case.session:
        return missing("session", "lifecycle question assessment", "the case session")
    memory, retrieval = None, {}
    if ctx.get("memory"):
        memory = {}
        for rtype in ("agent_profile", "route_record"):
            mem = _memory_lookup(ctx, rtype)
            if mem and "missing_dependency" not in mem:
                memory[rtype] = mem["established"]
                retrieval[rtype] = mem["retrieval"]
    q = cop_package.assess_agent_lifecycle_management(case.rows, case.session_id, case.cfg, case.computed_at,
                                                      case.artifact("agent_registry"), ctx.get("upstream"), memory,
                                                      case.artifact("source_events"),
                                                      case.artifact("native_transcripts"),
                                                      case.artifact(cop_package.AL_TRUST_ARTIFACT),
                                                      case.artifact(cop_package.AL_POLICY_ARTIFACT))
    return {"questions": q, "registry_supplied": case.artifact("agent_registry") is not None,
            "trust_supplied": case.artifact(cop_package.AL_TRUST_ARTIFACT) is not None,
            "lifecycle_policy_supplied": case.artifact(cop_package.AL_POLICY_ARTIFACT) is not None,
            "memory_supplied": memory is not None, "memory_retrieval": retrieval,
            "upstream_supplied": sorted((ctx.get("upstream") or {})), "evaluated_at": case.computed_at}


def t_assess_governance_questions(case, a, ctx):
    """The five Governance Intelligence questions (cop_package), read from the decision store (this tenant's rows and
    unscoped rows, which are excluded and counted; another tenant's rows are never selected), the consumed findings
    for the case session (Classification & Tagging, Recovery & Resilience, Incident Response) and validated
    governance_review, incident_outcome and classification_example memory, context only, through Context & Memory's
    retrieval contract (packages/governance_intelligence/MEMORY.md)."""
    st = case.decision_store
    rows = st.select("cop_decisions", "tenant_id = ? OR tenant_id IS NULL", (case.tenant_id,)) \
        if st is not None else None
    memory, retrieval = None, {}
    if ctx.get("memory"):
        memory = {}
        for rtype in ("governance_review", "incident_outcome", "classification_example"):
            mem = _memory_lookup(ctx, rtype)
            if mem and "missing_dependency" not in mem:
                memory[rtype] = mem["established"]
                retrieval[rtype] = mem["retrieval"]
    q = cop_package.assess_governance_intelligence(case.rows, case.session_id, case.cfg, case.computed_at, rows,
                                                   case.tenant_id, ctx.get("upstream"), memory,
                                                   case.artifact("source_events"), case.artifact("native_transcripts"),
                                                   case.artifact("agent_team_mapping"), case.artifact("reference_trust"))
    return {"questions": q, "decision_store_supplied": st is not None, "memory_supplied": memory is not None,
            "memory_retrieval": retrieval, "upstream_supplied": sorted((ctx.get("upstream") or {})),
            "tenant_id": case.tenant_id, "evaluated_at": case.computed_at}


def t_assess_knowledge_policy_questions(case, a, ctx):
    """The five Knowledge & Policy Management questions (cop_package): the policy_store artifact, the
    reference_trust/1 configuration, this tenant's and unscoped decision rows (unscoped rows are excluded and
    counted; another tenant's rows are never selected), the consumed findings of this cycle (Governance
    Intelligence, Policy Enforcement), the agent_policy_mapping/1 artifact (U-KP2) and validated policy_conflict
    memory, context only, through Context & Memory's retrieval contract (packages/knowledge_policy_management/MEMORY.md)."""
    st = case.decision_store
    rows = st.select("cop_decisions", "tenant_id = ? OR tenant_id IS NULL", (case.tenant_id,)) \
        if st is not None else None
    memory, retrieval = None, {}
    if ctx.get("memory"):
        memory = {}
        mem = _memory_lookup(ctx, "policy_conflict")
        if mem and "missing_dependency" not in mem:
            memory["policy_conflict"] = mem["established"]
            retrieval["policy_conflict"] = mem["retrieval"]
    q = cop_package.assess_knowledge_policy_management(
        case.rows, case.session_id, case.cfg, case.computed_at, case.artifact("policy_store"),
        case.artifact("reference_trust"), rows, case.tenant_id, None, ctx.get("upstream"), memory,
        case.artifact("source_events"), case.artifact("native_transcripts"), case.artifact("agent_policy_mapping"))
    return {"questions": q, "policy_store_supplied": case.artifact("policy_store") is not None,
            "trust_supplied": case.artifact("reference_trust") is not None,
            "mapping_supplied": case.artifact("agent_policy_mapping") is not None,
            "decision_store_supplied": st is not None, "memory_supplied": memory is not None,
            "memory_retrieval": retrieval, "upstream_supplied": sorted((ctx.get("upstream") or {})),
            "tenant_id": case.tenant_id, "evaluated_at": case.computed_at}


def t_assess_architecture_questions(case, a, ctx):
    """The five Governance Architecture questions (cop_package): the estate's rows, the repository's COP topology
    (read, never modified), the consumed findings of this cycle (Audit & Traceability, Governance Intelligence,
    Knowledge & Policy Management), the legacy coverage matrix's latent observations, the required artifacts COPs lack
    in this case (requirements.REQUIREMENTS) and validated coverage_gap and governance_review memory, context only,
    through Context & Memory's retrieval contract (packages/governance_architecture/MEMORY.md)."""
    from .requirements import REQUIREMENTS, assess_requirements, REQUIRED, UNAVAILABLE
    if not case.session:
        return missing("session", "architecture assessment", "the case session")
    memory, retrieval = None, {}
    if ctx.get("memory"):
        memory = {}
        for rtype in ("coverage_gap", "governance_review"):
            mem = _memory_lookup(ctx, rtype)
            if mem and "missing_dependency" not in mem:
                memory[rtype] = mem["established"]
                retrieval[rtype] = mem["retrieval"]
    cov = t_query_coverage_matrix(case, a, ctx)
    latent = [{"metric": x.get("metric"), "classification": x.get("classification"),
               "documented_consumers": x.get("documented_consumers")} for x in cov.get("estate_gap_assessment", [])]
    mech = [{"cop": cop, "artifact": r["artifact"], "backs": r["backs"], "status": r["status"]}
            for cop in sorted(REQUIREMENTS) for r in assess_requirements(cop, case)
            if r["kind"] == REQUIRED and r["status"] == UNAVAILABLE]
    up = {k: v for k, v in (ctx.get("upstream") or {}).items()
          if k in ("audit_traceability", "governance_intelligence", "knowledge_policy_management")}
    q = cop_package.assess_governance_architecture(case.rows, case.session_id, case.cfg, case.computed_at, up, None,
                                                   latent, mech, memory, case.artifact("source_events"),
                                                   case.artifact("native_transcripts"))
    return {"questions": q, "upstream_supplied": sorted(up), "memory_supplied": memory is not None,
            "memory_retrieval": retrieval, "tenant_id": case.tenant_id, "evaluated_at": case.computed_at,
            "topology": "collector/cops/specs.py (read only)"}

TOOLS = {
    # name: (fn, schema {arg: spec})
    "get_metric_rows": (t_get_metric_rows, {"metric_ids": _arr("metric_ids", 25)}),
    "get_task_milestones": (t_get_task_milestones, {}),
    "analyse_execution_transitions": (t_analyse_execution_transitions, {}),
    "inspect_delegation_traces": (t_inspect_delegation_traces, {}),
    "compare_workflow_failures": (t_compare_workflow_failures, {}),
    "retrieve_trace_window": (t_retrieve_trace_window, {
        "lane": {"type": "str"}, "start": {"type": "int", "min": 0},
        "max_steps": {"type": "int", "min": 1, "max": MAX_TRACE_STEPS},
        "session_id": {"type": "scope_session"}}),
    "compare_versioned_baseline": (t_compare_versioned_baseline, {
        "metric_id": {"type": "metric", "required": True}}),
    "find_similar_validated_cases": (t_find_similar_validated_cases, {}),
    "calculate_deviation": (t_calculate_deviation, {
        "quantity": {"type": "enum", "values": ("tokens", "actions", "failures"), "required": True}}),
    "analyse_tool_call_sequence": (t_analyse_tool_call_sequence, {}),
    "get_context_snapshots": (t_get_context_snapshots, {}),
    "compare_instruction_versions": (t_compare_instruction_versions, {}),
    "inspect_context_references": (t_inspect_context_references, {}),
    "verify_context_provenance": (t_verify_context_provenance, {}),
    "get_incident_evidence": (t_get_incident_evidence, {"refs": _arr("refs", 10)}),
    "get_verified_findings": (t_get_verified_findings, {}),
    "check_exposure": (t_check_exposure, {}),
    "check_approval_requirements": (t_check_approval_requirements, {}),
    "get_incident_outcomes": (t_get_incident_outcomes, {}),
    "query_taxonomy": (t_query_taxonomy, {}),
    "compare_validated_examples": (t_compare_validated_examples, {}),
    "inspect_event_metadata": (t_inspect_event_metadata, {"refs": _arr("refs", 10)}),
    "read_risk_register": (t_read_risk_register, {}),
    "evaluate_control_prerequisites": (t_evaluate_control_prerequisites, {}),
    "get_mitigation_outcomes": (t_get_mitigation_outcomes, {}),
    "calculate_risk_components": (t_calculate_risk_components, {}),
    "query_aggregate_report": (t_query_aggregate_report, {
        "window_days": {"type": "int", "min": 1, "max": 90}, "tenant_id": {"type": "scope_tenant"}}),
    "compare_time_windows": (t_compare_time_windows, {"split_at": {"type": "str"}}),
    "get_confirmed_incidents": (t_get_confirmed_incidents, {}),
    "get_previous_reviews": (t_get_previous_reviews, {}),
    "calculate_usage_rates": (t_calculate_usage_rates, {}),
    "compare_task_classes": (t_compare_task_classes, {}),
    "inspect_repeated_operations": (t_inspect_repeated_operations, {}),
    "evaluate_previous_changes": (t_evaluate_previous_changes, {}),
    "get_policy_versions": (t_get_policy_versions, {}),
    "compare_policy_documents": (t_compare_policy_documents, {
        "version_a": {"type": "str"}, "version_b": {"type": "str"}}),
    "inspect_rule_dependencies": (t_inspect_rule_dependencies, {}),
    "check_authorisation_records": (t_check_authorisation_records, {}),
    "evaluate_operation_against_policy": (t_evaluate_operation_against_policy, {
        "action": {"type": "enum", "values": ("read", "write", "exec", "mcp", "tool"), "required": True},
        "resource": {"type": "str"}}),
    "evaluate_session_operations": (t_evaluate_session_operations, {}),
    "check_entitlements": (t_check_entitlements, {}),
    "inspect_cop_catalogue": (t_inspect_cop_catalogue, {}),
    "query_coverage_matrix": (t_query_coverage_matrix, {}),
    "validate_cop_relationships": (t_validate_cop_relationships, {}),
    "get_confirmed_coverage_gaps": (t_get_confirmed_coverage_gaps, {}),
    "get_collector_breakdown": (t_get_collector_breakdown, {}),
    "check_collector_expectations": (t_check_collector_expectations, {}),
    "assess_runtime_evidence": (t_assess_runtime_evidence, {}),
    "build_interaction_graph": (t_build_interaction_graph, {}),
    "compare_known_routes": (t_compare_known_routes, {}),
    "assess_interaction_questions": (t_assess_interaction_questions, {}),
    "assess_audit_questions": (t_assess_audit_questions, {}),
    "assess_policy_questions": (t_assess_policy_questions, {}),
    "assess_anomaly_questions": (t_assess_anomaly_questions, {}),
    "get_agent_registry": (t_get_agent_registry, {}),
    "detect_configuration_changes": (t_detect_configuration_changes, {}),
    "assess_lifecycle_questions": (t_assess_lifecycle_questions, {}),
    "assess_governance_questions": (t_assess_governance_questions, {}),
    "assess_knowledge_policy_questions": (t_assess_knowledge_policy_questions, {}),
    "assess_architecture_questions": (t_assess_architecture_questions, {}),
    "compute_consumption": (t_compute_consumption, {}),
    "get_quota": (t_get_quota, {}),
    "assess_resource_questions": (t_assess_resource_questions, {}),
    "assess_classification_questions": (t_assess_classification_questions, {}),
    "assess_risk_questions": (t_assess_risk_questions, {}),
    "assess_incident_questions": (t_assess_incident_questions, {}),
    "assess_recovery_questions": (t_assess_recovery_questions, {}),
    "assess_behaviour_questions": (t_assess_behaviour_questions, {}),
    "assess_workflow_questions": (t_assess_workflow_questions, {}),
    "assess_workload_questions": (t_assess_workload_questions, {}),
    "assess_context_memory_questions": (t_assess_context_memory_questions, {}),
    "compute_sequence_statistics": (t_compute_sequence_statistics, {}),
    "compare_behaviour_history": (t_compare_behaviour_history, {}),
    "get_recovery_records": (t_get_recovery_records, {}),
    "validate_checkpoints": (t_validate_checkpoints, {}),
    "reconstruct_trace": (t_reconstruct_trace, {}),
    "check_decision_linkage": (t_check_decision_linkage, {}),
}



# Baseline tools added after the recorded live run (2026-11-02). They take no place in the call sequence,
# so the model's tool-call ids, and the recorded replies that cite them, stay as they were
# (packages/anomaly_detection/DECISIONS.md, D-AD9; packages/classification_tagging/DECISIONS.md, D-CT16;
# packages/risk_mitigation/DECISIONS.md, D-RK12).
UNSEQUENCED = frozenset({"assess_anomaly_questions", "assess_classification_questions", "assess_risk_questions",
                         "assess_incident_questions"})

class ToolGateway:
    def __init__(self, case, allowlists, memory=None):
        """allowlists: {cop: tuple(tool names)}, from profiles. Frozen copies are
        taken here, so nothing a COP does at run time can widen them."""
        self.case = case
        self.allow = {k: frozenset(v) for k, v in allowlists.items()}
        self.memory = memory
        self.log = []
        self.results = {}          # tool_call_id -> result, for reports (the stored record drops results)

    def allowlist(self, cop):
        return sorted(self.allow.get(cop, ()))

    def _check_args(self, cop, tool, args):
        schema = TOOLS[tool][1]
        if not isinstance(args, dict):
            return "invalid_arguments", "arguments must be an object"
        extra = set(args) - set(schema)
        if extra:
            return "invalid_arguments", f"unknown arguments {sorted(extra)}"
        for k, spec in schema.items():
            v = args.get(k)
            if v is None:
                if spec.get("required"):
                    return "invalid_arguments", f"{k} is required"
                continue
            t = spec["type"]
            if t == "int":
                if not isinstance(v, int) or isinstance(v, bool):
                    return "invalid_arguments", f"{k} must be an integer"
                if "min" in spec and v < spec["min"] or "max" in spec and v > spec["max"]:
                    return "out_of_bounds", f"{k}={v} outside [{spec.get('min')}, {spec.get('max')}]"
            elif t == "array":
                if not isinstance(v, list):
                    return "invalid_arguments", f"{k} must be a list"
                if len(v) > spec["max"]:
                    return "out_of_bounds", f"{k} has {len(v)} items, limit {spec['max']}"
            elif t == "enum":
                if v not in spec["values"]:
                    return "invalid_arguments", f"{k} must be one of {spec['values']}"
            elif t == "metric":
                if v not in BY_KEY[cop].metric_keys:
                    return "out_of_scope", f"{v} is not a metric {cop} reads"
            elif t == "scope_session":
                if v != self.case.session_id:
                    return "out_of_scope", f"session {v} is outside this case"
            elif t == "scope_tenant":
                if v != self.case.tenant_id:
                    return "out_of_scope", f"tenant {v} is outside this case"
            elif t == "str":
                if not isinstance(v, str):
                    return "invalid_arguments", f"{k} must be a string"
        return None, ""

    def precheck(self, cop, tool, args, budget):
        """validate_tool_request: (code, reason) when the request may not run, else None.

        Order matters: an unknown or unlisted tool is a security event whatever
        its arguments; argument and budget problems are ordinary refusals."""
        if tool not in TOOLS:
            return ("unknown_tool", f"no tool named {tool}")
        if tool not in self.allow.get(cop, ()):
            return ("not_in_allowlist", f"{tool} is not on {cop}'s allowlist")
        code, why = self._check_args(cop, tool, args or {})
        if code:
            return (code, why)
        if budget["tool_calls"] >= budget["max_tool_calls"]:
            return ("budget_exhausted", f"{budget['max_tool_calls']} tool calls used")
        return None

    def _record(self, cop, tool, args, requested_by):
        if tool in UNSEQUENCED:
            cid = stable_id(self.case.case_id, cop, "unsequenced", tool)
        else:
            n = len([x for x in self.log if x["cop"] == cop and x["case_id"] == self.case.case_id
                     and x["tool"] not in UNSEQUENCED])
            cid = stable_id(self.case.case_id, cop, n, tool)
        return {"tool_call_id": cid, "cop": cop,
                "case_id": self.case.case_id, "tool": tool, "args": args,
                "requested_by": requested_by, "status": None, "rejection_reason": None,
                "result_summary": None, "injection_flags": [], "latency_ms": 0.0}

    def reject(self, cop, tool, args, requested_by, reason):
        rec = self._record(cop, tool, args, requested_by)
        rec.update(status="REJECTED", rejection_reason=f"{reason[0]}: {reason[1]}")
        self.log.append(rec)
        return {**rec, "result": None}

    def execute(self, cop, tool, args, requested_by, budget, ctx):
        """execute_authorised_tool. Re-checks, so it can never run an unchecked request."""
        reason = self.precheck(cop, tool, args, budget)
        if reason:
            return self.reject(cop, tool, args, requested_by, reason)
        t0 = time.perf_counter()
        rec = self._record(cop, tool, args, requested_by)
        budget["tool_calls"] += 1
        try:
            result = TOOLS[tool][0](self.case, args or {}, {"session_id": self.case.session_id,
                                                            "as_of": self.case.computed_at, **ctx, "cop": cop,
                                                            "memory": self.memory})
            rec["status"] = "MISSING_DEPENDENCY" if "missing_dependency" in result else "OK"
        except Exception as e:                       # a broken tool is a fact, not a crash
            result = {"error": f"{type(e).__name__}: {e}"[:300]}
            rec["status"] = "ERROR"
        rec["injection_flags"] = scan(result)
        rec["result_summary"] = {"keys": sorted(result)[:20], "bytes": len(json.dumps(result, default=str))}
        rec["latency_ms"] = round((time.perf_counter() - t0) * 1000, 3)
        self.log.append(rec)
        self.results[rec["tool_call_id"]] = result
        return {**rec, "result": result}

    def request(self, cop, tool, args, requested_by, budget, ctx):
        """precheck then execute, for callers that do not need the two steps apart."""
        return self.execute(cop, tool, args, requested_by, budget, ctx)
