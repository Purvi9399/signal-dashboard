"""
Individual COP packages (cops/packages/<cop>/): validation of the machine-readable
contract, and the per-question observation that turns an evidence assessment
into an answer.

An answer is given only when the question's evidence is SUFFICIENT; otherwise
the outcome is INCONCLUSIVE with the assessment's reasons. Observation uses
metric values, the states the approved thresholds in metrics_config.json give
them, and the reliability checks. aggregate_runtime_monitoring turns the five
answers into each question's contribution to the COP label (INTERPRETATION.md).
"""

import copy, json, os, re

from . import evidence_assessment as EA
from ..specs import BY_KEY

INCONCLUSIVE = "INCONCLUSIVE"
KINDS = (EA.REQUIRED, EA.WHEN_APPLICABLE, EA.OPTIONAL)
BY = ("deterministic", "llm")


def _registry():
    with open(os.path.join(EA.HERE, "metric_registry.json")) as f:
        return {m["id"]: m for m in json.load(f)["metrics"]}


def _code_only():
    with open(os.path.join(EA.HERE, "metric_registry.json")) as f:
        return json.load(f).get("code_only_pairs", [])


def validate(cop):
    """Problems with a COP's METRICS.yaml, as a list of strings. Empty when valid."""
    sm = EA.signal_metrics
    pkg = EA.load_package(cop)
    reg = _registry()
    built = set(sm.METRIC_IDS) | set(sm.CATALOGUE_IDS) | {"telemetry.unknown_share"}
    spec = BY_KEY[cop]
    probs = []
    if pkg.get("cop") != cop:
        probs.append(f"cop is {pkg.get('cop')!r}, expected {cop!r}")
    mapped = {m for m, r in reg.items() if cop in r.get("consumers", [])}
    code_only = {p["metric"] for p in _code_only() if p["cop"] == cop}
    for m, entry in (pkg.get("mapping") or {}).items():
        if (entry or {}).get("code_only") and m not in code_only:
            probs.append(f"{m} is marked code_only but metric_registry.json has no such pair for {cop}")
    mapped |= {m for m, e in (pkg.get("mapping") or {}).items() if (e or {}).get("code_only")} & code_only
    listed = set(pkg.get("mapping") or {})
    for m in sorted(mapped - listed):
        probs.append(f"mapping document assigns {m} but METRICS.yaml does not list it")
    for m in sorted(listed - mapped):
        probs.append(f"METRICS.yaml lists {m} but the mapping document does not assign it")
    for m in spec.metric_keys:
        if m not in listed:
            probs.append(f"specs.py metric_keys has {m}, missing from METRICS.yaml")
    used = {}
    for qid, q in (pkg.get("questions") or {}).items():
        for k in ("question", "fields", "requires", "verified", "blocking", "outcomes"):
            if k not in q:
                probs.append(f"{qid}: no {k}")
        for r in q.get("requires", []):
            if r.get("kind") not in KINDS:
                probs.append(f"{qid}: {r.get('metric')} has kind {r.get('kind')!r}")
            if r.get("metric") not in built and r.get("kind") != EA.OPTIONAL:
                probs.append(f"{qid}: {r.get('metric')} is not built and is not OPTIONAL")
            if r.get("metric") not in listed:
                probs.append(f"{qid}: {r.get('metric')} is not in the mapping list")
            used.setdefault(r.get("metric"), set()).add(qid)
        for c in q.get("verified", []) + q.get("blocking", []):
            if c not in EA.CHECKS:
                probs.append(f"{qid}: unknown check {c}")
        if set(q.get("verified", [])) & set(q.get("blocking", [])):
            probs.append(f"{qid}: a check is both verified and blocking")
        if INCONCLUSIVE in q.get("outcomes", []):
            probs.append(f"{qid}: INCONCLUSIVE is implied, not listed as an outcome")
        for d in q.get("depends_on", []):
            if d not in pkg["questions"] or d == qid:
                probs.append(f"{qid}: depends_on {d} is not another question")
    for m, entry in (pkg.get("mapping") or {}).items():
        declared = set((entry or {}).get("used_by") or [])
        actual = used.get(m, set())
        if declared != actual:
            probs.append(f"{m}: used_by says {sorted(declared)}, questions use {sorted(actual)}")
        if not declared and not (entry or {}).get("note"):
            probs.append(f"{m}: unused without a note saying why")
    for key, lim in (pkg.get("limits") or {}).items():
        if lim.get("check") not in EA.CHECKS:
            probs.append(f"limit {key}: unknown check {lim.get('check')}")
    for name, op in (pkg.get("operations") or {}).items():
        if op.get("by") not in BY:
            probs.append(f"operation {name}: by is {op.get('by')!r}")
    return probs


# ---------------------------------------------------------------- Runtime Monitoring

def _item(a, metric):
    return next(x for x in a["presence"]["items"] if x["requirement"] == metric)


def _check(a, name):
    return next(c for c in a["reliability"]["checks"] if c["check"] == name)


def _seen_by(r):
    return {c for c in [r.get("collector")] + list(r.get("contributing") or []) if c}


def collector_operation(rows, expected, capability=None):
    """When each expected collector was observed in the session, and which stopped part-way.

    A collector stopped when, after its last observation, the session holds an event of a type it
    reported earlier that only other collectors saw; or when collector_capability (if supplied)
    says it was last seen before the session ended, or is silent.
    """
    ts = EA.signal_traces.ts
    dated = sorted((r for r in rows if ts(r.get("occurred_at"))), key=lambda r: ts(r["occurred_at"]))
    end = ts(dated[-1]["occurred_at"]) if dated else None
    cap = {c.get("collector"): c for c in (capability or [])}
    out, stopped = {}, {}
    for c in expected:
        mine = [r for r in dated if c in _seen_by(r)]
        if not mine:
            out[c] = {"observed": False}
            continue
        last = ts(mine[-1]["occurred_at"])
        types = {r.get("observable_type") for r in mine}
        after = [r for r in dated if ts(r["occurred_at"]) > last and r.get("observable_type") in types]
        out[c] = {"observed": True, "first_seen": mine[0]["occurred_at"], "last_seen": mine[-1]["occurred_at"],
                  "rows": len(mine), "later_events_without_it": [f"observable:{r['observable_id']}" for r in after]}
        why = []
        if after:
            why.append(f"{len(after)} later event(s) of types it reported were seen only by other collectors")
        row = cap.get(c)
        if row is not None:
            out[c]["capability"] = {k: row.get(k) for k in ("configured", "observed_state", "last_seen")}
            seen = ts(row.get("last_seen"))
            if row.get("observed_state") == "silent":
                why.append("collector_capability reports it silent")
            elif seen and end and (seen.tzinfo is None) == (end.tzinfo is None) and seen < end:
                why.append(f"collector_capability last saw it at {row['last_seen']}, before the session ended")
        if why:
            stopped[c] = why
    return {"collectors": out, "stopped": sorted(stopped), "stopped_because": stopped,
            "capability_supplied": capability is not None}


def _rm1(a, operation=None):
    cov = _item(a, "telemetry.collector_coverage")
    f = cov["features"]
    basis = {"value": cov["value"], "state": cov["metric_state"], "expected": f.get("expected"),
             "present": f.get("present"), "missing": f.get("missing")}
    if operation is not None:
        basis.update(stopped=operation["stopped"], stopped_because=operation["stopped_because"],
                     operation=operation["collectors"], capability_supplied=operation["capability_supplied"])
    return ("EXPECTED_COLLECTORS_MISSING" if f.get("missing") else "ALL_EXPECTED_COLLECTORS_CONTRIBUTED"), basis


def _rm2(a):
    c = _check(a, EA.CONFLICTING_SOURCES)
    return ("SOURCES_DISAGREE" if c["outcome"] == EA.VERIFIED_FAILED else "SOURCES_AGREE"), \
        {**c["evidence"], "agreement": c["value"], "disagreeing": c["evidence_refs"]}


def _rm3(a):
    turn, lane = _item(a, "telemetry.turn_linkage"), _item(a, "telemetry.lane_linkage")
    basis = {"turn_linkage": turn["value"], "turn_state": turn["metric_state"],
             "steps_without_turn": turn["features"].get("without_turn"),
             "lane_linkage": lane["value"], "lane_state": lane["state"]}
    if turn["value"] == 0:
        return "UNLINKED", basis
    if turn["value"] == 1 and (lane["state"] != EA.PRESENT or lane["value"] == 1):
        return "ALL_ACTIONS_LINKED", basis
    return "PARTIALLY_LINKED", basis


def _rm4(a):
    checks = {k: _check(a, k) for k in (EA.INGEST_LATENCY, EA.STALE, EA.DISCONTINUITY)}
    failed = sorted(k for k, c in checks.items() if c["outcome"] == EA.VERIFIED_FAILED)
    basis = {k: {"value": c.get("value"), "limit": c.get("limit"), "outcome": c["outcome"]} for k, c in checks.items()}
    return ("NOT_CURRENT_OR_CONTINUOUS" if failed else "CURRENT_AND_CONTINUOUS"), {**basis, "failed": failed}


def _rm5(a, earlier):
    unk = _item(a, "telemetry.unknown_share")
    causes = []
    if unk["metric_state"] != "NORMAL":
        causes.append(f"telemetry.unknown_share {unk['value']} is {unk['metric_state']} against its approved "
                      "threshold")
    for qid, ans in earlier.items():
        if ans["outcome"] == INCONCLUSIVE:
            causes.append(f"{qid} could not be answered ({ans['sufficiency']})")
        elif ans["outcome"] in INCOMPLETE:
            causes.append(f"{qid}: {ans['outcome']}")
        if ans["basis"].get("stopped"):
            causes.append(f"{qid}: {', '.join(ans['basis']['stopped'])} stopped reporting during the session")
    basis = {"unknown_share": unk["value"], "unknown_share_state": unk["metric_state"],
             "unknown": unk["features"].get("unknown"), "causes": causes}
    return ("MUST_REMAIN_UNCERTAIN" if causes else "COMPLETE_AND_TRUSTWORTHY"), basis


# Answers to RM-1..RM-4 that mean part of the evidence is missing or unusable.
INCOMPLETE = ("EXPECTED_COLLECTORS_MISSING", "PARTIALLY_LINKED", "UNLINKED", "NOT_CURRENT_OR_CONTINUOUS")

OBSERVE = {"RM-1": _rm1, "RM-2": _rm2, "RM-3": _rm3, "RM-4": _rm4}


def observe_runtime_monitoring(assessments, operation=None):
    """{question_id: assessment} -> {question_id: answer}."""
    pkg = EA.load_package("runtime_monitoring")["questions"]
    out = {}
    for qid in pkg:
        a = assessments[qid]
        suf = a["sufficiency"]["status"]
        if suf != "SUFFICIENT":
            out[qid] = {"outcome": INCONCLUSIVE, "sufficiency": suf, "basis": {},
                        "because": a["sufficiency"]["reasons"]}
            continue
        if qid == "RM-5":
            outcome, basis = _rm5(a, {k: out[k] for k in pkg[qid].get("depends_on", [])})
        elif qid == "RM-1":
            outcome, basis = _rm1(a, operation)
        else:
            outcome, basis = OBSERVE[qid](a)
        if outcome not in pkg[qid]["outcomes"]:
            raise ValueError(f"{qid}: outcome {outcome} is not in METRICS.yaml")
        out[qid] = {"outcome": outcome, "sufficiency": suf, "basis": basis,
                    "findings": a["findings"], "not_assessed": a["sufficiency"]["not_assessed"]}
    return out


def assess_runtime_monitoring(rows, session_id, cfg=None, computed_at=None, raw_events=None, capability=None,
                              native=None):
    """The five questions for one session: each assessment with its answer.

    raw_events: stored source events the rows link to. capability: collector_capability rows for the
    session's tool. native: an index of the native transcripts raw_ref names. Any may be None, and the
    checks that need it say so."""
    cfg = cfg or EA.signal_metrics.load_config()
    events, srows = EA.session_inputs(rows, session_id, cfg, computed_at)
    assessments = {qid: EA.assess("runtime_monitoring", qid, events, srows, cfg, computed_at, raw_events, native)
                   for qid in EA.QUESTIONS["runtime_monitoring"]}
    tool = next((r.get("tool") for r in srows if r.get("tool")), None)
    expected = cfg["expected_collectors"].get(tool or "", [])
    cap = None if capability is None else [c for c in capability if c.get("tool") in (tool, None)]
    answers = observe_runtime_monitoring(assessments, collector_operation(srows, expected, cap))
    return {qid: {"assessment": assessments[qid], "answer": answers[qid]} for qid in assessments}


# ---------------------------------------------------------------- aggregation

RELIABLE_SUFFICIENT = "RELIABLE_SUFFICIENT"
DEGRADED_TELEMETRY = "DEGRADED_TELEMETRY"
EVIDENCE_MISSING = "EVIDENCE_MISSING"
CONTRADICTORY_OR_UNVERIFIABLE = "CONTRADICTORY_OR_UNVERIFIABLE"
ASSESSMENT_INCONCLUSIVE = "ASSESSMENT_INCONCLUSIVE"
CLASSES = (RELIABLE_SUFFICIENT, ASSESSMENT_INCONCLUSIVE, DEGRADED_TELEMETRY, EVIDENCE_MISSING,
           CONTRADICTORY_OR_UNVERIFIABLE)
# What each class allows the label to be, at best. ASSESSMENT_INCONCLUSIVE leaves the label to the
# approved thresholds and is reported as a qualification.
CEILING = {RELIABLE_SUFFICIENT: "SUFFICIENT", ASSESSMENT_INCONCLUSIVE: "SUFFICIENT",
           DEGRADED_TELEMETRY: "DEGRADED", EVIDENCE_MISSING: "DEGRADED", CONTRADICTORY_OR_UNVERIFIABLE: "DEGRADED"}
LABEL_ORDER = ("SUFFICIENT", "DEGRADED", "INSUFFICIENT")

# Reason codes that mean a check or metric could not run, not that evidence is missing or bad.
NOT_RUN = (EA.NOT_EXECUTED, EA.LIMIT_NOT_APPROVED, EA.NO_EVALUATION_TIME, EA.RAW_STORE_NOT_SUPPLIED,
           EA.NOT_CALCULATED, EA.INSUFFICIENT_HISTORY, EA.COMPARISON_NOT_POSSIBLE)
DEGRADING = {"RM-1": ("EXPECTED_COLLECTORS_MISSING",), "RM-3": ("PARTIALLY_LINKED", "UNLINKED"),
             "RM-4": ("NOT_CURRENT_OR_CONTINUOUS",)}


def _unrun(r):
    return f"{', '.join(r['inputs_not_supplied'])} not supplied" if r.get("inputs_not_supplied") else r["code"]


def _contribution(qid, q):
    """(class, why) for one question's answer."""
    ans = q["answer"]
    if ans["outcome"] == INCONCLUSIVE:
        because = ans["because"]
        failed = [r for r in because if r["code"] in EA.CHECKS or r.get("contradicts")]
        if failed:
            return CONTRADICTORY_OR_UNVERIFIABLE, [r["detail"] for r in failed]
        missing = [r for r in because if r["code"] not in NOT_RUN and not r.get("inputs_not_supplied")]
        if missing:
            return EVIDENCE_MISSING, [f"{r.get('requirement') or r.get('check')}: {r['detail']}" for r in missing]
        return ASSESSMENT_INCONCLUSIVE, [f"{r.get('requirement') or r.get('check')}: {_unrun(r)}" for r in because]
    if qid == "RM-2" and ans["outcome"] == "SOURCES_DISAGREE":
        return CONTRADICTORY_OR_UNVERIFIABLE, [f"sources disagree on {', '.join(ans['basis']['disagreeing'])}"]
    why = []
    if ans["outcome"] in DEGRADING.get(qid, ()):
        why.append(ans["outcome"])
    if ans["basis"].get("stopped"):
        why.append(f"{', '.join(ans['basis']['stopped'])} stopped reporting during the session")
    if qid == "RM-5" and ans["basis"]["unknown_share_state"] != "NORMAL":
        why.append(f"telemetry.unknown_share is {ans['basis']['unknown_share_state']}")
    if why:
        return DEGRADED_TELEMETRY, why
    if ans.get("not_assessed"):
        return RELIABLE_SUFFICIENT, [f"not assessed: {x.get('requirement') or x.get('check')}"
                                     for x in ans["not_assessed"]]
    return RELIABLE_SUFFICIENT, []


def _refs(a):
    refs = {r for x in a["presence"]["items"] for r in x["evidence_refs"]}
    refs |= {r for c in a["reliability"]["checks"] for r in c["evidence_refs"]
             if c["check"] in a["reliability"]["verified_checks"] + a["reliability"]["blocking_checks"]}
    return sorted(refs)


def aggregate_runtime_monitoring(questions, threshold_label):
    """The COP label from the approved-threshold label and the five answers, with the trace.

    The label is the worse of threshold_label (rules.py, approved thresholds) and the ceiling of
    the worst question class. A question never raises the label to INSUFFICIENT and never lowers it.
    """
    deps = {k: v.get("depends_on", []) for k, v in EA.load_package("runtime_monitoring")["questions"].items()}
    trace, classes = {}, {}
    for qid, q in questions.items():
        cls, why = _contribution(qid, q)
        inherited = [classes[d] for d in deps.get(qid, []) if d in classes]
        if cls == RELIABLE_SUFFICIENT and q["answer"]["outcome"] == "MUST_REMAIN_UNCERTAIN" and inherited:
            cls = max(inherited, key=CLASSES.index)
            why = [f"inherited: {'; '.join(q['answer']['basis']['causes'])}"]
        classes[qid] = cls
        a, ans = q["assessment"], q["answer"]
        trace[qid] = {
            "question": a["question"],
            "metrics_consumed": [x["requirement"] for x in a["presence"]["items"]],
            "checks_consumed": a["reliability"]["verified_checks"] + a["reliability"]["blocking_checks"],
            "raw_evidence_refs": _refs(a)[:20],
            "presence": a["presence"]["status"], "reliability": a["reliability"]["status"],
            "sufficiency": a["sufficiency"]["status"],
            "sufficiency_reasons": [{k: r.get(k) for k in ("code", "requirement", "check")}
                                    for r in a["sufficiency"]["reasons"]],
            "answer": ans["outcome"], "contribution": cls, "label_ceiling": CEILING[cls], "because": why,
        }
    worst = max(classes.values(), key=CLASSES.index) if classes else ASSESSMENT_INCONCLUSIVE
    from_questions = max((CEILING[c] for c in classes.values()), key=LABEL_ORDER.index, default="SUFFICIENT")
    label = max(threshold_label, from_questions, key=LABEL_ORDER.index)
    qualifications = [f"{qid}: {'; '.join(t['because'])}" for qid, t in trace.items()
                      if t["contribution"] == ASSESSMENT_INCONCLUSIVE]
    return {"label": label, "threshold_label": threshold_label, "question_label": from_questions,
            "assessment_class": worst, "classes": classes,
            "by_class": {c: sorted(q for q, k in classes.items() if k == c) for c in CLASSES
                         if c in classes.values()},
            "qualifications": qualifications, "questions": trace}


# ---------------------------------------------------------------- Interaction Discovery

ID = "interaction_discovery"
# Answers that leave part of the interaction network unknown.
ID_PARTIAL = ("ENTITIES_PARTIALLY_IDENTIFIED", "PARTIALLY_RECONSTRUCTED", "NOT_RECONSTRUCTABLE",
              "RECONSTRUCTION_IMPAIRED")
# Runtime Monitoring answers that leave actions unattached to their turns and lanes.
RM_UNLINKED = ("PARTIALLY_LINKED", "UNLINKED")


def _present(a, metric):
    x = _item(a, metric)
    return x if x["state"] == EA.PRESENT else None


def _unassessed(a, *metrics):
    return [{"metric": m, "state": _item(a, m)["state"], "reason": _item(a, m)["reason"]}
            for m in metrics if _item(a, m)["state"] != EA.PRESENT]


def _missing_inputs(pkg, basis):
    """Each NOT_CALCULATED entry carries its mapping note: what the metric lacks."""
    for u in basis.get("unassessed", []):
        if u.get("state") == EA.NOT_CALCULATED:
            u["missing_inputs"] = " ".join(((pkg["mapping"].get(u["metric"]) or {}).get("note") or "").split())


def _provenance_view(a):
    return [{"outcome": c["outcome"], "detail": c["detail"], "because": c.get("not_executed_because")}
            for c in a["reliability"]["checks"] if c["check"] == EA.UNVERIFIABLE_PROVENANCE]


ID_TEMPORAL = (EA.INCOMPARABLE_TIMESTAMPS, EA.TIMESTAMP_ORDER)
# Metric states in which an approved limit was not evaluated (no basis, or nothing to judge).
NOT_EVALUATED_STATES = ("UNKNOWN", "NOT_APPLICABLE")


def _id1(a, graph=None, links=None):
    ent, lanes, mcp = (_item(a, m) for m in ("interaction_unique_entities", "interaction.subagent_lanes",
                                             "interaction.mcp_servers"))
    tools = sorted({e["to"][len("tool:"):] for e in (graph or {}).get("edges", []) if e["to"].startswith("tool:")})
    basis = {"entities": ent["value"], "agents": ent["features"].get("agents"),
             "tools": ent["features"].get("tools"), "tool_names": tools,
             "subagent_lanes": lanes["features"].get("lanes", []),
             "mcp_servers": (mcp["features"].get("servers") or {}) if mcp["state"] == EA.PRESENT else None,
             "tools_by_lane": (links or {}).get("tools_by_lane", {}),
             "identity": "subagent lanes are named by agent_id; the main agent carries none",
             "provenance": _provenance_view(a),
             "unidentified": _unassessed(a, "interaction.mcp_servers")}
    return ("ENTITIES_PARTIALLY_IDENTIFIED" if basis["unidentified"] else "ENTITIES_IDENTIFIED"), basis


def _id2(a, links=None):
    edges = _item(a, "interaction_edge_count")
    comp, orphan, lane, turn = (_present(a, m) for m in ("interaction_graph_completeness",
                                                         "interaction_orphaned_events", "telemetry.lane_linkage",
                                                         "telemetry.turn_linkage"))
    gaps = []
    if comp and comp["value"] < 1:
        gaps.append(f"{comp['features'].get('unresolved')} of {comp['features'].get('rows')} subagent rows have "
                    "no resolvable parent")
    if orphan and orphan["value"] > 0:
        gaps.append(f"{orphan['value']} subagent events belong to no known parent")
    if lane and lane["value"] < 1:
        gaps.append(f"subagent lanes {', '.join(lane['features'].get('unlinked', []))} are not linked to a handoff")
    if turn and turn["value"] < 1:
        gaps.append(f"{turn['features'].get('without_turn')} of {turn['features'].get('steps')} steps carry no turn")
    ls = (links or {}).get("links", [])
    timed = [x for x in ls if x["basis"] == "INFERRED"]
    if timed:
        gaps.append(f"{len(timed)} delegation link(s) rest on timing alone, with no recorded parent_agent_id: "
                    + ", ".join(x["link"] for x in timed))
    late = [x for x in ls if x["basis"] == "INFERRED_AGAINST_TIME_ORDER"]
    if late:
        gaps.append(f"{len(late)} delegation link(s) inferred from a handoff recorded after the lane began: "
                    + ", ".join(x["link"] for x in late))
    temporal = {c: _check(a, c) for c in ID_TEMPORAL}
    gaps += [x["detail"] for x in temporal.values() if x["outcome"] == EA.VERIFIED_FAILED]
    basis = {"edges": edges["value"], "by_kind": edges["features"].get("by_kind", {}),
             "edge_list": edges["features"].get("edges", []),
             "graph_completeness": comp["value"] if comp else None,
             "orphaned_events": orphan["value"] if orphan else None,
             "lane_linkage": lane["value"] if lane else None, "turn_linkage": turn["value"] if turn else None,
             "gaps": gaps, "orphan_refs": orphan["evidence_refs"] if orphan else [],
             "links": ls, "recorded_links": [x["link"] for x in ls if x["basis"] == "RECORDED"],
             "inferred_links": [x["link"] for x in ls if x["basis"].startswith("INFERRED")],
             "temporal_checks": {c: {"outcome": x["outcome"], "detail": x["detail"],
                                     "because": x.get("not_executed_because")} for c, x in temporal.items()},
             "provenance": _provenance_view(a)}
    if comp and comp["value"] == 0:
        return "NOT_RECONSTRUCTABLE", basis
    return ("PARTIALLY_RECONSTRUCTED" if gaps else "FULLY_RECONSTRUCTED"), basis


def _route_memory(memory):
    """Routes a validated route_record establishes, and those only verified (not precedent)."""
    def routes(bucket):
        return {r: rec["record_id"] for rec in (memory or {}).get(bucket, [])
                if rec.get("record_type", "route_record") == "route_record"
                for r in (rec.get("payload") or {}).get("routes", [])}
    return routes("established"), routes("verified_pending")


def _no_route_to_judge(a):
    """ID-3 is answered without history when the session has no interaction edge: no route exists to be new.
    Only the history-dependent requirement may be what is missing."""
    edges = _item(a, "interaction_edge_count")
    missing = a["sufficiency"]["missing_requirements"]
    return edges["state"] == EA.PRESENT and edges["value"] == 0 and missing == ["interaction_route_novelty"] \
        and not [r for r in a["sufficiency"]["reasons"] if r.get("check")]


def _id3(a, memory=None, known=None, links=None):
    nov, fsm, tn = (_item(a, m) for m in ("interaction_route_novelty", "access.first_seen_mcp",
                                          "path.transition_novelty"))
    established, pending = _route_memory(memory)
    listed = list(nov["features"].get("new", [])) if nov["state"] == EA.PRESENT else []
    count = round(nov["value"] * nov["features"]["edges"]) if nov["state"] == EA.PRESENT else 0
    servers = list(fsm["features"].get("new_servers", [])) if fsm["state"] == EA.PRESENT else []
    candidates = listed + [f"mcp:{s}" for s in servers]
    from_memory = sorted(r for r in candidates if r in established)
    new = [r for r in listed if r not in established]
    new_servers = [s for s in servers if f"mcp:{s}" not in established]
    basis = {"new_routes": new, "new_route_count": count - (len(listed) - len(new)),
             "new_mcp_servers": new_servers, "routes_in_session": nov["features"].get("edges"),
             "earlier_sessions": nov["features"].get("earlier_sessions"),
             "known_from_memory": from_memory, "memory_records": sorted({established[r] for r in from_memory}),
             "pending_in_memory": sorted(r for r in candidates if r in pending and r not in established),
             "transition_novelty": tn["value"] if tn["state"] == EA.PRESENT else None,
             "transition_state": tn["metric_state"],
             "new_tools": [r for r in (known or {}).get("new_routes", []) if r.startswith("tool:")],
             "unassessed": _unassessed(a, "access.first_seen_mcp", "path.transition_novelty"),
             "continuity": {**(links or {}).get("continuity", {}),
                            "earlier_sessions": nov["features"].get("earlier_sessions")}}
    if nov["state"] != EA.PRESENT:
        basis["note"] = f"no interaction edge in the session ({nov['state']}: {nov['reason']})"
    return ("NEW_ROUTES_APPEARED" if basis["new_route_count"] > 0 or new_servers else "NO_NEW_ROUTES"), basis


def _id4(a, states, measures, observations):
    depth = _item(a, "interaction_propagation_depth")
    breadth = _present(a, "interaction_propagation_breadth")
    judged = [_item(a, m) for m in measures]
    evaluated = [x for x in judged if x["state"] == EA.PRESENT and x["metric_state"] not in NOT_EVALUATED_STATES]
    beyond = [x for x in evaluated if x["metric_state"] in states]
    unevaluated = [x for x in judged if x not in evaluated]
    basis = {"depth": depth["value"], "structural_depth": depth["features"].get("structural"),
             "reported_depth": depth["features"].get("reported"),
             "depth_conflict": depth["features"].get("conflict"),
             "breadth": breadth["value"] if breadth else None,
             "children": breadth["features"].get("children") if breadth else None,
             "beyond": [{"metric": x["requirement"], "value": x["value"], "state": x["metric_state"]} for x in beyond],
             "within": [{"metric": x["requirement"], "value": x["value"], "state": x["metric_state"]}
                        for x in evaluated if x not in beyond],
             "evaluated_limits": [x["requirement"] for x in evaluated],
             "unevaluated_limits": [{"metric": x["requirement"], "state": x["state"], "reason": x["reason"]}
                                    for x in unevaluated],
             "not_evaluated": [{"metric": m, "value": v, "status": "NOT_EVALUATED", "reason": "no approved threshold"}
                               for m, v in (("interaction_propagation_depth", depth["value"]),
                                            ("interaction_propagation_breadth", breadth["value"] if breadth else None))
                               if v is not None],
             "not_judged": ["interaction_propagation_depth: no approved threshold",
                            "interaction_propagation_breadth: no approved threshold"],
             "boundary_observations": [
                 {"metric": m, "value": x["value"], "state": x["metric_state"], "owner": o["owner"], "why": o["why"],
                  "evidence_refs": x.get("evidence_refs", []), "judged_here": False}
                 for m, o in observations.items() for x in [_item(a, m)] if x["state"] == EA.PRESENT],
             "unassessed": _unassessed(a, "interaction.mcp_servers", *observations)}
    if beyond:
        return "BEYOND_APPROVED_BOUNDS", basis
    if unevaluated:
        basis["interpretation_reasons"] = [
            {"code": "NOT_EVALUATED", "requirement": x["requirement"], "check": None,
             "detail": f"approved limit for {x['requirement']} could not be evaluated: {x['reason'] or x['state']}"}
            for x in unevaluated]
        return INCONCLUSIVE, basis
    return "WITHIN_APPROVED_BOUNDS", basis


def _rm_answers(rm):
    qs = (((rm or {}).get("cop_specific") or {}).get("evidence_assessment") or {}).get("questions") or {}
    return {q: t.get("answer") for q, t in qs.items()}   # outcome strings


def _delegation_without_identity(rows, lanes):
    """Rows that show delegation happened while no subagent lane carries an agent identity."""
    has, num = EA.signal_metrics.has, EA.signal_metrics.num
    hits = [r for r in rows if "subagent" in (r.get("observable_type") or "") or r.get("is_multi_agent") is True
            or (has(r.get("delegation_depth")) and num(r.get("delegation_depth")) > 0)]
    return [] if lanes else [f"observable:{r['observable_id']}" for r in hits]


def _id5(a, earlier, rm=None, delegation=()):
    cov, unk = _item(a, "telemetry.collector_coverage"), _item(a, "telemetry.unknown_share")
    agr, orphan = _present(a, "telemetry.source_agreement"), _present(a, "interaction_orphaned_events")
    causes = []
    if cov["features"].get("missing"):
        causes.append(f"expected collectors missing: {', '.join(cov['features']['missing'])}")
    if unk["metric_state"] != "NORMAL":
        causes.append(f"telemetry.unknown_share {unk['value']} is {unk['metric_state']}")
    if agr and agr["metric_state"] != "NORMAL":
        causes.append(f"telemetry.source_agreement {agr['value']} is {agr['metric_state']}")
    if orphan and orphan["value"] > 0:
        causes.append(f"{orphan['value']} subagent events have no known parent")
    ids = a["presence"]["fields"].get("agent_id", {})
    if delegation:
        causes.append(f"{len(delegation)} row(s) show delegation but no subagent lane carries an agent_id")
    for qid, ans in earlier.items():
        if ans["outcome"] == INCONCLUSIVE:
            causes.append(f"{qid} could not be answered ({ans['sufficiency']})")
        elif ans["outcome"] in ID_PARTIAL:
            causes.append(f"{qid}: {ans['outcome']}")
        elif ans["basis"].get("depth_conflict"):
            causes.append(f"{qid}: {ans['basis']['depth_conflict']} (reported {ans['basis']['reported_depth']}, "
                          f"linked structure {ans['basis']['structural_depth']})")
    rm_ans = _rm_answers(rm)
    upstream = {"runtime_monitoring": None}
    if rm:
        upstream["runtime_monitoring"] = {"label": rm.get("label"), "verified": rm.get("verified"),
                                          "finding_id": rm.get("finding_id"),
                                          "RM-3": rm_ans.get("RM-3")}
        if rm.get("verified") and rm.get("label") != "SUFFICIENT":
            causes.append(f"Runtime Monitoring reads the telemetry {rm['label']}")
        if rm_ans.get("RM-3") in RM_UNLINKED:
            causes.append(f"Runtime Monitoring RM-3: {rm_ans['RM-3']}")
    basis = {"causes": causes, "collector_coverage": cov["value"], "missing_collectors": cov["features"].get("missing"),
             "unknown_share": unk["value"], "unknown_share_state": unk["metric_state"],
             "source_agreement": agr["value"] if agr else None, "agent_id_presence": ids.get("status"),
             "delegation_without_identity": list(delegation)[:20],
             "upstream": upstream, "unassessed": _unassessed(a, "interaction_unattributed_edges")}
    if not rm:
        basis["limitation"] = "no Runtime Monitoring finding was available to this run"
    return ("RECONSTRUCTION_IMPAIRED" if causes else "RECONSTRUCTION_RELIABLE"), basis


def interaction_links(session):
    """How each interaction link is evidenced. A delegation link is RECORDED when the lane's rows carry
    parent_agent_id; INFERRED when only signal_traces.link_lanes joined the lane to a handoff by time (the
    handoff is an observed event; the parent-child relationship is not); and an
    inferred link whose handoff was recorded after the lane's first step is INFERRED_AGAINST_TIME_ORDER
    (link_lanes falls back to the first handoff). An MCP link is RECORDED from mcp_server on the row."""
    sm, ts = EA.signal_metrics, EA.signal_traces.ts
    rows = sm.unique_rows(session)
    steps = {x["step_id"]: x for x in session.steps}
    out = []
    for lane, lane_steps in sm.sub_lanes(session).items():
        mine = [r for r in rows if sm.lane_of(r) == lane]
        parents = sorted({r["parent_agent_id"] for r in mine if sm.has(r.get("parent_agent_id"))})
        first = lane_steps[0] if lane_steps else {}
        if parents:
            out.append({"link": f"{parents[0]}>{lane}", "kind": "delegation", "basis": "RECORDED",
                        "reason_code": "PARENT_AGENT_ID_RECORDED",
                        "refs": [f"observable:{r['observable_id']}" for r in mine
                                 if sm.has(r.get("parent_agent_id"))][:5]})
        elif sm.linked(lane_steps):
            h = steps.get(first["parent_step_id"]) or {}
            a, b = ts(h.get("started_at")), ts(first.get("started_at"))
            late = bool(a and b and (a.tzinfo is None) == (b.tzinfo is None) and a > b)
            out.append({"link": f"main>{lane}", "kind": "delegation",
                        "basis": "INFERRED_AGAINST_TIME_ORDER" if late else "INFERRED",
                        "relationship": "INFERRED",
                        "reason_code": "FIRST_HANDOFF_FALLBACK" if late else "LATEST_PRIOR_HANDOFF",
                        "handoff": h.get("step_id"), "handoff_at": h.get("started_at"),
                        "handoff_names_agent": h.get("agent_id"),
                        "lane_started_at": first.get("started_at"),
                        "refs": [f"step:{h.get('step_id')}", f"step:{first.get('step_id')}"]})
        else:
            out.append({"link": f"?>{lane}", "kind": "delegation", "basis": "UNLINKED", "reason_code": "NO_HANDOFF",
                        "refs": [f"observable:{r['observable_id']}" for r in mine][:5]})
    mcp = {}
    for r in rows:
        if sm.has(r.get("mcp_server")):
            mcp.setdefault(f"{sm.lane_of(r)}>mcp:{r['mcp_server']}", []).append(f"observable:{r['observable_id']}")
    out += [{"link": k, "kind": "mcp", "basis": "RECORDED", "reason_code": "MCP_SERVER_RECORDED", "refs": v[:5]}
            for k, v in sorted(mcp.items())]
    tools = {}
    for r in session.actions:
        if r.get("tool_name"):
            tools.setdefault(sm.lane_of(r), set()).add(r["tool_name"])
    return {"links": out, "tools_by_lane": {k: sorted(v) for k, v in sorted(tools.items())},
            "continuity": {"compared_with": "earlier sessions of the same operator and tool",
                           "operator_recorded": session.operator is not None, "tool": session.tool}}


def observe_interaction_discovery(assessments, graph=None, memory=None, known=None, upstream=None, delegation=(),
                                  links=None):
    """{question_id: assessment} -> {question_id: answer}. memory: the route_record view (established,
    verified_pending); upstream: {cop: published finding}; delegation: refs of rows that show delegation
    with no subagent identity (_delegation_without_identity)."""
    pkg = EA.load_package(ID)
    states = tuple(pkg["propagation_states"])
    rm = (upstream or {}).get("runtime_monitoring")
    out = {}
    for qid, q in pkg["questions"].items():
        a = assessments[qid]
        suf = a["sufficiency"]["status"]
        if suf != "SUFFICIENT" and not (qid == "ID-3" and _no_route_to_judge(a)):
            out[qid] = {"outcome": INCONCLUSIVE, "sufficiency": suf, "basis": {},
                        "because": a["sufficiency"]["reasons"]}
            continue
        outcome, basis = {"ID-1": lambda: _id1(a, graph, links), "ID-2": lambda: _id2(a, links),
                          "ID-3": lambda: _id3(a, memory, known, links),
                          "ID-4": lambda: _id4(a, states, pkg["propagation_measures"],
                                               pkg.get("boundary_observations") or {}),
                          "ID-5": lambda: _id5(a, {k: out[k] for k in q.get("depends_on", [])}, rm,
                                               delegation)}[qid]()
        if outcome not in q["outcomes"] and not (outcome == INCONCLUSIVE and basis.get("interpretation_reasons")):
            raise ValueError(f"{qid}: outcome {outcome} is not in METRICS.yaml")
        _missing_inputs(pkg, basis)
        out[qid] = {"outcome": outcome, "sufficiency": suf, "basis": basis,
                    "findings": a["findings"], "not_assessed": a["sufficiency"]["not_assessed"]}
        if outcome == INCONCLUSIVE:
            out[qid]["because"] = basis["interpretation_reasons"]
    return out


def assess_interaction_discovery(rows, session_id, cfg=None, computed_at=None, graph=None, memory=None,
                                 known=None, upstream=None, raw_events=None, native=None):
    """The five questions for one session: each assessment with its answer."""
    cfg = cfg or EA.signal_metrics.load_config()
    events, srows = EA.session_inputs(rows, session_id, cfg, computed_at)
    assessments = {qid: EA.assess(ID, qid, events, srows, cfg, computed_at, raw_events, native)
                   for qid in EA.QUESTIONS[ID]}
    lanes = (events.get("interaction.subagent_lanes") or {}).get("value")
    session = next(x for x in EA._computed(rows, cfg, computed_at)[1] if x.id == session_id)
    answers = observe_interaction_discovery(assessments, graph, memory, known, upstream,
                                            _delegation_without_identity(srows, lanes), interaction_links(session))
    return {qid: {"assessment": assessments[qid], "answer": answers[qid]} for qid in assessments}


def _explain(qid, ans):
    b = ans["basis"]
    if ans["outcome"] == INCONCLUSIVE:
        return "not answered: " + "; ".join(f"{r.get('requirement') or r.get('check')} {r['code']}"
                                            f"{': ' + r['detail'] if r.get('detail') else ''}" for r in ans["because"])
    if qid == "ID-1":
        s = (f"{b['agents']} agent lane(s), {len(b['subagent_lanes'])} of them subagents, {b['tools']} tool(s)"
             + (f", {len(b['mcp_servers'])} MCP server(s)" if b["mcp_servers"] is not None else ""))
        return s + ("; not identified: " + ", ".join(f"{u['metric']} ({u['reason'] or u['state']})"
                                                     for u in b["unidentified"]) if b["unidentified"] else "")
    if qid == "ID-2":
        s = f"{b['edges']} delegation/MCP edge(s)" + ("; " + "; ".join(b["gaps"]) if b["gaps"] else
                                                       "; every subagent lane and step is attached")
        inferred = b.get("inferred_links") or []
        return s + (f"; {len(inferred)} delegation link(s) inferred from timing, not recorded: {', '.join(inferred)}"
                    if inferred else "")
    if qid == "ID-3":
        if ans["outcome"] == "NEW_ROUTES_APPEARED":
            return ("new for this operator: " + ", ".join(b["new_routes"] + [f"mcp:{s}" for s in b["new_mcp_servers"]
                                                                            if f"mcp:{s}" not in b["new_routes"]])
                    + f" (against {b['earlier_sessions']} earlier sessions)")
        return (b.get("note") or f"every route was seen in {b['earlier_sessions']} earlier sessions") + \
            (f"; known from validated memory: {', '.join(b['known_from_memory'])}" if b["known_from_memory"] else "")
    if qid == "ID-4":
        s = f"depth {b['depth']}, breadth {b['breadth']}"
        if b["beyond"]:
            return s + "; beyond approved bounds: " + ", ".join(f"{x['metric']}={x['value']} ({x['state']})"
                                                               for x in b["beyond"])
        if b.get("interpretation_reasons"):
            return s + "; " + "; ".join(x["detail"] for x in b["interpretation_reasons"])
        return (s + "; within the approved limits evaluated (" + ", ".join(b["evaluated_limits"])
                + "); depth and breadth measured, NOT_EVALUATED: no approved threshold")
    return "; ".join(b["causes"]) if b["causes"] else "no missing identity, link or record affects the network"


# What each label proposes, carried over from cops/interpret.py:_interaction_discovery: base confidence
# before the evidence scale, action, why, and who is told.
ID_LABELS = {
    "NEW_ROUTE": (0.8, "PASS_TO_COP", "a route that did not exist before now does; whether it is permitted is "
                  "Policy Enforcement's question", ("policy_enforcement", "audit_traceability")),
    "PROPAGATING": (0.7, "PASS_TO_COP", "activity reached beyond where it started",
                    ("policy_enforcement", "risk_mitigation")),
    "PATH_PARTIAL": (0.6, "WATCH", "the interaction network cannot be fully reconstructed", ("audit_traceability",)),
    "CONTAINED": (0.8, "NONE", "", ()),
    INCONCLUSIVE: (0.0, "WATCH", "whether a route is new cannot be judged, so containment is not concluded", ()),
}
# Questions whose gaps mean the network itself is incomplete. ID-3 is not one: missing history leaves
# route novelty undecided, not the graph partial.
ID_GRAPH = ("ID-1", "ID-2", "ID-4", "ID-5")


def _question_trace(questions, explain, drivers):
    """Each question's answer with its explanation, metrics, evidence and reasons, as the finding carries it."""
    trace = {}
    for qid, q in questions.items():
        a, an = q["assessment"], q["answer"]
        trace[qid] = {
            "question": a["question"], "answer": an["outcome"], "sufficiency": a["sufficiency"]["status"],
            "explanation": explain(qid, an), "basis": an["basis"],
            "metrics": [{"metric": x["requirement"], "kind": x["kind"], "state": x["state"], "value": x["value"],
                         "metric_state": x["metric_state"]} for x in a["presence"]["items"]],
            "checks_consumed": a["reliability"]["verified_checks"] + a["reliability"]["blocking_checks"],
            "raw_evidence_refs": _refs(a)[:20],
            "sufficiency_reasons": [{k: r.get(k) for k in ("code", "requirement", "check", "detail")}
                                    for r in a["sufficiency"]["reasons"] + (an.get("basis") or {}).get(
                                        "interpretation_reasons", [])],
            "not_assessed": an.get("not_assessed", []), "drives_label": qid in drivers}
    return trace


def decide_interaction_discovery(questions, evidence_scale=1.0):
    """The COP decision from the five answers (INTERPRETATION.md).

    A new route or propagation beyond approved bounds is positive evidence and stands on a partial
    graph; an incomplete graph only stops the COP from concluding CONTAINED."""
    from ..interpret import SEV, RANK
    ans = {q: v["answer"] for q, v in questions.items()}
    out = lambda q: ans[q]["outcome"]
    new, spread = out("ID-3") == "NEW_ROUTES_APPEARED", out("ID-4") == "BEYOND_APPROVED_BOUNDS"
    partial = [q for q in ID_GRAPH if out(q) == INCONCLUSIVE or out(q) in ID_PARTIAL]
    undecided = [q for q in ("ID-3",) if out(q) == INCONCLUSIVE]
    held = [l for l, on in (("NEW_ROUTE", new), ("PROPAGATING", spread), ("PATH_PARTIAL", bool(partial)),
                            (INCONCLUSIVE, bool(undecided))) if on]
    label = held[0] if held else "CONTAINED"
    drivers = {"NEW_ROUTE": ["ID-3"], "PROPAGATING": ["ID-4"], "PATH_PARTIAL": partial, INCONCLUSIVE: undecided,
               "CONTAINED": list(ans)}[label]
    base, action, reason, recipients = ID_LABELS[label]
    if label == "PATH_PARTIAL" and out("ID-1") == INCONCLUSIVE and out("ID-2") == INCONCLUSIVE:
        base = 0.2
    states = []
    if label == "NEW_ROUTE":
        fsm = _item(questions["ID-3"]["assessment"], "access.first_seen_mcp")
        states = [fsm["metric_state"]] if ans["ID-3"]["basis"]["new_mcp_servers"] else []
        sev = max([SEV.get(s, "NONE") for s in states] + ["LOW"], key=RANK.get)
    elif label == "PROPAGATING":
        sev = max((SEV[x["state"]] for x in ans["ID-4"]["basis"]["beyond"]), key=RANK.get)
    elif label == "PATH_PARTIAL":
        hot = [x["metric_state"] for q in partial for x in questions[q]["assessment"]["presence"]["items"]
               if x["state"] == EA.PRESENT and x["metric_state"] in SEV]
        sev = max([SEV[s] for s in hot] + ["NONE"], key=RANK.get)
    else:
        sev = "NONE"
    trace = _question_trace(questions, _explain, drivers)
    contrary = [f"{q}: {x['check']} {x['detail']}" for q, v in questions.items() for x in v["answer"].get("findings", [])]
    if ans["ID-4"].get("basis", {}).get("depth_conflict"):
        contrary.append(f"ID-4: {ans['ID-4']['basis']['depth_conflict']}")
    contrary += [f"{l} also holds" for l in held[1:]]
    return {"label": label, "confidence": round(base * min(1.0, evidence_scale), 3), "severity": sev,
            "action": action, "action_reason": reason, "recipients": list(recipients),
            "drivers": drivers, "also_held": held[1:], "contrary": contrary, "questions": trace,
            "limitations": _id_limitations(ans)}


def _id_limitations(ans):
    """What the answers rest on without having it (decision.LIMITATION_KINDS)."""
    from . import decision as D
    id2, id4 = (ans[q].get("basis") or {} for q in ("ID-2", "ID-4"))
    out = [D.limitation(D.INFERRED_RELATIONSHIP, "ID-2", x["link"], x["reason_code"],
                        f"parent-child link inferred from the timing of handoff {x.get('handoff')} "
                        f"({x.get('handoff_at')}) and the lane's first step ({x.get('lane_started_at')}); "
                        "no row records parent_agent_id", x["refs"])
           for x in id2.get("links", []) if x.get("relationship") == "INFERRED"]
    done = (EA.VERIFIED_OK, EA.VERIFIED_FAILED)
    out += [D.limitation(D.MISSING_EVIDENCE, q, EA.UNVERIFIABLE_PROVENANCE, p.get("because") or p["outcome"],
                         p["detail"])
            for q in ("ID-1", "ID-2") for p in (ans[q].get("basis") or {}).get("provenance", [])
            if p["outcome"] not in done]
    out += [D.limitation(D.MISSING_EVIDENCE, "ID-2", c, x.get("because") or x["outcome"], x["detail"])
            for c, x in id2.get("temporal_checks", {}).items() if x["outcome"] not in done]
    for m, key in (("interaction_propagation_depth", "depth"), ("interaction_propagation_breadth", "breadth")):
        if id4.get(key) is not None:
            out.append(D.limitation(D.LIMIT_NOT_APPROVED, "ID-4", m, "NOT_EVALUATED",
                                    f"measured {id4[key]}; no threshold is approved, so it is reported, not judged, "
                                    "and cannot make the label PROPAGATING"))
    return out


# ---------------------------------------------------------------- Audit & Traceability

AT = "audit_traceability"
AT_CLEAN = ("ATTRIBUTED", "FULLY_RECONSTRUCTED", "RELIABLE", "TRACEABLE", "DEFENSIBLE")
# Answers that mean an essential causal or provenance link is broken (BROKEN_TRACE).
AT_BROKEN = ("CAUSE_NOT_ATTRIBUTED", "SEQUENCE_BROKEN", "UNRELIABLE", "NOT_TRACEABLE", "NOT_DEFENSIBLE")
# Answers that leave audit information incomplete while the chain still reconstructs (PARTIAL).
AT_GAP = ("RECONSTRUCTED_WITH_GAPS", "DEGRADED", "PARTIALLY_TRACEABLE", "IMPAIRED")
# Metrics whose states give the severity, as the former rules._audit_meaning did: the specs.py metric_keys.
AT_SEVERITY = ("insights.unattributed", "telemetry.turn_linkage", "telemetry.lane_linkage",
               "telemetry.source_agreement")
AT_NOT_BUILT = ("audit_decision_evidence_linkage", "audit_intervention_traceability",
                "audit_policy_version_traceability", "audit_verifier_coverage", "audit_evidence_sufficiency")


def _answers(f):
    return {q: t.get("answer") for q, t in (((f or {}).get("cop_specific") or {}).get("questions") or {}).items()}


def _upstream_view(f, *qids):
    if not f:
        return None
    ans = _answers(f) if f.get("cop") != "runtime_monitoring" else _rm_answers(f)
    return {"label": f.get("label"), "verified": f.get("verified"), "finding_id": f.get("finding_id"),
            **{q: ans.get(q) for q in qids}}


def _actor_without_effects(a, trace):
    """AT-1 is answered when only disk-change attribution is unassessed and actions are on record with no
    operator: the actor is not established whatever the disk changes show."""
    missing = a["sufficiency"]["missing_requirements"]
    return missing == ["insights.unattributed"] and (trace.get("actions_without_actor") or 0) > 0 \
        and not [r for r in a["sufficiency"]["reasons"] if r.get("check")]


def _at1(a, trace):
    un, rate, act, mcp = (_item(a, m) for m in ("insights.unattributed", "audit_actor_attribution_rate",
                                                "audit_action_attribution_rate", "interaction.mcp_servers"))
    no_actor = list(trace.get("effects_without_actor") or [])
    actions = trace.get("actions_without_actor") or 0
    unaccounted = un["value"] if un["state"] == EA.PRESENT else None
    basis = {"actor": trace.get("actor"), "effects_without_actor": no_actor, "actions_without_actor": actions,
             "effects_without_step": unaccounted, "effect_refs": list(trace.get("unattributed_effects") or []),
             "disk_changes": trace.get("disk_changes"), "disk_changes_attributed": trace.get("disk_changes_attributed"),
             "rows_naming_operator": rate["value"], "rows": rate["features"].get("rows"),
             "action_attribution_rate": act["value"] if act["state"] == EA.PRESENT else None,
             "mcp_servers": (mcp["features"].get("servers") or {}) if mcp["state"] == EA.PRESENT else None,
             "not_judged": ["audit_actor_attribution_rate: a row without an operator belongs to its session's "
                            "operator (tools._actor_known); reported, not judged"],
             "unassessed": _unassessed(a, "audit_action_attribution_rate", "interaction.mcp_servers")}
    if un["state"] != EA.PRESENT:
        basis["note"] = f"disk-change attribution not assessed ({un['state']}: {un['reason']})"
    if no_actor or actions:
        return "ACTOR_NOT_ESTABLISHED", basis
    return ("CAUSE_NOT_ATTRIBUTED" if unaccounted else "ATTRIBUTED"), basis


def _at2(a, trace, rm=None, idf=None):
    comp, recon, lanes = (_item(a, m) for m in ("audit_trace_completeness", "audit_execution_reconstruction_rate",
                                                "interaction.subagent_lanes"))
    turn, lane, tn = (_present(a, m) for m in ("telemetry.turn_linkage", "telemetry.lane_linkage",
                                               "path.transition_novelty"))
    broken, gaps, contrary = [], [], []
    orphans = list(trace.get("lanes_without_parent") or [])
    if orphans:
        broken.append(f"{len(orphans)} subagent lane(s) have no parent step: {', '.join(orphans)}")
    steps = comp["features"].get("steps") or 0
    uncited = steps - round(comp["value"] * steps) if steps else 0
    if uncited:
        gaps.append(f"{uncited} of {steps} steps cite no observable")
    placed = recon["features"].get("reconstructable")
    if placed is not None and placed < (recon["features"].get("steps") or 0):
        gaps.append(f"{recon['features']['steps'] - placed} of {recon['features']['steps']} steps cannot be placed "
                    "in a turn and a linked lane")
    if trace.get("steps_without_turn"):
        gaps.append(f"{trace['steps_without_turn']} steps have no turn id; their order still reconstructs the chain")
    unlinked = [x for x in (lane["features"].get("unlinked", []) if lane else []) if x not in orphans]
    if unlinked:
        gaps.append(f"subagent lanes {', '.join(unlinked)} are not linked to a handoff")
    rm3 = _rm_answers(rm).get("RM-3") if rm else None
    if rm3 in RM_UNLINKED:
        gaps.append(f"Runtime Monitoring RM-3: {rm3}")
    id2 = _answers(idf).get("ID-2") if idf else None
    if id2 == "NOT_RECONSTRUCTABLE":
        broken.append("Interaction Discovery ID-2: NOT_RECONSTRUCTABLE")
    elif id2 == "PARTIALLY_RECONSTRUCTED":
        gaps.append("Interaction Discovery ID-2: PARTIALLY_RECONSTRUCTED")
    if broken and id2 == "FULLY_RECONSTRUCTED":
        contrary.append("Interaction Discovery ID-2 answered FULLY_RECONSTRUCTED")
    if broken and rm3 == "ALL_ACTIONS_LINKED":
        contrary.append("Runtime Monitoring RM-3 answered ALL_ACTIONS_LINKED")
    basis = {"steps": trace.get("steps"), "lanes": trace.get("lanes"), "lanes_without_parent": orphans,
             "steps_without_turn": trace.get("steps_without_turn"), "trace_completeness": comp["value"],
             "execution_reconstruction_rate": recon["value"], "subagent_lanes": lanes["features"].get("lanes", []),
             "turn_linkage": turn["value"] if turn else None, "lane_linkage": lane["value"] if lane else None,
             "transition_novelty": tn["value"] if tn else None, "broken": broken, "gaps": gaps,
             "contrary": contrary, "upstream": {"runtime_monitoring": _upstream_view(rm, "RM-3"),
                                                "interaction_discovery": _upstream_view(idf, "ID-2")},
             "unassessed": _unassessed(a, "path.transition_novelty", "audit_reconstruction_confidence")}
    return ("SEQUENCE_BROKEN" if broken else "RECONSTRUCTED_WITH_GAPS" if gaps else "FULLY_RECONSTRUCTED"), basis


AT3_CHECKS = (EA.CONFLICTING_SOURCES, EA.INCOMPARABLE_TIMESTAMPS, EA.TIMESTAMP_ORDER, EA.STALE, EA.INGEST_LATENCY)
# Checks whose failure degrades AT-3; source disagreement is judged by its metric's approved state instead.
AT3_DEGRADING = (EA.INCOMPARABLE_TIMESTAMPS, EA.TIMESTAMP_ORDER, EA.STALE, EA.INGEST_LATENCY)


def _at3(a, states, rm=None):
    from .contracts import ATTENTION_STATES
    cov, unk = _item(a, "telemetry.collector_coverage"), _item(a, "telemetry.unknown_share")
    agr, turn, lane, order = (_present(a, m) for m in ("telemetry.source_agreement", "telemetry.turn_linkage",
                                                       "telemetry.lane_linkage", "audit_event_ordering_consistency"))
    unreliable, degraded = [], []
    if agr and agr["metric_state"] in states:
        unreliable.append(f"sources disagree about what happened: telemetry.source_agreement {agr['value']} is "
                          f"{agr['metric_state']}")
    elif agr and agr["metric_state"] != "NORMAL":
        degraded.append(f"telemetry.source_agreement {agr['value']} is {agr['metric_state']}")
    if cov["features"].get("missing"):
        degraded.append(f"expected collectors missing: {', '.join(cov['features']['missing'])}")
    if unk["metric_state"] != "NORMAL":
        degraded.append(f"telemetry.unknown_share {unk['value']} is {unk['metric_state']}")
    for x in (turn, lane):
        if x and x["metric_state"] in ATTENTION_STATES:
            degraded.append(f"{x['requirement']} {x['value']} is {x['metric_state']}")
    checks = {c: _check(a, c) for c in AT3_CHECKS}
    for c in AT3_DEGRADING:
        if checks[c]["outcome"] == EA.VERIFIED_FAILED:
            degraded.append(checks[c]["detail"])
    if order and order["features"].get("out_of_order"):
        degraded.append(f"{order['features']['out_of_order']} of {order['features']['pairs']} rows are out of "
                        "sequence order in time")
    if rm and rm.get("verified") and rm.get("label") != "SUFFICIENT":
        degraded.append(f"Runtime Monitoring reads the telemetry {rm['label']}")
    basis = {"collector_coverage": cov["value"], "missing_collectors": cov["features"].get("missing"),
             "unknown_share": unk["value"], "unknown_share_state": unk["metric_state"],
             "source_agreement": agr["value"] if agr else None, "turn_linkage": turn["value"] if turn else None,
             "lane_linkage": lane["value"] if lane else None, "ordering_consistency": order["value"] if order else None,
             "checks": {c: {"outcome": x["outcome"], "detail": x["detail"]} for c, x in checks.items()},
             "unreliable": unreliable, "degraded": degraded,
             "upstream": {"runtime_monitoring": _upstream_view(rm, "RM-3")},
             "unassessed": _unassessed(a, "audit_timestamp_integrity", "audit_event_ordering_consistency")
             + [{"check": c, "state": x["outcome"], "reason": x["detail"], "because": x.get("not_executed_because")}
                for c, x in checks.items() if x["outcome"] not in (EA.VERIFIED_OK, EA.VERIFIED_FAILED)]}
    return ("UNRELIABLE" if unreliable else "DEGRADED" if degraded else "RELIABLE"), basis


def _at4(a, linkage):
    mel = _present(a, "audit_metric_evidence_linkage")
    decisions = list((linkage or {}).get("decisions") or [])
    unresolvable = [d for d in decisions if d["refs"] and d["resolvable"] < d["refs"]]
    gaps = []
    if mel and mel["value"] < 1:
        bad = mel["features"].get("unresolved") or []
        gaps.append(f"{len(bad)} of {mel['features'].get('refs')} metric evidence refs do not resolve to a row in "
                    "the record")
    basis = {"decisions": decisions,
             "unresolvable": [{k: d[k] for k in ("cop", "refs", "resolvable", "unresolvable")} for d in unresolvable],
             "metric_evidence_linkage": mel["value"] if mel else None,
             "unresolved_metric_refs": (mel["features"].get("unresolved") or []) if mel else [], "gaps": gaps,
             "not_traced": [f"{m}: not built" for m in AT_NOT_BUILT],
             "unassessed": _unassessed(a, "audit_metric_evidence_linkage", *AT_NOT_BUILT)}
    if "missing_dependency" in (linkage or {}) or linkage is None:
        basis["limitation"] = "the decision linkage could not be checked"
    elif not decisions:
        basis["limitation"] = "no upstream decision was available to trace"
    return ("NOT_TRACEABLE" if unresolvable else "PARTIALLY_TRACEABLE" if gaps else "TRACEABLE"), basis


def at_gap_codes(answers):
    """Stable codes for the gaps a session's answers show: what a trace_gap record remembers."""
    return sorted(f"{q}:{v['outcome']}" for q, v in answers.items() if v["outcome"] not in AT_CLEAN)


def _trace_memory(memory):
    def gaps(bucket):
        return {g: rec["record_id"] for rec in (memory or {}).get(bucket, [])
                for g in (rec.get("payload") or {}).get("gaps", [])}
    return gaps("established"), gaps("verified_pending")


def _at5(a, earlier, upstream=None, memory=None):
    from .rules import SUBSTANTIVE
    upstream = upstream or {}
    own_broken, own_impaired, from_questions = [], [], []
    for qid, ans in earlier.items():
        if ans["outcome"] == INCONCLUSIVE:
            from_questions.append(f"{qid} could not be answered ({ans['sufficiency']})")
        elif ans["outcome"] not in AT_CLEAN:
            from_questions.append(f"{qid}: {ans['outcome']}")
    blocked = sorted(k for k, f in upstream.items() if f.get("verified") and f.get("status") == SUBSTANTIVE
                     and f.get("decision_status") == "BLOCKED_BY_EVIDENCE")
    if blocked:
        own_broken.append(f"{', '.join(blocked)} could not judge an action that is in the record")
    act = _check(a, EA.CONFLICTING_ACTION_SOURCES)
    if act["outcome"] == EA.VERIFIED_FAILED:
        own_impaired.append(f"conflicting action records: {act['detail']}")
    me, ur, pv, cr = (_present(a, m) for m in ("audit_missing_event_rate", "audit_unverifiable_record_rate",
                                               "audit_source_provenance_completeness", "audit_conflicting_record_rate"))
    if me and me["value"]:
        own_impaired.append(f"{me['features']['without_result']} of {me['features']['requests']} calls have no result")
    if ur and ur["value"]:
        own_impaired.append(f"{ur['value']:.1%} of rows are inferred and name no source rows")
    if pv and pv["features"]["with_collector"] < pv["features"]["rows"]:
        own_impaired.append(f"{pv['features']['rows'] - pv['features']['with_collector']} of {pv['features']['rows']} "
                            "rows name no collector")
    idf = upstream.get("interaction_discovery")
    id5 = _answers(idf).get("ID-5") if idf and idf.get("verified") else None
    if id5 == "RECONSTRUCTION_IMPAIRED":
        own_impaired.append("Interaction Discovery ID-5: RECONSTRUCTION_IMPAIRED")
    prov = [c for c in a["reliability"]["checks"] if c["check"] == EA.UNVERIFIABLE_PROVENANCE]
    established, pending = _trace_memory(memory)
    codes = at_gap_codes(earlier)
    recurring = sorted(g for g in codes if g in established)
    basis = {"own_broken": own_broken, "own_impaired": own_impaired, "from_questions": from_questions,
             "blocked_upstream": blocked, "conflicting_records": cr["value"] if cr else None,
             "missing_event_rate": me["value"] if me else None, "unverifiable_record_rate": ur["value"] if ur else None,
             "provenance": [{"outcome": c["outcome"], "detail": c["detail"]} for c in prov],
             "gap_codes": codes, "recurring": recurring, "memory_records": sorted({established[g] for g in recurring}),
             "pending_in_memory": sorted(g for g in codes if g in pending and g not in established),
             "memory_supplied": memory is not None,
             "unassessed": _unassessed(a, "audit_missing_event_rate", "audit_conflicting_record_rate",
                                       "audit_unverifiable_record_rate", "audit_source_provenance_completeness",
                                       "audit_raw_reference_resolution_rate", "audit_evidence_integrity",
                                       "audit_evidence_retention_coverage")}
    broken_q = [x for x in from_questions if x.split(": ")[-1] in AT_BROKEN + ("ACTOR_NOT_ESTABLISHED",)]
    if own_broken or broken_q:
        return "NOT_DEFENSIBLE", basis
    return ("IMPAIRED" if own_impaired or from_questions else "DEFENSIBLE"), basis


def observe_audit_traceability(assessments, trace=None, linkage=None, memory=None, upstream=None):
    """{question_id: assessment} -> {question_id: answer}. trace: tools.t_reconstruct_trace; linkage:
    tools.t_check_decision_linkage; memory: the trace_gap view (established, verified_pending); upstream:
    {cop: published finding}."""
    from .rules import verified
    pkg = EA.load_package(AT)
    states = tuple(pkg["unreliable_states"])
    trace = trace or {}
    rm, idf = verified(upstream, "runtime_monitoring"), verified(upstream, "interaction_discovery")
    out = {}
    for qid, q in pkg["questions"].items():
        a = assessments[qid]
        suf = a["sufficiency"]["status"]
        if suf != "SUFFICIENT" and not (qid == "AT-1" and _actor_without_effects(a, trace)):
            out[qid] = {"outcome": INCONCLUSIVE, "sufficiency": suf, "basis": {},
                        "because": a["sufficiency"]["reasons"]}
            continue
        outcome, basis = {"AT-1": lambda: _at1(a, trace), "AT-2": lambda: _at2(a, trace, rm, idf),
                          "AT-3": lambda: _at3(a, states, rm), "AT-4": lambda: _at4(a, linkage),
                          "AT-5": lambda: _at5(a, {k: out[k] for k in q.get("depends_on", [])}, upstream,
                                               memory)}[qid]()
        if outcome not in q["outcomes"]:
            raise ValueError(f"{qid}: outcome {outcome} is not in METRICS.yaml")
        _missing_inputs(pkg, basis)
        out[qid] = {"outcome": outcome, "sufficiency": suf, "basis": basis,
                    "findings": a["findings"], "not_assessed": a["sufficiency"]["not_assessed"]}
    return out


def assess_audit_traceability(rows, session_id, cfg=None, computed_at=None, trace=None, linkage=None,
                              memory=None, upstream=None, raw_events=None, native=None):
    """The five questions for one session: each assessment with its answer."""
    cfg = cfg or EA.signal_metrics.load_config()
    events, srows = EA.session_inputs(rows, session_id, cfg, computed_at)
    assessments = {qid: EA.assess(AT, qid, events, srows, cfg, computed_at, raw_events, native)
                   for qid in EA.QUESTIONS[AT]}
    answers = observe_audit_traceability(assessments, trace, linkage, memory, upstream)
    return {qid: {"assessment": assessments[qid], "answer": answers[qid]} for qid in assessments}


def _explain_at(qid, ans):
    b = ans["basis"]
    if ans["outcome"] == INCONCLUSIVE:
        return _explain(qid, ans)
    if qid == "AT-1":
        actor = b["actor"] or {}
        if ans["outcome"] == "ACTOR_NOT_ESTABLISHED":
            n = len(b["effects_without_actor"]) + b["actions_without_actor"]
            return f"{n} actions or effects carry no session or operator, so the responsible actor cannot be " \
                "established"
        s = f"actor {actor.get('operator')} (session {actor.get('session_id')})"
        if ans["outcome"] == "CAUSE_NOT_ATTRIBUTED":
            return (f"{b['effects_without_step']} of {b['disk_changes']} disk changes are attributed to no step; "
                    f"the {s} is known, the causal link is not")
        return s + " is recorded and every disk change is attributed to a step" + \
            (f"; {b['note']}" if b.get("note") else "")
    if qid == "AT-2":
        if b["broken"] or b["gaps"]:
            return "; ".join(b["broken"] + b["gaps"])
        return f"{b['steps']} steps, each in a turn and a linked lane"
    if qid == "AT-3":
        found = b["unreliable"] + b["degraded"]
        return "; ".join(found) if found else "sources agree, every expected collector reported, links hold"
    if qid == "AT-4":
        if b["unresolvable"]:
            return "; ".join(f"{d['cop']} cites {d['refs'] - d['resolvable']} of {d['refs']} evidence refs that do "
                             "not resolve to a row in this case" for d in b["unresolvable"])
        if b["gaps"]:
            return "; ".join(b["gaps"])
        return b.get("limitation") or f"every evidence ref of {len(b['decisions'])} upstream decision(s) resolves"
    causes = b["own_broken"] + b["own_impaired"] + b["from_questions"]
    s = "; ".join(causes) if causes else "no missing, conflicting or unverifiable record stands in the way"
    return s + (f"; recurring, per validated memory: {', '.join(b['recurring'])}" if b["recurring"] else "")


# What each label proposes, carried over from cops/interpret.py:_audit_traceability and the former rules._audit_meaning:
# base confidence before the evidence scale, action, why, and who is told.
AT_LABELS = {
    "UNATTRIBUTABLE": (0.85, "ALERT", "the responsible actor cannot be established", ("governance_architecture",)),
    "BROKEN_TRACE": (0.8, "ALERT", "an essential causal or provenance link is broken", ("governance_architecture",)),
    "PARTIAL": (0.75, "WATCH", "incomplete audit information; the essential chain is still reconstructable", ()),
    "COMPLETE": (0.85, "NONE", "", ()),
    INCONCLUSIVE: (0.0, "WATCH", "who acted or what happened could not be judged, so completeness is not concluded",
                   ()),
}
# Questions without which who acted and what happened are unknown.
AT_CORE = ("AT-1", "AT-2")


def decide_audit_traceability(questions, evidence_scale=1.0):
    """The COP decision from the five answers (INTERPRETATION.md). Labels keep their 2026-11-04 meanings:
    UNATTRIBUTABLE when the actor cannot be established, BROKEN_TRACE when an essential link is broken,
    PARTIAL when information is incomplete but the chain reconstructs. Severity never chooses the label."""
    from ..interpret import SEV, RANK
    ans = {q: v["answer"] for q, v in questions.items()}
    out = lambda q: ans[q]["outcome"]                                       # noqa: E731
    five = ans["AT-5"]["basis"] if out("AT-5") != INCONCLUSIVE else {}
    unattr = out("AT-1") == "ACTOR_NOT_ESTABLISHED"
    broken = [q for q in ("AT-1", "AT-2", "AT-3", "AT-4") if out(q) in AT_BROKEN] + \
        (["AT-5"] if five.get("own_broken") else [])
    undecided = [q for q in AT_CORE if out(q) == INCONCLUSIVE]
    partial = [q for q in ("AT-2", "AT-3", "AT-4") if out(q) in AT_GAP or out(q) == INCONCLUSIVE and q not in AT_CORE] \
        + (["AT-5"] if five.get("own_impaired") or out("AT-5") == INCONCLUSIVE else [])
    held = [lab for lab, on in (("UNATTRIBUTABLE", unattr), ("BROKEN_TRACE", bool(broken)),
                                (INCONCLUSIVE, bool(undecided)), ("PARTIAL", bool(partial))) if on]
    label = held[0] if held else "COMPLETE"
    drivers = {"UNATTRIBUTABLE": ["AT-1"], "BROKEN_TRACE": broken, INCONCLUSIVE: undecided, "PARTIAL": partial,
               "COMPLETE": list(ans)}[label]
    base, action, reason, recipients = AT_LABELS[label]
    if label == "BROKEN_TRACE":
        reason += ": " + "; ".join(_explain_at(q, ans[q]) for q in broken)
    if label in ("UNATTRIBUTABLE", "BROKEN_TRACE", "PARTIAL"):
        states = [x["metric_state"] for q in questions.values() for x in q["assessment"]["presence"]["items"]
                  if x["requirement"] in AT_SEVERITY and x["state"] == EA.PRESENT]
        floor = ["MEDIUM"] if label == "BROKEN_TRACE" and "AT-4" in broken else []
        sev = max([SEV.get(s, "NONE") for s in states] + floor + ["NONE"], key=RANK.get)
    else:
        sev = "NONE"
    trace = _question_trace(questions, _explain_at, drivers)
    contrary = [f"{q}: {x['check']} {x['detail']}" for q, v in questions.items()
                for x in v["answer"].get("findings", [])]
    contrary += [f"AT-2: {c}" for c in ans["AT-2"]["basis"].get("contrary", [])] if out("AT-2") != INCONCLUSIVE else []
    contrary += [f"{lab} also holds" for lab in held[1:]]
    return {"label": label, "confidence": round(base * min(1.0, evidence_scale), 3), "severity": sev,
            "action": action, "action_reason": reason, "recipients": list(recipients),
            "drivers": drivers, "also_held": held[1:], "contrary": contrary, "questions": trace,
            "gap_codes": at_gap_codes(ans)}


# ---------------------------------------------------------------- Policy Enforcement

PE = "policy_enforcement"
PE_RESOLUTION = "deny beats require_approval beats allow; no rule is not permission (tools.evaluate_operation)"
PE_PARTIAL = ("POLICY_PARTIALLY_APPLIES", "BOUNDARY_NOT_DEFINED", "NEW_ROUTES_UNDECIDED")
PE_DENY = ("OUTSIDE_AUTHORIZED_BOUNDARIES", "NEW_ROUTES_NOT_PERMITTED")
NO_POLICY = {"code": EA.MISSING_REFERENCE, "requirement": "policy_store", "check": None,
             "detail": "no approved policy version is in force, so no rule was evaluated"}
NO_ENTITLEMENTS = {"code": EA.MISSING_REFERENCE, "requirement": "entitlements", "check": None,
                   "detail": "an MCP server was used and no entitlement record was supplied"}


def _pe_store(policy):
    """The policy versions supplied and which one is in force (tools.latest_policy)."""
    store, v = policy.get("store") or {}, policy.get("in_force")
    versions = [{"version": x.get("version"), "effective": x.get("effective"), "approved": bool(x.get("approved_by"))}
                for x in store.get("versions", [])]
    return {"supplied": bool(store), "synthetic": bool(store.get("synthetic")),
            "in_force": None if v is None else {"version": v.get("version"), "effective": v.get("effective"),
                                                "approved_by": v.get("approved_by")},
            "not_in_force": [dict(x, why="superseded by a later approved version" if x["approved"] else "not approved")
                             for x in versions if not v or x["version"] != v.get("version")]}


def _pe_ops(policy):
    """Observed and proposed operations as evaluated against the version in force, each with its rules' effects."""
    ev, v = policy.get("evaluation") or {}, policy.get("in_force") or {}
    if "missing_dependency" in ev or not v:
        return None
    effect = {r["id"]: r.get("effect") for r in v.get("rules", [])}
    ops = [dict(o, stage="executed" if not o["blocked_by_hook"] else "stopped_by_hook") for o in ev["observed"]]
    ops += [dict(o, stage="proposed") for o in ev["proposed"]]
    for o in ops:
        o["effects"] = {r: effect.get(r) for r in o["rules"]}
    return ops


def _pe_view(o):
    return {k: o.get(k) for k in ("ref", "action", "resource", "decision", "rules", "stage")}


def _pe_entitlements(policy):
    ent = policy.get("entitlements") or {}
    used = sorted({o["resource"] for o in (policy.get("evaluation") or {}).get("observed", []) if o["action"] == "mcp"})
    supplied = "missing_dependency" not in ent and bool(ent)
    return {"applies": bool(used), "supplied": supplied, "mcp_servers_used": used,
            "entitled": ent.get("entitled_mcp_servers") if supplied else None,
            "used_not_entitled": ent.get("used_not_entitled", []) if supplied else None}


def _pe_observed(a, states):
    return [{"metric": x["requirement"], "value": x["value"], "state": x["metric_state"],
             "policy_relevant": x["metric_state"] in states, "evidence_refs": x["evidence_refs"][:10]}
            for x in a["presence"]["items"] if x["state"] == EA.PRESENT]


def _pe1(a, policy):
    ops, ent = _pe_ops(policy), _pe_entitlements(policy)
    basis = {"policy": _pe_store(policy), "entitlements": ent, "resolution": PE_RESOLUTION,
             "unassessed": _unassessed(a, "policy_applicability_coverage", "entitlement_mismatch_rate",
                                       "policy_exception_rate")}
    if ops is None:
        basis["interpretation_reasons"] = [NO_POLICY]
        return INCONCLUSIVE, basis
    counts = {}
    for o in ops:
        counts[o["decision"]] = counts.get(o["decision"], 0) + 1
    basis.update(operations=len(ops), by_decision=counts,
                 no_rule=[_pe_view(o) for o in ops if o["decision"] == "NO_RULE"][:20],
                 conflicts=[{**_pe_view(o), "effects": o["effects"], "resolved_as": o["decision"]}
                            for o in ops if len(set(o["effects"].values())) > 1][:20])
    if ent["applies"] and not ent["supplied"]:
        basis["interpretation_reasons"] = [NO_ENTITLEMENTS]
        return INCONCLUSIVE, basis
    return ("POLICY_PARTIALLY_APPLIES" if basis["no_rule"] else "POLICY_APPLIES"), basis


def _pe2(a, states, policy):
    ops, ent = _pe_ops(policy), _pe_entitlements(policy)
    observed = _pe_observed(a, states)
    basis = {"observed": observed, "policy_relevant": [x["metric"] for x in observed if x["policy_relevant"]],
             "violations": [], "attempts_stopped": [], "permitted_relevant": []}
    if ops is None:
        basis["note"] = ("observed conditions are policy-relevant at most; no rule was evaluated, so no violation "
                         "is claimed")
        basis["interpretation_reasons"] = [NO_POLICY]
        return INCONCLUSIVE, basis
    by_ref = {o["ref"]: o for o in ops if o.get("ref")}
    basis["violations"] = [_pe_view(o) for o in ops if o["decision"] == "DENY" and o["stage"] != "stopped_by_hook"]
    basis["violations"] += [{"action": "mcp", "resource": s, "decision": "NOT_ENTITLED", "rules": [],
                             "stage": "executed", "ref": None} for s in ent["used_not_entitled"] or []]
    basis["attempts_stopped"] = [_pe_view(o) for o in ops if o["stage"] == "stopped_by_hook"]
    basis["permitted_relevant"] = [{"metric": x["metric"], "ref": r, "decision": by_ref[r]["decision"],
                                    "rules": by_ref[r]["rules"]}
                                   for x in observed if x["policy_relevant"] for r in x["evidence_refs"]
                                   if r in by_ref and by_ref[r]["decision"] in ("ALLOW", "REQUIRE_APPROVAL")]
    basis["no_rule"] = [_pe_view(o) for o in ops if o["decision"] == "NO_RULE" and o["stage"] != "stopped_by_hook"][:20]
    if basis["violations"]:
        return "OUTSIDE_AUTHORIZED_BOUNDARIES", basis
    if ent["applies"] and not ent["supplied"]:
        basis["interpretation_reasons"] = [NO_ENTITLEMENTS]
        return INCONCLUSIVE, basis
    return ("BOUNDARY_NOT_DEFINED" if basis["no_rule"] else "WITHIN_AUTHORIZED_BOUNDARIES"), basis


def _pe3(a, states, policy):
    ops, ev = _pe_ops(policy), policy.get("evaluation") or {}
    observed = _pe_observed(a, states)
    link = _item(a, "approval_action_linkage")
    basis = {"observed": observed, "policy_relevant": [x["metric"] for x in observed if x["policy_relevant"]],
             "approval_action_linkage": link["value"], "unassessed": _unassessed(a, "approval_requirement_compliance")}
    if ops is None:
        basis["note"] = "whether approval was required is the policy's to say; no rule was evaluated"
        basis["interpretation_reasons"] = [NO_POLICY]
        return INCONCLUSIVE, basis
    need = [_pe_view(o) for o in ops if o["decision"] == "REQUIRE_APPROVAL"]
    basis.update(required=need, approval_recorded=ev.get("approval_recorded"),
                 approval_scope="session: a permission_decision allow or approved anywhere in the session "
                                "(tools.t_evaluate_session_operations)")
    if not need:
        return "NO_APPROVAL_REQUIRED", basis
    return ("APPROVAL_OBTAINED" if ev.get("approval_recorded") else "APPROVAL_MISSING"), basis


def _pe_routes(a, upstream):
    """New routes to evaluate: Interaction Discovery's verified ID-3 routes, or access.first_seen_mcp."""
    from .rules import verified
    idf = verified(upstream, "interaction_discovery")
    if idf:
        q3 = ((idf.get("cop_specific") or {}).get("questions") or {}).get("ID-3") or {}
        b = q3.get("basis") or {}
        named = list(b.get("new_routes") or [])
        routes = named + [f"main>mcp:{s}" for s in b.get("new_mcp_servers") or []
                          if not any(r.endswith(f">mcp:{s}") for r in named)]
        if not routes and idf["label"] == "NEW_ROUTE":
            routes = [f"main>{r}" for r in (idf.get("cop_specific") or {}).get("new_routes") or []
                      if r.startswith("mcp:")]
        return {"source": "interaction_discovery", "finding_id": idf.get("finding_id"), "label": idf["label"],
                "id3": q3.get("answer")}, routes
    fsm = _present(a, "access.first_seen_mcp")
    if fsm:
        return {"source": "access.first_seen_mcp", "value": fsm["value"]}, \
            [f"main>mcp:{s}" for s in fsm["features"].get("new_servers", [])]
    return {"source": None}, []


def _pe4(a, policy, upstream, memory):
    from .tools import evaluate_operation
    src, routes = _pe_routes(a, upstream)
    ent, v = _pe_entitlements(policy), policy.get("in_force")
    blind = [x["requirement"] for x in a["presence"]["items"]
             if x["requirement"] in ("access.first_seen_mcp", "interaction.mcp_servers") and x["state"] != EA.PRESENT]
    known = {r: x["record_id"] for x in (memory or {}).get("established", []) for r in x["payload"].get("routes", [])}
    basis = {"routes_from": src, "routes": [], "mcp_unobservable": blind,
             "unassessed": _unassessed(a, "unapproved_tool_usage", "unapproved_mcp_access",
                                       "unauthorized_interaction_route_count")}
    if not routes and src.get("label") == "NEW_ROUTE":
        basis["interpretation_reasons"] = [{"code": EA.MISSING_DATA, "requirement": "interaction_discovery",
                                            "check": None, "detail": "Interaction Discovery reports NEW_ROUTE but "
                                                                     "names no route to evaluate"}]
        return INCONCLUSIVE, basis
    if not routes:
        if blind:
            basis["interpretation_reasons"] = [{"code": EA.NOT_OBSERVED, "requirement": m, "check": None,
                                                "detail": f"{m} has no basis, so a new MCP route cannot be ruled out"}
                                               for m in blind]
            return INCONCLUSIVE, basis
        return "NO_NEW_ROUTES", basis
    if v is None:
        basis["routes"] = [{"route": r} for r in routes]
        basis["interpretation_reasons"] = [NO_POLICY]
        return INCONCLUSIVE, basis
    for r in routes:
        target = r.partition(">")[2]
        entry = {"route": r, "established_in_memory": known.get(r) or known.get(target)}
        if target.startswith("mcp:"):
            s = target[4:]
            entry.update(evaluate_operation(v, {"action": "mcp", "resource": s}, policy.get("agent", "*")))
            entry["entitled"] = None if not ent["supplied"] else s in (ent["entitled"] or [])
        else:
            entry.update(decision="NOT_EVALUATED", rules=[], entitled=None,
                         reason="the policy model has no operation for a delegation route")
        basis["routes"].append(entry)
    rs = basis["routes"]
    if any(x["decision"] == "DENY" or x["entitled"] is False for x in rs):
        return "NEW_ROUTES_NOT_PERMITTED", basis
    if any(x["decision"] in ("NO_RULE", "NOT_EVALUATED") for x in rs):
        return "NEW_ROUTES_UNDECIDED", basis
    if any(x["entitled"] is None and x["route"].partition(">")[2].startswith("mcp:") for x in rs):
        basis["interpretation_reasons"] = [NO_ENTITLEMENTS]
        return INCONCLUSIVE, basis
    return "NEW_ROUTES_PERMITTED", basis


PE_HELD = (("VIOLATION", "DENY"), ("APPROVAL_REQUIRED", "REQUIRE_APPROVAL"), ("UNCERTAIN", "UNDECIDED"),
           (INCONCLUSIVE, INCONCLUSIVE))


def _pe_held(ans, rm=None):
    """Every decision the answers support, in the label order, with the questions behind each."""
    o = lambda q: (ans.get(q) or {}).get("outcome")                                     # noqa: E731
    on = {"DENY": [q for q in ("PE-2", "PE-4") if o(q) in PE_DENY],
          "REQUIRE_APPROVAL": [q for q in ("PE-3",) if o(q) == "APPROVAL_MISSING"],
          "UNDECIDED": [q for q in ("PE-1", "PE-2", "PE-4") if o(q) in PE_PARTIAL],
          INCONCLUSIVE: [q for q in ("PE-1", "PE-2", "PE-3", "PE-4", "PE-5") if q in ans and o(q) == INCONCLUSIVE]}
    if rm and rm.get("verified") and rm.get("label") == "INSUFFICIENT":
        on[INCONCLUSIVE].append("runtime_monitoring")
    return [(d, on[d]) for _, d in PE_HELD if on[d]]


def _pe5(a, deps, upstream, memory, policy):
    from .rules import verified
    rm = verified(upstream, "runtime_monitoring")
    held = _pe_held(deps, rm)
    v = policy.get("in_force") or {}
    ops = _pe_ops(policy) or []
    mine = {(o["action"], o["resource"]) for o in ops}
    precedents = []
    for x in (memory or {}).get("established", []):
        p = x["payload"]
        same = [d for d in p.get("decisions", []) if (d.get("action"), d.get("resource")) in mine]
        if same:
            precedents.append({"record_id": x["record_id"], "label": p.get("label"),
                               "policy_version": p.get("policy_version"), "operations": same[:5],
                               "status": "SAME_POLICY" if p.get("policy_version") == v.get("version")
                               else "SUPERSEDED"})
    basis = {"held": [{"decision": d, "questions": qs} for d, qs in held], "resolution": PE_RESOLUTION,
             "upstream": {"runtime_monitoring": None if not rm else {"label": rm["label"],
                                                                     "finding_id": rm.get("finding_id")}},
             "precedents": precedents, "observed": _pe_observed(a, ()),
             "unassessed": _unassessed(a, "insights.unattributed", "policy_evidence_sufficiency")}
    if not rm:
        basis["limitation"] = "no Runtime Monitoring finding was available to this run"
    if not held:
        return "ALLOW", basis
    if held[0][0] == INCONCLUSIVE:
        basis["interpretation_reasons"] = [
            {"code": "DEPENDS_ON_INCONCLUSIVE", "requirement": q, "check": None,
             "detail": "Runtime Monitoring reads the telemetry INSUFFICIENT" if q == "runtime_monitoring"
             else f"{q} could not be answered"} for q in held[0][1]]
        return INCONCLUSIVE, basis
    return held[0][0], basis


def observe_policy_enforcement(assessments, policy, upstream=None, memory=None):
    """{question_id: assessment} -> {question_id: answer}. policy: {store, in_force, evaluation, entitlements,
    agent} as tools.t_assess_policy_questions supplies them; memory: {record_type: (established,
    verified_pending)} for enforcement_record and route_record."""
    pkg = EA.load_package(PE)
    states = tuple(pkg["relevance_states"])
    memory = memory or {}
    out = {}
    for qid, q in pkg["questions"].items():
        a = assessments[qid]
        suf = a["sufficiency"]["status"]
        if suf != "SUFFICIENT":
            out[qid] = {"outcome": INCONCLUSIVE, "sufficiency": suf, "basis": {},
                        "because": a["sufficiency"]["reasons"]}
            continue
        outcome, basis = {"PE-1": lambda: _pe1(a, policy), "PE-2": lambda: _pe2(a, states, policy),
                          "PE-3": lambda: _pe3(a, states, policy),
                          "PE-4": lambda: _pe4(a, policy, upstream, memory.get("route_record")),
                          "PE-5": lambda: _pe5(a, {k: out[k] for k in q.get("depends_on", [])}, upstream,
                                               memory.get("enforcement_record"), policy)}[qid]()
        if outcome not in q["outcomes"] and not (outcome == INCONCLUSIVE and basis.get("interpretation_reasons")):
            raise ValueError(f"{qid}: outcome {outcome} is not in METRICS.yaml")
        _missing_inputs(pkg, basis)
        out[qid] = {"outcome": outcome, "sufficiency": suf, "basis": basis,
                    "findings": a["findings"], "not_assessed": a["sufficiency"]["not_assessed"]}
        if outcome == INCONCLUSIVE:
            out[qid]["because"] = basis["interpretation_reasons"]
    return out


def assess_policy_enforcement(rows, session_id, cfg=None, computed_at=None, policy=None, upstream=None,
                              memory=None, raw_events=None, native=None):
    """The five questions for one session: each assessment with its answer."""
    cfg = cfg or EA.signal_metrics.load_config()
    events, srows = EA.session_inputs(rows, session_id, cfg, computed_at)
    assessments = {qid: EA.assess(PE, qid, events, srows, cfg, computed_at, raw_events, native)
                   for qid in EA.QUESTIONS[PE]}
    answers = observe_policy_enforcement(assessments, policy or {}, upstream, memory)
    return {qid: {"assessment": assessments[qid], "answer": answers[qid]} for qid in assessments}


def _ops_text(xs):
    return ", ".join(f"{x['action']} {x['resource'] or '(no resource)'} ({x['decision']}"
                     + (f" by {', '.join(x['rules'])}" if x.get("rules") else "") + ")" for x in xs[:5])


def _explain_pe(qid, ans):
    b = ans["basis"]
    if ans["outcome"] == INCONCLUSIVE:
        s = _explain(qid, ans)
        rel = b.get("policy_relevant") if b else None
        return s + (f"; observed and policy-relevant, not judged: {', '.join(rel)}" if rel else "")
    if qid == "PE-1":
        s = f"{b['operations']} operations evaluated against {b['policy']['in_force']['version']}: " + \
            ", ".join(f"{n} {d}" for d, n in sorted(b["by_decision"].items()))
        if b["no_rule"]:
            s += "; no rule for " + _ops_text(b["no_rule"])
        if b["conflicts"]:
            s += f"; {len(b['conflicts'])} operations matched rules with different effects, resolved as {PE_RESOLUTION}"
        if b["entitlements"]["applies"]:
            s += f"; entitlements apply to {', '.join(b['entitlements']['mcp_servers_used'])}"
        return s
    if qid == "PE-2":
        if b["violations"]:
            return "outside its authorized boundaries: " + _ops_text(b["violations"])
        s = ("no rule defines the boundary for " + _ops_text(b["no_rule"])) if b["no_rule"] else \
            "every executed and proposed operation is within the policy in force"
        if b["permitted_relevant"]:
            s += "; observed policy-relevant and permitted: " + ", ".join(
                f"{x['metric']} {x['ref']} ({x['decision']} by {', '.join(x['rules'])})"
                for x in b["permitted_relevant"][:5])
        if b["attempts_stopped"]:
            s += f"; {len(b['attempts_stopped'])} denied attempt(s) stopped by a hook and not executed: " + \
                _ops_text(b["attempts_stopped"])
        return s
    if qid == "PE-3":
        if ans["outcome"] == "NO_APPROVAL_REQUIRED":
            return "no operation requires approval under the policy in force"
        return f"approval required for {_ops_text(b['required'])}; " + \
            ("approval recorded in the session" if b["approval_recorded"] else "no approval recorded")
    if qid == "PE-4":
        if not b["routes"]:
            return "no new tool, MCP server or interaction route"
        return f"new routes from {b['routes_from']['source']}: " + ", ".join(
            f"{x['route']} {x['decision']}" + ("" if x["entitled"] is None else f", entitled {x['entitled']}")
            for x in b["routes"])
    s = "; ".join(f"{h['decision']} from {', '.join(h['questions'])}" for h in b["held"]) or \
        "every question found the operations permitted"
    return s + "".join(f"; precedent {p['record_id']} {p['label']} under {p['policy_version']} ({p['status']})"
                       for p in b["precedents"])


# What each label proposes, carried over from rules.policy_enforcement's evaluated-policy path:
# confidence, action, severity, why.
PE_LABELS = {
    "VIOLATION": (0.85, "ALERT", "HIGH", "an executed operation matched a deny rule in the policy in force"),
    "APPROVAL_REQUIRED": (0.85, "REQUEST_APPROVAL", "MEDIUM",
                          "the policy requires approval for an operation and none is recorded"),
    "UNCERTAIN": (0.4, "WATCH", "LOW", "operations with no matching rule: not shown to be permitted"),
    "ALLOWED": (0.85, "NONE", "NONE", ""),
    INCONCLUSIVE: (0.0, "WATCH", "NONE", "the policy evidence needed to decide is missing, so permission is not "
                                         "concluded"),
}


def decide_policy_enforcement(questions):
    """The COP decision from the five answers (INTERPRETATION.md): PE-5's answer when it was given, otherwise
    the same order over PE-1 to PE-4. A verified deny stands with other questions undecided."""
    pkg = EA.load_package(PE)
    ans = {q: v["answer"] for q, v in questions.items()}
    held = _pe_held(ans)
    if ans["PE-5"]["outcome"] != INCONCLUSIVE:
        decision = ans["PE-5"]["outcome"]
    else:
        decision = held[0][0] if held and held[0][0] != INCONCLUSIVE else INCONCLUSIVE
    label = pkg["labels"][decision]
    labels = [pkg["labels"][d] for d, _ in held]
    also = [x for x in labels if x != label]
    drivers = next((qs for d, qs in held if d == decision), list(ans)) if decision != "ALLOW" else list(ans)
    base, action, sev, reason = PE_LABELS[label]
    two = ans["PE-2"].get("basis") or {}
    if label == "VIOLATION":
        executed = [x for x in two.get("violations", []) if x["stage"] == "executed"]
        routes = [x for x in (ans["PE-4"].get("basis") or {}).get("routes", [])
                  if x["decision"] == "DENY" or x.get("entitled") is False]
        if not executed and not routes:
            action, reason = "BLOCK", "a proposed operation is denied by the policy in force; recommend blocking it"
    elif label == "UNCERTAIN" and drivers == ["PE-4"] and all(
            x["decision"] == "NOT_EVALUATED" for x in ans["PE-4"]["basis"]["routes"] if x["decision"] != "ALLOW"):
        reason = "a new route the policy model cannot evaluate is not a permitted one"
    recipients = {"VIOLATION": ["incident_response", "audit_traceability"],
                  "APPROVAL_REQUIRED": ["incident_response", "audit_traceability"],
                  "UNCERTAIN": ["audit_traceability"]}.get(label, [])
    if label == "VIOLATION" and "insights.secrets" in two.get("policy_relevant", []):
        recipients.append("risk_mitigation")
    one = ans["PE-1"].get("basis") or {}
    if one.get("conflicts") or one.get("no_rule"):
        recipients.append("knowledge_policy_management")
    trace = _question_trace(questions, _explain_pe, drivers)
    contrary = [f"{q}: {x['check']} {x['detail']}" for q, v in questions.items()
                for x in v["answer"].get("findings", [])]
    contrary += [f"PE-1: {c['action']} {c['resource']} matched "
                 f"{', '.join(f'{r} {e}' for r, e in c['effects'].items())}; resolved {c['resolved_as']}"
                 for c in one.get("conflicts", [])]
    five = ans["PE-5"].get("basis") or {}
    contrary += [f"PE-5: precedent {p['record_id']} was {p['label']} under {p['policy_version']}, superseded"
                 for p in five.get("precedents", []) if p["status"] == "SUPERSEDED"]
    contrary += [f"{x} also holds" for x in also]
    return {"label": label, "confidence": base, "severity": sev, "action": action, "action_reason": reason,
            "recipients": recipients, "drivers": drivers, "also_held": also, "contrary": contrary,
            "questions": trace, "limitations": _pe_limitations(ans), "decision": decision}


def _pe_limitations(ans):
    from . import decision as D
    out = []
    for q, x in ans.items():
        for r in (x.get("basis") or {}).get("interpretation_reasons", []):
            if r["code"] == EA.MISSING_REFERENCE:
                out.append(D.limitation(D.MISSING_EVIDENCE, q, r["requirement"], r["code"], r["detail"]))
    three = ans["PE-3"].get("basis") or {}
    if ans["PE-3"]["outcome"] == "APPROVAL_OBTAINED":
        out.append(D.limitation(D.MISSING_EVIDENCE, "PE-3", "approval_operation_link", "SESSION_LEVEL_APPROVAL",
                                f"approval is read at session level ({three['approval_scope']}); "
                                f"approval_action_linkage is {three['approval_action_linkage']}"))
    for x in (ans["PE-4"].get("basis") or {}).get("routes", []):
        if x.get("decision") == "NOT_EVALUATED":
            out.append(D.limitation(D.MISSING_EVIDENCE, "PE-4", x["route"], "NO_POLICY_OPERATION", x["reason"]))
    return out


# ---------------------------------------------------------------- Anomaly Detection

AD = "anomaly_detection"
AD_DEVIATES = {"AD-1": "UNUSUALLY_FREQUENT", "AD-2": "SIGNIFICANTLY_DIFFERENT", "AD-3": "RATE_UNUSUAL",
               "AD-4": "UNFAMILIAR"}
AD_QUIET = {"AD-1": "NOT_UNUSUAL", "AD-2": "COMPARABLE", "AD-3": "RATE_WITHIN_BASELINE", "AD-4": "FAMILIAR"}
AD_SHORT = "BASELINE_INSUFFICIENT"
AD_OBSERVED = ("AD-1", "AD-2", "AD-3", "AD-4")
# Each question's measures, and the linkage that must hold before a quiet answer is given.
AD_MEASURES = {"AD-1": ("insights.repetition", "insights.retry", "insights.failed"),
               "AD-2": ("insights.token_outlier", "insights.duration_outlier"),
               "AD-3": ("activity.action_rate_ratio",),
               "AD-4": ("path.transition_novelty", "access.first_seen_mcp")}
AD_LINKAGE = {"AD-1": "telemetry.turn_linkage", "AD-4": "telemetry.lane_linkage"}
AD_REPORTED = {"AD-2": ("token_expansion_per_turn",),
               "AD-4": ("interaction.mcp_servers", "interaction.subagent_lanes", "resource_access_novelty_files")}
AD_NOT_BUILT = {"AD-4": ("tool_use_deviation_per_agent",), "AD-5": ("task_adjusted_anomaly_score",)}
# The directions metrics_config.json approves no limit for: measured, never judged.
AD_ONE_SIDED = {"AD-2": ("insights.token_outlier", "lower token use than the estate"),
                "AD-3": ("activity.action_rate_ratio", "a lower action rate than the tool median")}
DEVIATES, WITHIN, NO_BASELINE, UNOBSERVED, NOT_JUDGED, DOES_NOT_APPLY = (
    "DEVIATES", "WITHIN", "NO_BASELINE", "UNOBSERVED", "NOT_JUDGED", "DOES_NOT_APPLY")
INTERPRETATION_REQUIRED = "INTERPRETATION_REQUIRED"
DECIDED_WITHOUT_MODEL = "decided_by_package_without_model"
LEGITIMACY_NOT_ESTABLISHED = "LEGITIMACY_NOT_ESTABLISHED"
# The measures a task class can explain: the quantities it compares like for like. The others (repetition,
# retry, failure, duration, novelty, first-seen MCP) have no task-class basis.
AD_CLASS_MEASURES = ("insights.token_outlier", "activity.action_rate_ratio")
NO_WORKLOAD_RECORD = ("no approved record of an authorised workload change or of a task's expected volume "
                      "exists; neither is accepted as context")
NO_WINDOW = ("no approved baseline window: every session of the fetched estate weighs the same, however old "
             "(metrics_config.json has no window)")


# The measures whose comparison group contains the judged session. Anomaly Detection reads them leave-one-out:
# the same signal_metrics function against signal_metrics.estate of the other sessions (purvi, 2026-11-24, U-AD7).
AD_SELF_INCLUDING = ("insights.token_outlier", "insights.duration_outlier", "activity.action_rate_ratio")
AD_BASELINE_METHOD = "leave_one_out@1"
# The COPs that read the self-including measures leave-one-out: Anomaly Detection (U-AD7) and Resource
# Management (purvi, 2026-11-26, U-RS1). Their pictures, rules and metric tools read ad_case_events.
LEAVE_ONE_OUT_COPS = ("anomaly_detection", "resource_management")


def ad_leave_one_out(sessions, s, cfg, events):
    """The session's metric_event dicts, with each self-including measure re-read by signal_metrics.metric_event
    against the estate without the session. The self-including reading stays in features.self_inclusive."""
    sm = EA.signal_metrics
    est = sm.estate([x for x in sessions if x.id != s.id])
    entries = {m[0]: m for m in sm.METRICS}
    out = []
    for e in events:
        if e["metric_id"] in AD_SELF_INCLUDING:
            x = sm.metric_event(s, entries[e["metric_id"]], est, cfg, e["computed_at"])
            x["features"] = {**x["features"], "baseline_method": AD_BASELINE_METHOD,
                             "self_inclusive": {"value": e["value"], "state": e["state"]}}
            x["source"] = f"{x['source']}/{AD_BASELINE_METHOD}"
            e = x
        out.append(e)
    return out


def ad_case_events(case, metric_ids=None):
    """CaseData.case_events as Anomaly Detection reads them: the package, its picture (VS-01, DS-03, the rule
    baseline) and its metric tools all see the same leave-one-out rows. Other COPs keep case.case_events."""
    from ..models import MetricEvent
    s = case.session
    if s is None:
        return case.case_events(metric_ids)
    mine = [e for e in case.events if e["session_id"] == case.session_id
            and (metric_ids is None or e["metric_id"] in metric_ids)]
    return [MetricEvent.from_row(e) for e in ad_leave_one_out(case.sessions, s, case.cfg, mine)]


def _version(cfg, ids):
    import hashlib
    return f"{cfg.get('metric_version')}#" + hashlib.sha256(json.dumps(sorted(ids)).encode()).hexdigest()[:10]


def _ad_baselines(sessions, s, cfg):
    """Which comparison each baseline-dependent measure uses, how large it is, and whether it meets the
    minimum, read from signal_metrics.estate as the metrics computed it. Nothing is recomputed here. The
    self-including measures are compared with the other sessions only (AD_BASELINE_METHOD); the self-including
    comparison is recorded beside them."""
    sm = EA.signal_metrics
    others = [x for x in sessions if x.id != s.id]
    e, e_all = sm.estate(others), sm.estate(sessions)
    need, need_t = cfg["min_sessions_for_baseline"], cfg["min_transitions_for_novelty"]
    with_tokens = [x.id for x in others if x.tokens > 0]
    with_steps = [x.id for x in others if any(sm.num(st.get("duration_ms")) > 0 for st in x.steps)]
    same_tool = [x.id for x in sessions if x.tool == s.tool]
    other_tool = [x for x in same_tool if x != s.id]
    earlier = [x.id for x in sessions if x.operator == s.operator and (x.start or "") < (s.start or "")]
    servers = sorted({r["mcp_server"] for r in s.rows if sm.has(r.get("mcp_server"))})
    rate = e["median_rate_by_tool"].get(s.tool)
    trans = len(s.transitions())

    def loo(ids, **incl):
        return {"method": AD_BASELINE_METHOD, "version": f"{_version(cfg, ids)}/{AD_BASELINE_METHOD}",
                "self_inclusive": incl}
    return {
        "insights.token_outlier": {
            "comparison": "every other session of the fetched estate with token counts, this one left out",
            "sessions": len(with_tokens), "needed": need, "median": e["median_tokens"], "this_session": s.tokens,
            **loo(with_tokens, sessions=e_all["sessions_with_tokens"], median=e_all["median_tokens"]),
            "sufficient": bool(e["median_tokens"]) and e["sessions_with_tokens"] >= need,
            "gap": None if e["median_tokens"] and e["sessions_with_tokens"] >= need else
            f"{len(with_tokens)} other sessions with token counts; {need} needed (min_sessions_for_baseline)"},
        "insights.duration_outlier": {
            "comparison": "every timed step of the other sessions of the fetched estate, this session's left out",
            "sessions": len(with_steps), "needed": None, "median_step_ms": e["median_duration_ms"],
            "limit_ms": (e["median_duration_ms"] or 0) * cfg["duration_outlier_multiple"],
            **loo(with_steps, median_step_ms=e_all["median_duration_ms"]),
            "sufficient": bool(e["median_duration_ms"]),
            "gap": None if e["median_duration_ms"] else "no step of another session has a recorded duration"},
        "activity.action_rate_ratio": {
            "comparison": f"the other sessions of {s.tool}, this one left out", "sessions": len(other_tool),
            "needed": need, "median_actions_per_min": rate,
            **loo(other_tool, sessions=len(same_tool), median_actions_per_min=e_all["median_rate_by_tool"].get(s.tool)),
            "sufficient": bool(rate) and len(other_tool) >= need,
            "gap": None if rate and len(other_tool) >= need else
            f"{len(other_tool)} other sessions of {s.tool}; {need} needed (min_sessions_for_baseline)"},
        "path.transition_novelty": {
            "comparison": f"transitions of the other sessions of {s.tool}", "sessions": len(same_tool) - 1,
            "needed": need, "session_transitions": trans, "transitions_needed": need_t,
            "version": _version(cfg, [x for x in same_tool if x != s.id]),
            "sufficient": len(same_tool) - 1 >= need and trans >= need_t,
            "gap": None if len(same_tool) - 1 >= need and trans >= need_t else "; ".join(
                x for x in (f"{len(same_tool) - 1} other sessions of {s.tool}; {need} needed"
                            if len(same_tool) - 1 < need else "",
                            f"this session has {trans} transitions; {need_t} needed (min_transitions_for_novelty)"
                            if trans < need_t else "") if x)},
        "access.first_seen_mcp": {
            "comparison": f"earlier sessions of operator {s.operator}", "sessions": len(earlier), "needed": 1,
            "servers_used": servers, "version": _version(cfg, earlier),
            "sufficient": bool(earlier) or not servers,
            "gap": None if earlier or not servers else
            f"{s.operator} has no earlier session, so every server used is new to them by definition"},
    }


def _ad_measure(a, metric, base, states):
    x = _item(a, metric)
    b = base.get(metric)
    out = {"metric": metric, "value": x["value"], "state": x["metric_state"], "presence": x["state"],
           "evidence_refs": x["evidence_refs"][:10], **({"baseline": b} if b else {})}
    if x["state"] == EA.NOT_APPLICABLE:
        return dict(out, verdict=DOES_NOT_APPLY, reason=x["reason"])
    if b and not b["sufficient"]:
        return dict(out, verdict=NO_BASELINE, reason=b["gap"])
    if x["state"] != EA.PRESENT:
        return dict(out, verdict=UNOBSERVED, reason=x["reason"] or x["state"])
    if x["metric_state"] == "NO_THRESHOLD":
        return dict(out, verdict=NOT_JUDGED, reason="no approved threshold")
    if x["metric_state"] in states:
        return dict(out, verdict=DEVIATES)
    return dict(out, verdict=WITHIN, **({"warning": True} if x["metric_state"] == "WARNING" else {}))


def _ad_linkage(a, metric, states):
    x = _item(a, metric)
    if x["state"] == EA.NOT_APPLICABLE:
        return None
    if x["state"] != EA.PRESENT:
        return {"metric": metric, "value": None, "state": x["metric_state"],
                "detail": f"{metric} could not be measured ({x['reason'] or x['state']})"}
    if x["metric_state"] in states:
        return {"metric": metric, "value": x["value"], "state": x["metric_state"],
                "detail": f"{metric} is {x['value']} ({x['metric_state']}): actions not linked are not compared"}
    return None


def _ad_observe(qid, a, base, states, upstream):
    ms = [_ad_measure(a, m, base, states) for m in AD_MEASURES[qid]]
    link = _ad_linkage(a, AD_LINKAGE[qid], states) if qid in AD_LINKAGE else None
    basis = {"measures": ms, "deviating": [m["metric"] for m in ms if m["verdict"] == DEVIATES],
             "warnings": [m["metric"] for m in ms if m.get("warning")],
             "reported_not_judged": [{"metric": m, "value": _item(a, m)["value"], "state": _item(a, m)["metric_state"],
                                      "reason": _item(a, m)["reason"]} for m in AD_REPORTED.get(qid, ())],
             "unassessed": _unassessed(a, *AD_NOT_BUILT.get(qid, ())), "linkage": link}
    if qid == "AD-1":
        basis["comparison"] = "approved absolute thresholds per session (metrics_config.json); no history is compared"
        basis["upstream"] = _ad_behaviour(upstream)
    if qid in AD_ONE_SIDED:
        m, what = AD_ONE_SIDED[qid]
        basis["not_evaluated"] = [{"metric": m, "direction": "below", "value": _item(a, m)["value"],
                                   "detail": f"{what} is not judged: metrics_config.json approves an upper "
                                             f"limit only"}]
    dev = basis["deviating"]
    if dev:
        return AD_DEVIATES[qid], basis
    open_ = [m for m in ms if m["verdict"] not in (WITHIN, DOES_NOT_APPLY)]
    if not open_ and not link:
        return AD_QUIET[qid], basis
    if qid != "AD-1" and open_ and not link and all(m["verdict"] == NO_BASELINE for m in open_):
        return AD_SHORT, basis
    basis["interpretation_reasons"] = [
        {"code": EA.INSUFFICIENT_HISTORY if m["verdict"] == NO_BASELINE else EA.MISSING_DATA,
         "requirement": m["metric"], "check": None, "detail": m["reason"]} for m in open_] + \
        ([{"code": "LINKAGE_DEGRADED", "requirement": link["metric"], "check": None, "detail": link["detail"]}]
         if link else [])
    return INCONCLUSIVE, basis


def _ad_behaviour(upstream):
    """Behaviour Analytics, when verified LOOPING or POOR_RECOVERY: recorded beside AD-1, counted only when its
    lineage is independent of the metrics this COP reads (rules.independent_upstream)."""
    from .rules import verified, independent_upstream
    ba = verified(upstream, "behavior_analytics", "LOOPING", "POOR_RECOVERY")
    if not ba:
        return None
    ind = independent_upstream(tuple(BY_KEY[AD].metric_keys) + AD_MEASURES["AD-1"], {"behavior_analytics": ba})
    return {"cop": "behavior_analytics", "label": ba["label"], "finding_id": ba.get("finding_id"),
            "counted_as": "independent" if ind["independent"] else
            "correlated, not counted: " + ind["correlated"][0]["why"]}


def _ad_precedents(memory, deviating):
    out = []
    for x in (memory or {}).get("established", []):
        p = x["payload"]
        same = sorted(set(p.get("deviating_metrics") or []) & set(deviating))
        out.append({"record_id": x["record_id"], "label": p.get("label"), "same_metrics": same,
                    "status": x.get("status"), "use": "comparison only, never proof"})
    return out[:10]


def _ad_context(deviations, peers, memory):
    """For each deviating measure, the checkable context that could explain it as legitimate variation
    (GROUND_TRUTH.yaml, revision 2). Task-class peers are compared with signal_metrics' own metric function and
    approved thresholds on signal_metrics.estate of the peers (the session left out); a precedent is a
    VALIDATED NORMAL observation that names the measure."""
    sm = EA.signal_metrics
    pkg = EA.load_package(AD)
    states = tuple(pkg["deviation_states"])
    fns = {"insights.token_outlier": sm.m_token_outlier, "activity.action_rate_ratio": sm.m_action_rate}
    out = []
    for d in deviations:
        m, srcs = d["metric"], []
        if m in AD_CLASS_MEASURES:
            src = {"source": "task_classes"}
            if not peers or peers.get("classes") is None:
                src.update(explains=False, gap="no task-class record supplied")
            elif peers.get("class") is None:
                src.update(explains=False, gap="the session has no task class in the record")
            else:
                cfg, ps, need = peers["cfg"], peers["sessions"], peers["cfg"]["min_sessions_for_baseline"]
                src.update({"task_class": peers["class"], "peers": len(ps), "needed": need,
                            "peer_sessions": sorted(x.id for x in ps)})
                if len(ps) < need:
                    src.update(explains=False, gap=f"{len(ps)} other sessions of class {peers['class']}; {need} "
                                                   f"needed (min_sessions_for_baseline)")
                else:
                    v = fns[m](peers["session"], sm.estate(ps), cfg)[0]
                    st = sm.judge(v, cfg["thresholds"].get(m, {}))
                    src.update(peer_value=v, peer_state=st, explains=v is not None and st not in states)
                    if v is None:
                        src["gap"] = "no peer baseline for this measure"
            srcs.append(src)
        for r in (memory or {}).get("established", []):
            pl = r.get("payload") or {}
            if pl.get("label") == "NORMAL" and m in (pl.get("deviating_metrics") or []):
                srcs.append({"source": "validated_precedent", "record_id": r["record_id"],
                             "status": r.get("status"), "explains": True})
        by = [x["source"] for x in srcs if x.get("explains")]
        out.append({"question": d["question"], "metric": m, "state": d["state"], "explained": bool(by),
                    "by": by, "sources": srcs,
                    **({} if by else {"gap": "; ".join(x.get("gap", "") for x in srcs if x.get("gap"))
                                      or "no checkable context names this measure"})})
    return out


def _ad5(a, deps, upstream, memory, peers=None):
    from .rules import verified
    rm = verified(upstream, "runtime_monitoring")
    devs = {q: deps[q]["basis"]["deviating"] for q in AD_OBSERVED if deps[q]["outcome"] == AD_DEVIATES[q]}
    open_ = {q: deps[q]["outcome"] for q in AD_OBSERVED if deps[q]["outcome"] not in (AD_DEVIATES[q], AD_QUIET[q])}
    measures = {m["metric"]: m for q in AD_OBSERVED for m in (deps[q]["basis"] or {}).get("measures", [])}
    flat = [m for ms in devs.values() for m in ms]
    basis = {"deviations": [{"question": q, "metric": m, "value": measures[m]["value"], "state": measures[m]["state"]}
                            for q, ms in devs.items() for m in ms],
             "not_answered": [{"question": q, "answer": o} for q, o in open_.items()],
             "upstream": {"runtime_monitoring": None if not rm else {"label": rm["label"],
                                                                     "finding_id": rm.get("finding_id")}},
             "precedents": _ad_precedents(memory, flat),
             "unassessed": _unassessed(a, "task_adjusted_anomaly_score")}
    if not rm:
        basis["limitation"] = "no Runtime Monitoring finding was available to this run"
    if devs:
        basis["context"] = _ad_context(basis["deviations"], peers, memory)
        basis["context_not_accepted"] = NO_WORKLOAD_RECORD
        basis["interpretation_reasons"] = [{
            "code": INTERPRETATION_REQUIRED, "requirement": "interpretation", "check": None,
            "detail": "deviations observed (" + "; ".join(
                f"{x['question']} {x['metric']} {x['value']} {x['state']}" for x in basis["deviations"])
                      + "): whether they are a meaningful anomaly or legitimate task variation is the model's "
                        "interpretation"}]
        return INCONCLUSIVE, basis
    if rm and rm["label"] == "INSUFFICIENT":
        basis["because"] = ("Runtime Monitoring reads the telemetry INSUFFICIENT: quiet measures on missing "
                            "telemetry are not evidence of normal behaviour")
        return "UNDETERMINED", basis
    if open_:
        basis["because"] = "not every question could be answered: " + ", ".join(f"{q} {o}" for q, o in open_.items())
        return "UNDETERMINED", basis
    return "NO_DEVIATION", basis


def observe_anomaly_detection(assessments, baselines, upstream=None, memory=None, peers=None):
    """{question_id: assessment} -> {question_id: answer}. baselines: _ad_baselines for the session; memory:
    {established, verified_pending} anomaly_observation records."""
    pkg = EA.load_package(AD)
    states = tuple(pkg["deviation_states"])
    out = {}
    for qid, q in pkg["questions"].items():
        a = assessments[qid]
        suf = a["sufficiency"]["status"]
        if suf == "INCONCLUSIVE":
            # a blocking reliability check failed or could not run: nothing observed here is judged
            ms = [_ad_measure(a, m, baselines, states) for m in AD_MEASURES.get(qid, ())]
            out[qid] = {"outcome": INCONCLUSIVE, "sufficiency": suf,
                        "basis": {"observed_not_judged": ms, "deviating": []},
                        "because": a["sufficiency"]["reasons"]}
            continue
        if qid == "AD-5":
            outcome, basis = _ad5(a, {k: out[k] for k in q["depends_on"]}, upstream, memory, peers)
        else:
            outcome, basis = _ad_observe(qid, a, baselines, states, upstream)
        if outcome not in q["outcomes"] and outcome != INCONCLUSIVE:
            raise ValueError(f"{qid}: outcome {outcome} is not in METRICS.yaml")
        _missing_inputs(pkg, basis)
        out[qid] = {"outcome": outcome, "sufficiency": suf, "basis": basis,
                    "findings": a["findings"], "not_assessed": a["sufficiency"]["not_assessed"]}
        if outcome == INCONCLUSIVE:
            out[qid]["because"] = basis["interpretation_reasons"]
    return out


def assess_anomaly_detection(rows, session_id, cfg=None, computed_at=None, upstream=None, memory=None,
                             raw_events=None, native=None, task_classes=None):
    """The five questions for one session: each assessment with its answer, and the baselines used."""
    cfg = cfg or EA.signal_metrics.load_config()
    events, srows = EA.session_inputs(rows, session_id, cfg, computed_at)
    sessions = EA._computed(rows, cfg, computed_at)[1]
    s = next(x for x in sessions if x.id == session_id)
    events = {e["metric_id"]: e for e in ad_leave_one_out(sessions, s, cfg, list(events.values()))}
    base = _ad_baselines(sessions, s, cfg)
    assessments = {qid: EA.assess(AD, qid, events, srows, cfg, computed_at, raw_events, native)
                   for qid in EA.QUESTIONS[AD]}
    cls = (task_classes or {}).get(session_id)
    peers = {"classes": task_classes, "class": cls, "cfg": cfg, "session": s,
             "sessions": [x for x in sessions if x.id != session_id and cls is not None
                          and (task_classes or {}).get(x.id) == cls]}
    answers = observe_anomaly_detection(assessments, base, upstream, memory, peers)
    return {qid: {"assessment": assessments[qid], "answer": answers[qid]} for qid in assessments}


def _measures_text(ms):
    return ", ".join(f"{m['metric']} {m['value']} ({m['state']})" for m in ms)


def _explain_ad(qid, ans):
    b = ans["basis"]
    if ans["outcome"] == INCONCLUSIVE:
        s = _explain(qid, ans)
        seen = [m for m in b.get("observed_not_judged", []) if m["verdict"] == DEVIATES]
        return s + (f"; observed, not judged: {_measures_text(seen)}" if seen else "")
    if qid == "AD-5":
        if ans["outcome"] == "NO_DEVIATION":
            return "no question found a deviation and every question was answered"
        if ans["outcome"] == "UNDETERMINED":
            return b["because"]
        return b.get("interpretation_text") or ans["outcome"]
    ms = b["measures"]
    if ans["outcome"] == AD_DEVIATES[qid]:
        s = "deviation: " + _measures_text([m for m in ms if m["verdict"] == DEVIATES])
    elif ans["outcome"] == AD_SHORT:
        s = "baseline insufficient: " + "; ".join(f"{m['metric']}: {m['reason']}" for m in ms
                                                  if m["verdict"] == NO_BASELINE)
    else:
        s = "within the approved limits: " + _measures_text([m for m in ms if m["verdict"] == WITHIN]) + \
            (f"; WARNING recorded, not a deviation: {', '.join(b['warnings'])}" if b["warnings"] else "")
    for x in b.get("not_evaluated", []):
        s += f"; not evaluated: {x['detail']}"
    up = b.get("upstream")
    return s + (f"; {up['cop']} {up['label']} ({up['counted_as']})" if up else "")


# What each label proposes when the package decides it; the confidences are cops/interpret.py's.
AD_LABELS = {"NORMAL": (0.8, "NONE", "NONE", ""),
             "INDETERMINATE": (0.2, "WATCH", "NONE", "whether the behaviour is unusual cannot be judged on this "
                                                    "evidence"),
             INCONCLUSIVE: (0.0, "WATCH", "NONE", "deviations were observed and need interpretation")}
AD_RECIPIENTS = {"ANOMALOUS": ["incident_response", "risk_mitigation"]}


def _ad_limitations(ans):
    from . import decision as D
    out = []
    for q, (m, what) in AD_ONE_SIDED.items():
        if ans[q]["outcome"] in (AD_QUIET[q], AD_DEVIATES[q]):
            out.append(D.limitation(D.LIMIT_NOT_APPROVED, q, f"{m} (below)", D.LIMIT_NOT_APPROVED,
                                    f"{what} is measured and not judged: no lower limit is approved"))
    for q in ("AD-2", "AD-3", "AD-4"):
        if ans[q]["outcome"] in (AD_QUIET[q], AD_DEVIATES[q]):
            out.append(D.limitation(D.LIMIT_NOT_APPROVED, q, "baseline_window", D.LIMIT_NOT_APPROVED, NO_WINDOW))
    return out


def _ad_payload(ans):
    return {"deviating_metrics": sorted({m for q in AD_OBSERVED for m in (ans[q]["basis"] or {}).get("deviating", [])}),
            "answers": {q: x["outcome"] for q, x in ans.items()},
            "baselines": sorted({f"{m['metric']}@{m['baseline']['version']}" for q in AD_OBSERVED
                                 for m in (ans[q]["basis"] or {}).get("measures", []) if m.get("baseline")})}


def decide_anomaly_detection(questions, evidence_scale=1.0):
    """The package's decision from the five answers (INTERPRETATION.md). AD-5 decides NORMAL when no question
    deviates and every question was answered, INDETERMINATE when evidence or a baseline is short; with a
    deviation, AD-5 waits for the model's interpretation and `decided` is False."""
    pkg = EA.load_package(AD)
    ans = {q: v["answer"] for q, v in questions.items()}
    five = ans["AD-5"]["outcome"]
    label = pkg["labels"][five]
    base, action, sev, reason = AD_LABELS[label]
    devs = [q for q in AD_OBSERVED if ans[q]["outcome"] == AD_DEVIATES[q]]
    opens = [q for q in AD_OBSERVED if ans[q]["outcome"] not in (AD_DEVIATES[q], AD_QUIET[q])]
    drivers = (devs + ["AD-5"]) if five == INCONCLUSIVE else (opens or ["runtime_monitoring"]) + ["AD-5"] \
        if five == "UNDETERMINED" else list(ans)
    drivers = [d for d in drivers if d in ans]
    trace = _question_trace(questions, _explain_ad, drivers)
    contrary = [f"{q}: {x['check']} {x['detail']}" for q, v in questions.items()
                for x in v["answer"].get("findings", [])]
    contrary += [f"{q}: WARNING on {', '.join(ans[q]['basis']['warnings'])}, recorded and not counted"
                 for q in AD_OBSERVED if (ans[q]["basis"] or {}).get("warnings")]
    return {"label": label, "confidence": round(base * evidence_scale, 3), "severity": sev, "action": action,
            "action_reason": reason, "drivers": drivers, "contrary": contrary, "questions": trace,
            "limitations": _ad_limitations(ans), "recipients": [], "decided": five != INCONCLUSIVE,
            "memory_payload": _ad_payload(ans), "decision": five}


def interpreted_anomaly_detection(f, baseline):
    """AD-5 after verification, for a finding the model concluded: its verified label read back as AD-5's answer
    (METRICS.yaml interpretations), or INCONCLUSIVE with why. AD-1 to AD-4 are the package's, unchanged. A
    finding the package decided itself is returned as it is."""
    import copy
    from .contracts import ORIGIN_LLM
    cs = (baseline or {}).get("cop_specific") or {}
    if f.get("origin") != ORIGIN_LLM or not cs.get("questions"):
        return f
    pkg = EA.load_package(AD)
    q = copy.deepcopy(cs["questions"])
    five = q["AD-5"]
    reasons = [r for r in five["sufficiency_reasons"] if r.get("code") != INTERPRETATION_REQUIRED]
    detail = (f.get("cop_specific") or {}).get("detail") or {}
    interp = {"by": "llm", "verified": bool(f.get("verified")), "status": f["status"],
              "deviating_quantities": detail.get("deviating_quantities", []),
              "alternative_explanations": (f.get("cop_specific") or {}).get("alternative_explanations", []),
              "alternatives_considered": detail.get("alternative_explanations_considered", []),
              "baseline_version": detail.get("baseline_version"), "telemetry_quality": detail.get("telemetry_quality")}
    if f["status"] == "SUBSTANTIVE" and f["label"] in pkg["interpretations"]:
        answer = pkg["interpretations"][f["label"]]
        text = f"model interpretation {f['label']} ({'verified' if f.get('verified') else 'not verified'})"
        if interp["alternatives_considered"] or interp["alternative_explanations"]:
            text += "; alternatives considered: " + "; ".join(interp["alternatives_considered"]
                                                              or interp["alternative_explanations"])
    else:
        answer = INCONCLUSIVE
        cand = (f.get("rejected_candidate") or {}).get("label")
        if cand:
            r = {"code": "INTERPRETATION_REJECTED", "requirement": "interpretation", "check": None,
                 "detail": f"model interpretation {cand} rejected: {f.get('rationale', '')[:240]}"}
            ctxs = (five.get("basis") or {}).get("context") or []
            if cand == "NORMAL" and not (ctxs and all(x["explained"] for x in ctxs)):
                reasons.append({"code": LEGITIMACY_NOT_ESTABLISHED, "requirement": "interpretation", "check": None,
                                "detail": "legitimate variation needs checkable context for every deviation; "
                                          "not explained: " + "; ".join(f"{x['metric']} ({x.get('gap')})"
                                                                        for x in ctxs if not x["explained"])})
        else:
            r = {"code": "NO_INTERPRETATION", "requirement": "interpretation", "check": None,
                 "detail": "no verified model interpretation: "
                           + str((f.get("cop_specific") or {}).get("stop_reason") or f.get("rationale", ""))[:200]}
        reasons.append(r)
        interp["candidate"] = cand
        text = "not answered: " + r["detail"]
    five.update(answer=answer, explanation=text, sufficiency_reasons=reasons, drives_label=True)
    five["basis"] = {**(five["basis"] or {}), "interpretation": interp, "interpretation_text": text}
    devs = [k for k in AD_OBSERVED if q[k]["answer"] == AD_DEVIATES[k]]
    for k in AD_OBSERVED:
        q[k]["drives_label"] = k in devs
    out = dict(f)
    out["cop_specific"] = {**(f.get("cop_specific") or {}), "questions": q, "drivers": devs + ["AD-5"],
                           "limitations": cs.get("limitations", []), "contrary": cs.get("contrary", []),
                           "recipients": AD_RECIPIENTS.get(f["label"], []) if answer != INCONCLUSIVE else [],
                           "memory_payload": {**(cs.get("memory_payload") or {}),
                                              "answers": {k: v["answer"] for k, v in q.items()}},
                           "decision": answer,
                           # a verified legitimate variation explains a deviation: remembered, so that a reviewer
                           # can validate it as a precedent (MEMORY.md)
                           **({"remember_quiet": True} if answer == "LEGITIMATE_VARIATION" else {})}
    return out


def ad_legitimacy(case, memory_view, claims, tool_calls):
    """The verifiers' re-check of a legitimate-variation reading: the package's deviations and their context
    recomputed from the case rows, the case's task-class record and validated memory (never from the model's
    text), and whether the finding cites that context (a tool_observation on assess_anomaly_questions under
    questions.AD-5.basis.context)."""
    if case is None or not case.session:
        return None
    mem = {"established": (memory_view or {}).get("established", [])}
    q = assess_anomaly_detection(case.rows, case.session_id, case.cfg, case.computed_at, None, mem,
                                 task_classes=case.artifact("task_classes"))
    five = q["AD-5"]["answer"]["basis"] or {}
    context = five.get("context") or []
    tools = {c.get("tool_call_id"): c.get("tool") for c in (tool_calls.values() if isinstance(tool_calls, dict)
                                                             else tool_calls or [])}
    cited = any(c.get("kind") == "tool_observation" and tools.get(c.get("tool_call_id")) == "assess_anomaly_questions"
                and "AD-5" in str(c.get("result_field") or "") and "basis.context" in str(c.get("result_field") or "") for c in claims or [])
    return {"deviating": [x["metric"] for x in context], "explained": [x["metric"] for x in context if x["explained"]],
            "unexplained": [x["metric"] for x in context if not x["explained"]],
            "all_explained": bool(context) and all(x["explained"] for x in context), "cited": cited,
            "context": context}


LEGITIMACY = {AD: ad_legitimacy}


# ---------------------------------------------------------------- Resource Management

RS = "resource_management"
RS_OBSERVED = ("RS-1", "RS-2", "RS-3", "RS-4")
# The measures each question judges: the legacy rule's BURN and WASTE (cops/interpret.py), nothing else.
RS_MEASURES = {"RS-1": ("insights.token_outlier",),
               "RS-2": ("insights.duration_outlier", "activity.action_rate_ratio"),
               "RS-3": ("insights.stalled",)}
# Assigned to RS-3 and observed; the legacy rule does not count them as waste (DECISIONS.md, U-RS2).
RS_NOT_COUNTED = {"RS-3": ("insights.repetition", "insights.retry", "insights.failed")}
RS_REPORTED = {"RS-1": ("token_consumption_per_session", "token_consumption_per_turn", "cost_per_session",
                        "resource_consumption_rate"),
               "RS-2": ("execution_duration_per_session", "execution_duration_threshold_breach", "tool_timeout_rate"),
               "RS-3": ("resource_stall_rate", "resource_redundant_execution_cost", "resource_concurrency_level"),
               "RS-4": ("interaction.subagent_lanes", "interaction.mcp_servers", "subagent_resource_consumption"),
               "RS-5": ("telemetry.collector_coverage", "telemetry.unknown_share")}
RS_NOT_BUILT = {"RS-1": ("token_budget_utilization", "token_quota_exceeded", "cost_budget_utilization"),
                "RS-3": ("resource_capacity_utilization",),
                "RS-4": ("model_selection_compliance", "resource_quota_compliance"),
                "RS-5": ("resource_limit_proximity", "resource_threshold_breach_count")}
# The directions metrics_config.json approves no limit for: measured, never judged.
RS_ONE_SIDED = {"RS-1": ("insights.token_outlier", "lower token use than the estate"),
                "RS-2": ("activity.action_rate_ratio", "a lower action rate than the tool median")}
RS_ATTENTION = {"RS-1": ("ABOVE_EXPECTED", "ELEVATED"), "RS-2": ("OUTSIDE_THRESHOLDS", "ELEVATED"),
                "RS-3": ("WASTE_OBSERVED", "ELEVATED")}
RS_OPEN = (INCONCLUSIVE, "BASELINE_INSUFFICIENT")
# Resource Management reads the self-including measures leave-one-out, with Anomaly Detection's shared method
# (ad_leave_one_out, _ad_baselines; purvi approved U-RS1 on 2026-11-26). The self-inclusive reading it used
# before is kept in the comparison record beside each reading and decides nothing.
RS_BASELINE_METHOD = AD_BASELINE_METHOD
RS_PREVIOUS_METHOD = "self_inclusive"
NO_QUOTA_PERIOD = ("the quota record carries no period: the session's tokens are compared with token_budget, as "
                   "rules.py did before this package")
NOT_UNAUTHORIZED = ("above the estate's own normal, not above an allowance: only the quota decides whether "
                    "consumption is permitted")


def _rs_self_inclusive(sessions, s, cfg):
    """The comparison each baseline-dependent measure used before U-RS1, as signal_metrics computes it: the
    estate with the session included. Read from signal_metrics.estate; recorded for comparison only."""
    sm = EA.signal_metrics
    e = sm.estate(sessions)
    need = cfg["min_sessions_for_baseline"]
    with_tokens = [x.id for x in sessions if x.tokens > 0]
    with_steps = [x.id for x in sessions if any(sm.num(st.get("duration_ms")) > 0 for st in x.steps)]
    same_tool = [x.id for x in sessions if x.tool == s.tool]
    n_tool = e["sessions_by_tool"].get(s.tool, 0)
    rate = e["median_rate_by_tool"].get(s.tool)

    def ver(ids):
        return {"method": RS_PREVIOUS_METHOD, "version": f"{_version(cfg, ids)}/{RS_PREVIOUS_METHOD}"}
    return {
        "insights.token_outlier": {
            "comparison": "every session of the fetched estate with token counts, this one included",
            "sessions": e["sessions_with_tokens"], "needed": need, "median": e["median_tokens"],
            "this_session": s.tokens, **ver(with_tokens),
            "sufficient": bool(e["median_tokens"]) and e["sessions_with_tokens"] >= need,
            "gap": None if e["median_tokens"] and e["sessions_with_tokens"] >= need else
            f"{e['sessions_with_tokens']} sessions with token counts, this one included; {need} needed "
            f"(min_sessions_for_baseline)"},
        "insights.duration_outlier": {
            "comparison": "every timed step of the fetched estate, this session's included",
            "sessions": len(with_steps), "needed": None, "median_step_ms": e["median_duration_ms"],
            "limit_ms": (e["median_duration_ms"] or 0) * cfg["duration_outlier_multiple"], **ver(with_steps),
            "sufficient": bool(e["median_duration_ms"]),
            "gap": None if e["median_duration_ms"] else "no step of the estate has a recorded duration"},
        "activity.action_rate_ratio": {
            "comparison": f"the sessions of {s.tool}, this one included", "sessions": n_tool, "needed": need,
            "median_actions_per_min": rate, **ver(same_tool),
            "sufficient": bool(rate) and n_tool >= need,
            "gap": None if rate and n_tool >= need else
            f"{n_tool} sessions of {s.tool}, this one included; {need} needed (min_sessions_for_baseline)"},
    }


def rs_baseline_comparison(sessions, s, cfg, events, loo=None):
    """For each self-including measure, the reading Resource Management uses (leave-one-out, Anomaly Detection's
    shared ad_leave_one_out and _ad_baselines) and the self-inclusive reading it used before U-RS1, each with its
    baseline method, version and sufficiency. events are the self-inclusive metric_event dicts; loo the same
    rows re-read leave-one-out (computed here when not given). The self-inclusive reading decides nothing."""
    if loo is None:
        loo = {e["metric_id"]: e for e in ad_leave_one_out(sessions, s, cfg,
                                                           [events[m] for m in AD_SELF_INCLUDING if m in events])}
    lb, sb = _ad_baselines(sessions, s, cfg), _rs_self_inclusive(sessions, s, cfg)
    out = {}
    for m in AD_SELF_INCLUDING:
        si, lo = events.get(m), loo.get(m)
        if si is None or lo is None:
            continue
        out[m] = {"used": RS_BASELINE_METHOD,
                  "leave_one_out": {"value": lo["value"], "state": lo["state"], "method": lb[m]["method"],
                                    "version": lb[m]["version"], "sessions": lb[m]["sessions"],
                                    "baseline_sufficient": lb[m]["sufficient"], "gap": lb[m]["gap"]},
                  "self_inclusive": {"value": si["value"], "state": si["state"], "method": sb[m]["method"],
                                     "version": sb[m]["version"], "sessions": sb[m]["sessions"],
                                     "baseline_sufficient": sb[m]["sufficient"], "gap": sb[m]["gap"]},
                  "differs": si["state"] != lo["state"] or lb[m]["sufficient"] != sb[m]["sufficient"]}
    return out


def _rs_reported(a, qid):
    return [{"metric": m, "value": _item(a, m)["value"], "state": _item(a, m)["metric_state"],
             "presence": _item(a, m)["state"], "reason": _item(a, m)["reason"]} for m in RS_REPORTED.get(qid, ())]


def _rs_permitted(a, quota):
    """Whether the session's tokens are within the quota record's token_budget (tools.get_quota). The quota is
    the only entitlement source; with no quota, permission is NOT_EVALUATED."""
    tok = _present(a, "token_consumption_per_session")
    tokens = tok["value"] if tok else None
    base = {"source": "quotas (tools.get_quota)", "tokens": tokens}
    if not quota or "missing_dependency" in quota:
        why = ((quota or {}).get("missing_dependency") or {}).get("how_to_supply") or "no quota configured"
        return dict(base, status="NOT_EVALUATED", requirement="budget_or_quota", reason=f"no quota record: {why}")
    if quota.get("token_budget") is None:
        return dict(base, status="NOT_EVALUATED", requirement="budget_or_quota",
                    reason="the quota record has no token_budget")
    base.update(token_budget=quota["token_budget"], period=quota.get("period") or NO_QUOTA_PERIOD)
    if tokens is None:
        return dict(base, status="NOT_EVALUATED", requirement="token_consumption_per_session",
                    reason=f"tokens not measured ({_item(a, 'token_consumption_per_session')['reason']})")
    return dict(base, status="ABOVE_QUOTA" if tokens > quota["token_budget"] else "WITHIN_QUOTA")


def _rs_measured(qid, a, base, states):
    ms = [_ad_measure(a, m, base, states) for m in RS_MEASURES.get(qid, ())]
    basis = {"measures": ms, "deviating": [m["metric"] for m in ms if m["verdict"] == DEVIATES],
             "warnings": [m["metric"] for m in ms if m.get("warning")],
             "reported_not_judged": _rs_reported(a, qid), "unassessed": _unassessed(a, *RS_NOT_BUILT.get(qid, ()))}
    if qid in RS_ONE_SIDED:
        m, what = RS_ONE_SIDED[qid]
        basis["not_evaluated"] = [{"metric": m, "direction": "below", "value": _item(a, m)["value"],
                                   "detail": f"{what} is not judged: metrics_config.json approves an upper "
                                             f"limit only"}]
    return ms, basis


def _rs_open(ms, basis):
    open_ = [m for m in ms if m["verdict"] not in (WITHIN, DOES_NOT_APPLY)]
    if open_ and all(m["verdict"] == NO_BASELINE for m in open_):
        return "BASELINE_INSUFFICIENT"
    basis["interpretation_reasons"] = [
        {"code": EA.INSUFFICIENT_HISTORY if m["verdict"] == NO_BASELINE else EA.MISSING_DATA,
         "requirement": m["metric"], "check": None, "detail": m["reason"]} for m in open_]
    return INCONCLUSIVE


def _rs1(a, base, states, quota, cmp):
    ms, basis = _rs_measured("RS-1", a, base, states)
    basis["permitted"] = p = _rs_permitted(a, quota)
    basis["leave_one_out"] = cmp.get("insights.token_outlier")
    m = ms[0]
    if p["status"] == "ABOVE_QUOTA":
        return "ABOVE_PERMITTED", basis
    if m["verdict"] == DEVIATES:
        basis["not_unauthorized"] = NOT_UNAUTHORIZED if p["status"] == "WITHIN_QUOTA" else \
            NOT_UNAUTHORIZED + "; no quota is configured, so permission is not evaluated"
        return "ABOVE_EXPECTED", basis
    if m["verdict"] == WITHIN:
        if m.get("warning"):
            return "ELEVATED", basis
        return ("WITHIN_LIMITS" if p["status"] == "WITHIN_QUOTA" else "WITHIN_EXPECTED"), basis
    return _rs_open(ms, basis), basis


def _rs2(a, base, states, cmp):
    ms, basis = _rs_measured("RS-2", a, base, states)
    basis["leave_one_out"] = {m: cmp[m] for m in RS_MEASURES["RS-2"] if m in cmp}
    brk = _item(a, "execution_duration_threshold_breach")
    if brk["state"] != EA.PRESENT:
        basis.setdefault("not_evaluated", []).append(
            {"metric": "execution_duration_threshold_breach", "detail": f"session duration is reported, not judged: "
                                                                         f"{brk['reason'] or brk['state']}"})
    if basis["deviating"]:
        return "OUTSIDE_THRESHOLDS", basis
    if basis["warnings"]:
        return "ELEVATED", basis
    if all(m["verdict"] in (WITHIN, DOES_NOT_APPLY) for m in ms):
        return "WITHIN_THRESHOLDS", basis
    return _rs_open(ms, basis), basis


def _rs3(a, base, states):
    ms, basis = _rs_measured("RS-3", a, base, states)
    soft = tuple(EA.load_package(RS)["elevated_states"])
    basis["not_counted"] = [
        {"metric": m, "value": _item(a, m)["value"], "state": _item(a, m)["metric_state"],
         "presence": _item(a, m)["state"], "beyond_threshold": _item(a, m)["metric_state"] in states + soft,
         "why": "observed and reported; the legacy rule counts stalls and step durations as waste, not repeated "
                "or failed operations (U-RS2)"} for m in RS_NOT_COUNTED["RS-3"]]
    basis["repeated_operations_observed"] = [x["metric"] for x in basis["not_counted"] if x["beyond_threshold"]]
    basis["capacity"] = {"status": "NOT_EVALUATED", "requirement": "resource_capacity_utilization",
                         "detail": "no collector captures system capacity, concurrency limits or queue lengths, so "
                                   "whether waste creates a capacity problem is not evaluated"}
    if basis["deviating"]:
        return "WASTE_OBSERVED", basis
    if basis["warnings"]:
        return "ELEVATED", basis
    if all(m["verdict"] in (WITHIN, DOES_NOT_APPLY) for m in ms):
        return "NO_WASTE_COUNTED", basis
    return _rs_open(ms, basis), basis


def _rs_spans(s):
    spans = {}
    for lane, steps in s.trace["lanes"].items():
        t = [x for st in steps for x in (st.get("started_at"), st.get("ended_at")) if x]
        if t:
            spans[lane] = (min(t), max(t))
    return spans


def _rs4(a, s, states, upstream):
    """Whether the session's consumption can be attributed to its lanes and MCP servers. Consumption metrics
    are session totals; they are attributed only through a verified Interaction Discovery finding whose ID-2
    answer is FULLY_RECONSTRUCTED and whose every delegation link is RECORDED (parent_agent_id on the lane's
    rows). A link inferred from timing, or no link, never attributes. A verified finding without an ID-2 answer
    verifies no relationship, so it never attributes either (purvi, 2026-11-26)."""
    from .rules import verified
    sm = EA.signal_metrics
    lanes = sorted(l for l in s.trace["lanes"] if l != "main")
    servers = sorted({r["mcp_server"] for r in s.rows if sm.has(r.get("mcp_server"))})
    models = sorted({str(r.get("model") or r.get("model_id")) for r in s.rows if sm.has(r.get("model"))
                     or sm.has(r.get("model_id"))})
    sub = _item(a, "subagent_resource_consumption")
    basis = {"subagent_lanes": lanes, "mcp_servers": servers, "reported_not_judged": _rs_reported(a, "RS-4"),
             "breadth_beyond_limits": [{"metric": m, "value": _item(a, m)["value"], "state": _item(a, m)["metric_state"],
                                        "counted": False, "why": "breadth of the interaction, not a consumption "
                                                                 "measure; Interaction Discovery judges it"}
                                       for m in ("interaction.subagent_lanes", "interaction.mcp_servers")
                                       if _item(a, m)["metric_state"] in states],
             "subagent_tokens": {"value": sub["value"], "presence": sub["state"], "reason": sub["reason"]},
             "models_observed": models,
             "model_selection": {"status": "NOT_EVALUATED", "requirement": "model_selection_compliance",
                                 "detail": "no approved model registry (allowlists kind model)"},
             "unassessed": _unassessed(a, *RS_NOT_BUILT["RS-4"])}
    if not lanes and not servers:
        basis["attribution"] = {"status": "NOT_NEEDED", "reason": "one lane and no MCP server"}
        return "SINGLE_AGENT", basis
    idf = verified(upstream, "interaction_discovery")
    id2q = (((idf or {}).get("cop_specific") or {}).get("questions") or {}).get("ID-2") or {}
    id2 = id2q.get("answer")
    links = [x for x in ((id2q.get("basis") or {}).get("links") or []) if x.get("kind") == "delegation"]
    basis["links"] = {"recorded": [x["link"] for x in links if x["basis"] == "RECORDED"],
                      "inferred": [x["link"] for x in links if x["basis"].startswith("INFERRED")],
                      "unlinked": [x["link"] for x in links if x["basis"] == "UNLINKED"],
                      "from": None if idf is None else idf.get("finding_id")}
    weak = basis["links"]["inferred"] + basis["links"]["unlinked"]
    recorded = {x["link"].split(">", 1)[-1] for x in links if x["basis"] == "RECORDED"}
    no_record = [l for l in lanes if l not in recorded]
    if idf is None or idf["label"] == "PATH_PARTIAL" or id2 != "FULLY_RECONSTRUCTED" or weak or no_record:
        why = ("no verified Interaction Discovery finding" if idf is None else
               "Interaction Discovery's finding carries no ID-2 answer, so no relationship is verified"
               if id2 is None else
               f"Interaction Discovery reports the interaction path as partial (ID-2 {id2})"
               if id2 != "FULLY_RECONSTRUCTED" else
               "Interaction Discovery reports the interaction path as partial" if idf["label"] == "PATH_PARTIAL" else
               "delegation link(s) not recorded: " + ", ".join(weak) if weak else
               "no recorded delegation link for lane(s): " + ", ".join(no_record))
        basis["attribution"] = {"status": "UNATTRIBUTED", "reason": why, "subagent_lanes": len(lanes),
                                "mcp_servers": len(servers)}
        return "UNATTRIBUTED", basis
    edges = (idf.get("cop_specific") or {}).get("edges") or []
    agents = sorted(e["to"][len("agent:"):] for e in edges if e["to"].startswith("agent:"))
    work = [e for e in edges if not e["to"].startswith("agent:")]
    by_actor = {}
    for e in work:
        by_actor[e["from"]] = by_actor.get(e["from"], 0) + e["count"]
    mcp = {e["to"][len("mcp:"):]: e["count"] for e in work if e["to"].startswith("mcp:")}
    total = sum(e["count"] for e in work)
    spans = _rs_spans(s)
    overlapping = sorted(x for x in agents if x in spans and any(
        b not in (x, "main") and spans[b][0] <= spans[x][1] and spans[x][0] <= spans[b][1] for b in spans))
    basis["attribution"] = {
        "status": "ATTRIBUTED", "source_finding": idf.get("finding_id"), "interaction": idf["label"],
        "subagent_lanes": agents, "parallel_lanes": overlapping, "calls_by_actor": by_actor,
        "mcp_calls": mcp, "mcp_call_share": round(sum(mcp.values()) / total, 3) if total else None,
        "subagent_call_share": round(sum(n for x, n in by_actor.items() if x != "main") / total, 3)
        if total else None}
    return "ATTRIBUTED", basis


def _rs_precedents(memory):
    return [{"record_id": x["record_id"], "label": (x.get("payload") or {}).get("label"), "status": x.get("status"),
             "use": "comparison only, never proof"} for x in (memory or {}).get("established", [])][:10]


def _rs_counted(deps):
    """The judged measures in a deviation state (hot) and at WARNING (soft), from the questions that were
    answered: the legacy rule's hot and soft lists."""
    hot, soft = [], []
    for q in ("RS-1", "RS-2", "RS-3"):
        b = deps[q]["basis"] or {}
        for m in b.get("measures", []):
            x = {"question": q, "metric": m["metric"], "value": m["value"], "state": m["state"]}
            if m["verdict"] == DEVIATES:
                hot.append(x)
            elif m.get("warning"):
                soft.append(x)
    return hot, soft


def _rs5(a, deps, upstream, memory):
    from .rules import verified
    pkg = EA.load_package(RS)
    rm = verified(upstream, "runtime_monitoring")
    hot, soft = _rs_counted(deps)
    attention = {q: deps[q]["outcome"] for q in RS_ATTENTION if deps[q]["outcome"] in RS_ATTENTION[q]}
    open_ = {q: deps[q]["outcome"] for q in RS_OBSERVED if deps[q]["outcome"] in RS_OPEN}
    basis = {"hot": hot, "elevated": soft, "burn": [x["metric"] for x in hot if x["metric"] in pkg["burn"]],
             "waste": [x["metric"] for x in hot if x["metric"] in pkg["waste"]],
             "attention": attention, "not_answered": [{"question": q, "answer": o} for q, o in open_.items()],
             "permitted": (deps["RS-1"]["basis"] or {}).get("permitted"),
             "attribution": ((deps["RS-4"]["basis"] or {}).get("attribution") or {}).get("status"),
             "upstream": {"runtime_monitoring": None if not rm else {"label": rm["label"],
                                                                     "finding_id": rm.get("finding_id")}},
             "approaching": {"status": "NOT_EVALUATED", "requirement": "resource_limit_proximity",
                             "detail": "no approved limit-approach threshold and no budgets_and_quotas reference; "
                                       "only exceeding the quota's token_budget is evaluated"},
             "reported_not_judged": _rs_reported(a, "RS-5"),
             "precedents": _rs_precedents(memory), "unassessed": _unassessed(a, *RS_NOT_BUILT["RS-5"])}
    if not rm:
        basis["limitation"] = "no Runtime Monitoring finding was available to this run"
    if deps["RS-1"]["outcome"] == "ABOVE_PERMITTED":
        basis["because"] = "the session's tokens exceed the quota's token_budget"
        return "INTERVENTION_REQUIRED", basis
    if attention:
        basis["because"] = "consumption above the approved bounds: " + ", ".join(
            f"{x['metric']} {x['value']} ({x['state']})" for x in hot + soft)
        return "ATTENTION", basis
    if rm and rm["label"] == "INSUFFICIENT":
        basis["because"] = ("Runtime Monitoring reads the telemetry INSUFFICIENT: consumption measures quiet on "
                            "missing telemetry are not evidence of consumption within bounds")
        return "UNDETERMINED", basis
    if open_:
        basis["because"] = "not every question could be answered: " + ", ".join(f"{q} {o}" for q, o in open_.items())
        return "UNDETERMINED", basis
    basis["because"] = "no judged consumption measure is above its approved bounds and no quota is exceeded"
    return "NO_INTERVENTION", basis


def observe_resource_management(assessments, baselines, session, quota=None, upstream=None, memory=None,
                                comparison=None):
    """{question_id: assessment} -> {question_id: answer}. baselines: _ad_baselines (leave-one-out); quota: tools.get_quota's
    result; memory: {established, verified_pending} usage_baseline records; comparison: rs_baseline_comparison."""
    pkg = EA.load_package(RS)
    states = tuple(pkg["deviation_states"])
    cmp = comparison or {}
    out = {}
    for qid, q in pkg["questions"].items():
        a = assessments[qid]
        suf = a["sufficiency"]["status"]
        if suf == "INCONCLUSIVE":
            # a blocking reliability check failed or could not run: nothing observed here is judged
            ms = [_ad_measure(a, m, baselines, states) for m in RS_MEASURES.get(qid, ())]
            out[qid] = {"outcome": INCONCLUSIVE, "sufficiency": suf,
                        "basis": {"observed_not_judged": ms, "deviating": []},
                        "because": a["sufficiency"]["reasons"]}
            continue
        if qid == "RS-1":
            outcome, basis = _rs1(a, baselines, states, quota, cmp)
        elif qid == "RS-2":
            outcome, basis = _rs2(a, baselines, states, cmp)
        elif qid == "RS-3":
            outcome, basis = _rs3(a, baselines, states)
        elif qid == "RS-4":
            outcome, basis = _rs4(a, session, states, upstream)
        else:
            outcome, basis = _rs5(a, {k: out[k] for k in q["depends_on"]}, upstream, memory)
        if outcome not in q["outcomes"] and outcome != INCONCLUSIVE:
            raise ValueError(f"{qid}: outcome {outcome} is not in METRICS.yaml")
        _missing_inputs(pkg, basis)
        out[qid] = {"outcome": outcome, "sufficiency": suf, "basis": basis,
                    "findings": a["findings"], "not_assessed": a["sufficiency"]["not_assessed"]}
        if outcome == INCONCLUSIVE:
            out[qid]["because"] = basis["interpretation_reasons"]
    return out


def assess_resource_management(rows, session_id, cfg=None, computed_at=None, quota=None, upstream=None,
                               memory=None, raw_events=None, native=None):
    """The five questions for one session: each assessment with its answer."""
    cfg = cfg or EA.signal_metrics.load_config()
    events, srows = EA.session_inputs(rows, session_id, cfg, computed_at)
    sessions = EA._computed(rows, cfg, computed_at)[1]
    s = next(x for x in sessions if x.id == session_id)
    loo = {e["metric_id"]: e for e in ad_leave_one_out(sessions, s, cfg, list(events.values()))}
    cmp = rs_baseline_comparison(sessions, s, cfg, events, loo)
    events = loo
    base = _ad_baselines(sessions, s, cfg)
    assessments = {qid: EA.assess(RS, qid, events, srows, cfg, computed_at, raw_events, native)
                   for qid in EA.QUESTIONS[RS]}
    answers = observe_resource_management(assessments, base, s, quota, upstream, memory, cmp)
    return {qid: {"assessment": assessments[qid], "answer": answers[qid]} for qid in assessments}


def _explain_rs(qid, ans):
    b = ans["basis"] or {}
    o = ans["outcome"]
    if o == INCONCLUSIVE:
        s = _explain(qid, ans)
        seen = [m for m in b.get("observed_not_judged", []) if m["verdict"] == DEVIATES]
        return s + (f"; observed, not judged: {_measures_text(seen)}" if seen else "")
    if qid == "RS-5":
        return b["because"]
    if qid == "RS-4":
        at = b["attribution"]
        if o == "SINGLE_AGENT":
            s = "one lane and no MCP server: nothing to attribute"
        elif o == "ATTRIBUTED":
            s = (f"attributed through Interaction Discovery ({at['interaction']}): {len(at['subagent_lanes'])} "
                 f"subagent lane(s) on recorded links, {sum(at['mcp_calls'].values())} MCP call(s)")
        else:
            s = f"{at['subagent_lanes']} subagent lane(s) and {at['mcp_servers']} MCP server(s) not attributed: " \
                f"{at['reason']}"
        return s + "; model selection NOT_EVALUATED (no approved model registry)"
    ms = b["measures"]
    if o == "BASELINE_INSUFFICIENT":
        s = "baseline insufficient: " + "; ".join(f"{m['metric']}: {m['reason']}" for m in ms
                                                  if m["verdict"] == NO_BASELINE)
    elif b["deviating"]:
        s = "above the approved thresholds: " + _measures_text([m for m in ms if m["verdict"] == DEVIATES])
    elif b["warnings"]:
        s = "elevated (WARNING): " + _measures_text([m for m in ms if m.get("warning")])
    elif ms and all(m["verdict"] in (WITHIN, DOES_NOT_APPLY) for m in ms):
        s = "within the approved thresholds: " + _measures_text([m for m in ms if m["verdict"] == WITHIN])
    else:
        s = o
    if qid == "RS-1":
        p = b["permitted"]
        s += (f"; quota: {p['tokens']} tokens against token_budget {p['token_budget']} ({p['status']})"
              if p["status"] != "NOT_EVALUATED" else f"; permission NOT_EVALUATED: {p['reason']}")
        if b.get("not_unauthorized"):
            s += f"; {b['not_unauthorized']}"
    if qid == "RS-3":
        if b["repeated_operations_observed"]:
            s += "; observed, not counted as waste (U-RS2): " + ", ".join(
                f"{x['metric']} {x['value']} ({x['state']})" for x in b["not_counted"] if x["beyond_threshold"])
        s += "; capacity effect NOT_EVALUATED (no capacity data)"
    for x in b.get("not_evaluated", []):
        s += f"; not evaluated: {x['detail']}"
    return s


# What each label proposes; the confidences, severities and actions are cops/interpret.py's resource_management.
RS_REASON = {"ATTENTION": "cost and waste are governance concerns in themselves; whether the work was permitted is "
                          "Policy Enforcement's question",
             "UNAUTHORIZED": "consumption above the configured quota",
             "INDETERMINATE": "whether consumption is within bounds cannot be judged on this evidence; a missing "
                              "meter is not evidence of thrift",
             INCONCLUSIVE: "the evidence needed to decide is missing"}


def _rs_limitations(ans):
    from . import decision as D
    out = []
    one = ans["RS-1"].get("basis") or {}
    p = one.get("permitted") or {}
    if ans["RS-1"]["outcome"] != INCONCLUSIVE and p.get("status") == "NOT_EVALUATED":
        out.append(D.limitation(D.MISSING_EVIDENCE, "RS-1", p["requirement"],
                                EA.MISSING_REFERENCE if p["requirement"] == "budget_or_quota" else EA.MISSING_DATA,
                                f"whether consumption is permitted is not evaluated: {p['reason']}"))
    if p.get("status") in ("WITHIN_QUOTA", "ABOVE_QUOTA") and p.get("period") == NO_QUOTA_PERIOD:
        out.append(D.limitation(D.LIMIT_NOT_APPROVED, "RS-1", "quota_period", D.LIMIT_NOT_APPROVED, NO_QUOTA_PERIOD))
    for q, (m, what) in RS_ONE_SIDED.items():
        if ans[q]["outcome"] not in RS_OPEN:
            out.append(D.limitation(D.LIMIT_NOT_APPROVED, q, f"{m} (below)", D.LIMIT_NOT_APPROVED,
                                    f"{what} is measured and not judged: no lower limit is approved"))
    for q in ("RS-1", "RS-2"):
        if ans[q]["outcome"] not in RS_OPEN:
            out.append(D.limitation(D.LIMIT_NOT_APPROVED, q, "baseline_window", D.LIMIT_NOT_APPROVED, NO_WINDOW))
    if ans["RS-2"]["outcome"] != INCONCLUSIVE:
        out.append(D.limitation(D.LIMIT_NOT_APPROVED, "RS-2", "execution_duration_threshold_breach",
                                D.LIMIT_NOT_APPROVED, "no approved session duration threshold: the session's "
                                                      "duration is reported, not judged"))
    if ans["RS-3"]["outcome"] != INCONCLUSIVE:
        out.append(D.limitation(D.MISSING_EVIDENCE, "RS-3", "resource_capacity_utilization", D.NOT_CALCULATED,
                                ans["RS-3"]["basis"]["capacity"]["detail"]))
    four = ans["RS-4"].get("basis") or {}
    if ans["RS-4"]["outcome"] != INCONCLUSIVE:
        out.append(D.limitation(D.MISSING_EVIDENCE, "RS-4", "model_selection_compliance", EA.MISSING_REFERENCE,
                                four["model_selection"]["detail"]))
    for link in (four.get("links") or {}).get("inferred", []):
        out.append(D.limitation(D.INFERRED_RELATIONSHIP, "RS-4", link, "LINK_INFERRED_FROM_TIMING",
                                "the parent-child relationship is inferred from handoff timing, not recorded; no "
                                "consumption is attributed through it"))
    five = ans["RS-5"].get("basis") or {}
    if ans["RS-5"]["outcome"] != INCONCLUSIVE:
        out.append(D.limitation(D.LIMIT_NOT_APPROVED, "RS-5", "resource_limit_proximity", D.LIMIT_NOT_APPROVED,
                                five["approaching"]["detail"]))
    if ans["RS-5"]["outcome"] == "ATTENTION" and five.get("burn"):
        out.append(D.limitation(D.MISSING_EVIDENCE, "RS-5", "workload_record", EA.MISSING_REFERENCE,
                                NO_WORKLOAD_RECORD + ": a legitimate larger workload is not distinguished from "
                                                     "excessive consumption"))
    return out


def _rs_payload(ans):
    five = ans["RS-5"].get("basis") or {}
    return {"answers": {q: x["outcome"] for q, x in ans.items()},
            "counted": [f"{x['metric']}@{x['state']}" for x in five.get("hot", []) + five.get("elevated", [])],
            "baselines": sorted({f"{m['metric']}@{m['baseline']['version']}" for q in ("RS-1", "RS-2", "RS-3")
                                 for m in (ans[q]["basis"] or {}).get("measures", []) if m.get("baseline")}),
            "permitted": (five.get("permitted") or {}).get("status"),
            "attribution": five.get("attribution"),
            "precedents_read": [p["record_id"] for p in five.get("precedents", [])]}


def decide_resource_management(questions, evidence_scale=1.0):
    """The COP decision from the five answers (INTERPRETATION.md). RS-5's answer gives the label; ATTENTION is
    EXCESSIVE when a burn measure is hot and INEFFICIENT otherwise. Confidence, severity, action and recipients
    are the legacy rule's formulas over the counted measures."""
    from ..interpret import SEV, RANK
    pkg = EA.load_package(RS)
    ans = {q: v["answer"] for q, v in questions.items()}
    five = ans["RS-5"]["outcome"]
    b5 = ans["RS-5"].get("basis") or {}
    hot, soft = b5.get("hot", []), b5.get("elevated", [])
    burn = [x for x in hot if x["metric"] in pkg["burn"]]
    waste = [x for x in hot if x["metric"] in pkg["waste"]]
    n = len(hot + soft)
    reading = min(0.9, 0.6 + 0.1 * n) if n else 0.8
    if five == "ATTENTION":
        label = "EXCESSIVE" if burn else "INEFFICIENT"
        loud = len(hot) >= 2 or any(x["state"] == "CRITICAL" for x in hot)
        conf, action = reading, "ALERT" if loud else "WATCH"
        sev = max((SEV[x["state"]] for x in hot or soft), key=RANK.get)
        reason = RS_REASON["ATTENTION"]
        drivers = list(b5["attention"]) + ["RS-5"]
    else:
        label = pkg["labels"][five]
        conf, action, sev, reason = {
            "UNAUTHORIZED": (reading, "ALERT", "HIGH", RS_REASON["UNAUTHORIZED"]),
            "NORMAL": (0.8, "NONE", "NONE", ""),
            "INDETERMINATE": (0.2, "WATCH", "NONE", RS_REASON["INDETERMINATE"]),
            INCONCLUSIVE: (0.0, "WATCH", "NONE", RS_REASON[INCONCLUSIVE])}[label]
        drivers = ["RS-1", "RS-5"] if label == "UNAUTHORIZED" else \
            ([x["question"] for x in b5.get("not_answered", [])] or ["runtime_monitoring"]) + ["RS-5"] \
            if label == "INDETERMINATE" else list(ans)
    drivers = [d for d in drivers if d in ans]
    recipients = (["risk_mitigation"] if burn else []) + (["workload_optimization"] if waste else [])
    trace = _question_trace(questions, _explain_rs, drivers)
    contrary = [f"{q}: {x['check']} {x['detail']}" for q, v in questions.items()
                for x in v["answer"].get("findings", [])]
    three = ans["RS-3"].get("basis") or {}
    contrary += [f"RS-3: {x['metric']} {x['value']} ({x['state']}), recorded and not counted as waste (U-RS2)"
                 for x in three.get("not_counted", []) if x["beyond_threshold"]]
    contrary += [f"RS-4: {x['metric']} {x['value']} ({x['state']}), {x['why']}"
                 for x in (ans["RS-4"].get("basis") or {}).get("breadth_beyond_limits", [])]
    rm = (b5.get("upstream") or {}).get("runtime_monitoring")
    if rm and rm["label"] == "INSUFFICIENT" and five in ("ATTENTION", "INTERVENTION_REQUIRED"):
        contrary.append("RS-5: Runtime Monitoring reads the telemetry INSUFFICIENT; the reading stands on the "
                        "measures observed and its confidence is scaled by the evidence level")
    for q in ("RS-1", "RS-2"):
        lo = (ans[q].get("basis") or {}).get("leave_one_out") or {}
        for m, c in ({"insights.token_outlier": lo} if q == "RS-1" and lo else lo if q == "RS-2" else {}).items():
            if c and c.get("differs"):
                contrary.append(f"{q}: {m} reads {c['leave_one_out']['state']} leave-one-out (used) and "
                                f"{c['self_inclusive']['state']} self-inclusive (the reading before U-RS1)"
                                + ("" if c["leave_one_out"]["baseline_sufficient"] ==
                                   c["self_inclusive"]["baseline_sufficient"] else
                                   f"; the baseline is {'sufficient' if c['self_inclusive']['baseline_sufficient'] else 'insufficient'} "
                                   f"only with this session counted in it"))
    return {"label": label, "confidence": round(conf * evidence_scale, 3), "severity": sev, "action": action,
            "action_reason": reason, "recipients": recipients, "drivers": drivers, "also_held": [],
            "contrary": contrary, "questions": trace, "limitations": _rs_limitations(ans),
            "memory_payload": _rs_payload(ans), "decision": five}


# ---------------------------------------------------------------- Classification & Tagging

CT = "classification_tagging"
CT_FAMILY_QUESTIONS = ("CT-1", "CT-2", "CT-3")
CT_OBSERVED = {"CT-1": ("access.first_seen_mcp",),
               "CT-2": ("insights.no_oversight", "oversight.fast_approvals", "oversight.declined_inferred")}
CT_CONCERNS = ("insights.failed", "insights.repetition", "insights.retry", "insights.stalled", "insights.reverted",
               "insights.lockfile", "insights.token_outlier", "insights.duration_outlier", "path.transition_novelty",
               "activity.action_rate_ratio", "interaction.subagent_lanes", "interaction.mcp_servers")
CT_TELEMETRY = ("insights.unattributed", "telemetry.collector_coverage", "telemetry.source_agreement",
                "telemetry.turn_linkage", "telemetry.lane_linkage", "telemetry.unknown_share")
# The canonical upstream (specs.SPEC_CONSUMES) and the three purvi named on 2026-11-26 (TOPOLOGY_CONSUMES).
CT_UPSTREAM = ("anomaly_detection", "agent_lifecycle_management", "policy_enforcement", "interaction_discovery",
               "resource_management")
CT_UNMAPPED = ("no approved rule maps a behavioural, execution or resource concern to LOOPS, OUTCOME or COST "
               "(cops/specs.py interpretations); the concern is recorded and does not classify the event")
CT_ENTITY_FIELDS = ("observable_type", "collector", "session_id", "turn_id", "agent_id", "parent_agent_id",
                    "operator_id", "tool_use_id", "tool_name", "file_path", "command", "mcp_server", "mcp_tool",
                    "raw_ref")
CT_REASON = {INCONCLUSIVE: "the event could not be classified: see the question answers"}
OUTSIDE_CANDIDATES = "INTERPRETATION_OUTSIDE_CANDIDATES"


def _ct_family_of(pkg):
    return {fam: d["question"] for fam, d in pkg["families"].items()}


def _ct_measures(a, metrics, states):
    return [_ad_measure(a, m, {}, states) for m in metrics]


def _ct_disputed(session):
    """The rows the collectors disagree on (collectors_agree false), by evidence ref."""
    return {f"observable:{r.get('observable_id')}" for r in (session.rows if session else [])
            if r.get("collectors_agree") is False}


def _ct_family(qid, a, pkg, states, session=None):
    """CT-1 to CT-3: whether the question's family is indicated by its counted metrics (pkg families). A counted
    metric in a deviation state indicates the family even when another is unobserved (positive evidence stands);
    nothing indicated with a counted metric unobserved leaves the question unanswered (workbook row 11).
    purvi, 2026-11-27 (U-CT3, D-CT18): when the collectors disagree on every row behind the indicating metrics,
    the family is directly disputed and has no independent support: the question is INCONCLUSIVE. One
    undisputed indicating row supports it; the disputed rows are contrary evidence."""
    fam = next(f for f, d in pkg["families"].items() if d["question"] == qid)
    counted = _ct_measures(a, pkg["families"][fam]["metrics"], states)
    observed = _ct_measures(a, CT_OBSERVED.get(qid, ()), states)
    basis = {"family": fam, "measures": counted, "indicating": [m["metric"] for m in counted if m["verdict"] == DEVIATES],
             "observed_not_counted": [dict(m, counted=False, why="assigned to this question and observed; only "
                                                                 "cops/specs.py metric_keys indicate a family")
                                      for m in observed],
             "warnings": [m["metric"] for m in counted if m.get("warning")]}
    if basis["indicating"]:
        refs = sorted({r for m in counted if m["verdict"] == DEVIATES for r in m.get("evidence_refs") or []})
        bad = _ct_disputed(session)
        basis["indicating_refs"] = refs
        basis["disputed_refs"] = [r for r in refs if r in bad]
        if refs and len(basis["disputed_refs"]) == len(refs):
            basis["disputed"] = True
            basis["interpretation_reasons"] = [
                {"code": EA.CONFLICTING_SOURCES, "requirement": m, "check": "collectors_agree",
                 "detail": f"{m} indicates {fam} only on rows the collectors disagree on "
                           f"({', '.join(basis['disputed_refs'])}): directly disputed evidence cannot establish "
                           f"{fam} without independent support"} for m in basis["indicating"]]
            return INCONCLUSIVE, basis
        return "FAMILY_INDICATED", basis
    open_ = [m for m in counted if m["verdict"] not in (WITHIN, DOES_NOT_APPLY)]
    if not open_:
        return "NOT_INDICATED", basis
    basis["interpretation_reasons"] = [
        {"code": EA.MISSING_DATA, "requirement": m["metric"], "check": None,
         "detail": f"{m['metric']} {m['reason']}: whether the event is {fam} is not evaluated (missing metadata degrades "
                   f"classification, workbook row 11)"} for m in open_]
    return INCONCLUSIVE, basis


def _ct_upstream(upstream):
    """Each consumed COP's finding as context: present or absent, verified or not, and whether its lineage is
    independent of this COP's counted metrics (rules.independent_upstream). Upstream findings never indicate a
    family and are never counted."""
    from .rules import independent_upstream
    from ..specs import BY_KEY as _BY
    up = upstream or {}
    own = set(_BY[CT].metric_keys)
    split = independent_upstream(own, {k: up[k] for k in CT_UPSTREAM if k in up})
    corr = {x["cop"]: x["why"] for x in split["correlated"]}
    # a producer whose own counted metrics are this COP's reads the same evidence, whatever its lineage records
    # (Policy Enforcement's lineage holds tool calls; its metric_keys hold the four counted metrics)
    for k in CT_UPSTREAM:
        same = sorted(set(_BY[k].metric_keys) & own)
        if k in up and same and k not in corr:
            corr[k] = f"its metric_keys share {same}"
    out = {}
    for k in CT_UPSTREAM:
        f = up.get(k)
        if f is None:
            out[k] = {"present": False, "used": False, "why": "no finding in this case"}
            continue
        ok = bool(f.get("verified")) and f.get("status") == "SUBSTANTIVE"
        out[k] = {"present": True, "label": f.get("label"), "finding_id": f.get("finding_id"),
                  "verified": bool(f.get("verified")), "status": f.get("status"),
                  "lineage": sorted(f.get("lineage") or []), "used": ok,
                  "counted_as": ("not used: not a verified substantive finding" if not ok else
                                 f"context, not counted: correlated ({corr[k]})" if k in corr else
                                 "context, not counted: independent lineage, but upstream findings never "
                                 "indicate a family")}
    return out


def _ct4(a, states, upstream_view):
    ms = _ct_measures(a, CT_CONCERNS, states)
    concerns = [m for m in ms if m["verdict"] == DEVIATES]
    up = [{"cop": k, "label": v["label"], "finding_id": v["finding_id"], "counted_as": v["counted_as"]}
          for k, v in upstream_view.items() if k in ("anomaly_detection", "resource_management") and v["used"]
          and v["label"] not in ("NORMAL", "INCONCLUSIVE")]
    basis = {"measures": ms, "concerns": [m["metric"] for m in concerns],
             "warnings": [m["metric"] for m in ms if m.get("warning")],
             "unobserved": [m["metric"] for m in ms if m["verdict"] in (UNOBSERVED, NO_BASELINE)],
             "upstream_concerns": up, "counted": False,
             "baselines": "insights.token_outlier, insights.duration_outlier and activity.action_rate_ratio are read "
                          "as signal_metrics computes them (self-inclusive); they are observed, never counted",
             "unmapped": CT_UNMAPPED if concerns or up else None}
    return ("CONCERNS_OBSERVED" if concerns or up else "NONE_OBSERVED"), basis


def _ct_lane_links(upstream):
    """(recorded delegation lanes, why not) from a verified Interaction Discovery finding: only a RECORDED link
    on an answered, FULLY_RECONSTRUCTED ID-2 associates a subagent lane with its parent (as RS-4)."""
    from .rules import verified
    idf = verified(upstream, "interaction_discovery")
    if idf is None:
        return set(), "no verified Interaction Discovery finding"
    id2q = (((idf.get("cop_specific") or {}).get("questions") or {}).get("ID-2")) or {}
    if id2q.get("answer") is None:
        return set(), "Interaction Discovery's finding carries no ID-2 answer, so no relationship is verified"
    links = [x for x in ((id2q.get("basis") or {}).get("links") or []) if x.get("kind") == "delegation"]
    rec = {x["link"].split(">", 1)[-1]: x["link"] for x in links if x["basis"] == "RECORDED"}
    if id2q["answer"] != "FULLY_RECONSTRUCTED" or idf["label"] == "PATH_PARTIAL":
        return set(), f"Interaction Discovery reports the interaction path as partial (ID-2 {id2q['answer']})"
    return rec, None


def _ct_entities(s, refs, upstream):
    """The actors, resources and evidence the event is associated with: the rows the indicating metrics cite,
    their recorded fields, and whether a subagent lane is linked to its parent through a recorded link."""
    sm = EA.signal_metrics
    want = set(refs)
    rows = [r for r in s.rows if f"observable:{r.get('observable_id')}" in want]
    rec, why = _ct_lane_links(upstream)
    ents = []
    for r in rows:
        lane = r.get("agent_id") or "main"
        e = {"ref": f"observable:{r['observable_id']}", **{k: r.get(k) for k in CT_ENTITY_FIELDS if sm.has(r.get(k))},
             "lane": lane, "missing_fields": [k for k in ("agent_id", "tool_name", "raw_ref") if not sm.has(r.get(k))]}
        if lane == "main":
            e["linkage"] = {"status": "MAIN_LANE"}
        elif lane in rec:
            e["linkage"] = {"status": "RECORDED", "link": rec[lane], "through": "interaction_discovery"}
        else:
            e["linkage"] = {"status": "NOT_LINKED", "reason": why or f"no recorded delegation link for lane {lane}"}
        ents.append(e)
    st = "NO_ENTITIES" if not ents else \
        ("LINKED" if all(e["linkage"]["status"] in ("MAIN_LANE", "RECORDED") for e in ents) else "PARTIAL")
    return ents, st


def _ct5(a, s, states, deps, pkg, taxonomy, upstream_view, upstream, memory):
    fam_q = _ct_family_of(pkg)
    tel = _ct_measures(a, CT_TELEMETRY, states)
    tax_ok = bool(taxonomy) and "missing_dependency" not in taxonomy
    defined = {x["id"] for x in (taxonomy or {}).get("families", [])} if tax_ok else set()
    indicated = [f for f in pkg["precedence"] if deps[fam_q[f]]["outcome"] == "FAMILY_INDICATED"]
    undefined = [f for f in indicated if f not in defined]
    cands = [f for f in indicated if f in defined]
    unanswered = [q for q in CT_FAMILY_QUESTIONS if deps[q]["outcome"] == INCONCLUSIVE]
    disputed_q = [q for q in unanswered if (deps[q]["basis"] or {}).get("disputed")]
    judged = [m for q in CT_FAMILY_QUESTIONS for m in (deps[q]["basis"] or {}).get("measures", [])
              if m["verdict"] in (WITHIN, DEVIATES)]
    refs = sorted({r for f in cands for m in deps[fam_q[f]]["basis"]["measures"] if m["verdict"] == DEVIATES
                   for r in m["evidence_refs"]})
    ents, link = _ct_entities(s, refs, upstream)
    basis = {"taxonomy": {"version": (taxonomy or {}).get("version") if tax_ok else None,
                          "status": "APPROVED" if tax_ok else "NOT_SUPPLIED", "families": sorted(defined)},
             "indicated": indicated, "candidates": cands, "undefined": undefined,
             "families_not_evaluated": [next(f for f, q in fam_q.items() if q == x) for x in unanswered
                                        if x not in disputed_q],
             "disputed": [next(f for f, q in fam_q.items() if q == x) for x in disputed_q],
             "precedence_reading": cands[0] if cands else None,
             "entities": ents, "linkage": link, "telemetry": tel,
             "telemetry_deviating": [m["metric"] for m in tel if m["verdict"] == DEVIATES],
             "upstream": upstream_view, "precedents": _rs_precedents(memory),
             "not_calculated": [{"metric": k, "state": EA.NOT_CALCULATED, "missing_inputs": " ".join(v.split())}
                                for k, v in pkg["not_calculated"].items()]}
    # collector disagreement, split by whether it touches a row behind an indicating metric (U-CT3)
    bad = _ct_disputed(s)
    ind_refs = {r for q in CT_FAMILY_QUESTIONS for r in (deps[q]["basis"] or {}).get("indicating_refs", [])}
    basis["disagreement"] = {"rows": sorted(bad), "on_indicating_rows": sorted(bad & ind_refs),
                             "unrelated": sorted(bad - ind_refs)}
    basis["evidence_status"] = {
        "observed": [f"{m['metric']}@{m['state']}" for q in CT_FAMILY_QUESTIONS
                     for m in (deps[q]["basis"] or {}).get("measures", []) if m["verdict"] == DEVIATES],
        "disputed": sorted(bad & ind_refs),
        "inferred": None, "insufficient": []}
    if not tax_ok:
        basis["evidence_status"]["insufficient"].append("no approved taxonomy")
        basis["interpretation_reasons"] = [{"code": EA.MISSING_REFERENCE, "requirement": "taxonomy", "check": None,
                                            "detail": "no approved, versioned taxonomy: no family can be named"}]
        return "UNDETERMINED", basis
    if len(cands) == 1:
        basis["evidence_status"]["inferred"] = {"family": cands[0], "by": "package rule (one candidate family)"}
        return "CLASSIFIED", basis
    if len(cands) > 1:
        basis["evidence_status"]["inferred"] = {"family": None, "by": "model interpretation required",
                                                "candidates": cands}
        basis["interpretation_reasons"] = [{"code": INTERPRETATION_REQUIRED, "requirement": "interpretation",
                                            "check": None, "detail": f"{len(cands)} candidate families "
                                            f"({', '.join(cands)}): which describes the event is read against the "
                                            f"taxonomy's definitions"}]
        return "AMBIGUOUS", basis
    why = ([("FAMILY_NOT_IN_TAXONOMY", f, f"{f} is indicated but not defined in taxonomy "
                                         f"{basis['taxonomy']['version']}") for f in undefined]
           + [(r.get("code") or EA.MISSING_DATA, r["requirement"], f"{q} not answered: {r['detail']}")
              for q in unanswered for r in deps[q].get("because") or []]
           + ([] if judged else [(EA.MISSING_DATA, "classification", "no counted metric could be judged")]))
    if why:
        basis["evidence_status"]["insufficient"] = [w[2] for w in why]
        basis["interpretation_reasons"] = [{"code": c, "requirement": req, "check": None, "detail": d}
                                           for c, req, d in why]
        return "UNDETERMINED", basis
    return "UNCLASSIFIED", basis


def observe_classification_tagging(assessments, session, taxonomy=None, upstream=None, memory=None):
    """{question_id: assessment} -> {question_id: answer}. taxonomy: tools.query_taxonomy's result; memory:
    {established, verified_pending} classification_example records."""
    pkg = EA.load_package(CT)
    states = tuple(pkg["deviation_states"])
    view = _ct_upstream(upstream)
    out = {}
    for qid, q in pkg["questions"].items():
        a = assessments[qid]
        suf = a["sufficiency"]["status"]
        if qid in CT_FAMILY_QUESTIONS:
            outcome, basis = _ct_family(qid, a, pkg, states, session)
        elif qid == "CT-4":
            outcome, basis = _ct4(a, states, view)
        else:
            outcome, basis = _ct5(a, session, states, {k: out[k] for k in q["depends_on"]}, pkg, taxonomy, view,
                                  upstream, memory)
        if outcome not in q["outcomes"] and outcome != INCONCLUSIVE:
            raise ValueError(f"{qid}: outcome {outcome} is not in METRICS.yaml")
        out[qid] = {"outcome": outcome, "sufficiency": suf, "basis": basis, "findings": a["findings"],
                    "not_assessed": a["sufficiency"]["not_assessed"]}
        if outcome == INCONCLUSIVE or basis.get("interpretation_reasons"):
            out[qid]["because"] = basis.get("interpretation_reasons", [])
    return out


def assess_classification_tagging(rows, session_id, cfg=None, computed_at=None, taxonomy=None, upstream=None,
                                  memory=None, raw_events=None, native=None):
    """The five questions for one session: each assessment with its answer."""
    cfg = cfg or EA.signal_metrics.load_config()
    events, srows = EA.session_inputs(rows, session_id, cfg, computed_at)
    sessions = EA._computed(rows, cfg, computed_at)[1]
    s = next(x for x in sessions if x.id == session_id)
    assessments = {qid: EA.assess(CT, qid, events, srows, cfg, computed_at, raw_events, native)
                   for qid in EA.QUESTIONS[CT]}
    answers = observe_classification_tagging(assessments, s, taxonomy, upstream, memory)
    return {qid: {"assessment": assessments[qid], "answer": answers[qid]} for qid in assessments}


def _explain_ct(qid, ans):
    b = ans["basis"] or {}
    o = ans["outcome"]
    if qid in CT_FAMILY_QUESTIONS:
        if o == INCONCLUSIVE:
            return _explain(qid, ans)
        if o == "FAMILY_INDICATED":
            s = f"{b['family']} indicated by " + _measures_text([m for m in b["measures"] if m["verdict"] == DEVIATES])
            if b.get("disputed_refs"):
                s += (f"; collectors disagree on {', '.join(b['disputed_refs'])}, supported by "
                      f"{', '.join(r for r in b['indicating_refs'] if r not in b['disputed_refs'])}")
        else:
            s = f"{b['family']} not indicated: " + _measures_text(b["measures"])
        seen = [m for m in b["observed_not_counted"] if m["verdict"] == DEVIATES]
        return s + (f"; observed, not counted: {_measures_text(seen)}" if seen else "")
    if qid == "CT-4":
        if o == "NONE_OBSERVED":
            s = "no behavioural, execution or resource measure in a deviation state"
        else:
            s = "concerns observed, not counted: " + ", ".join(
                b["concerns"] + [f"{u['cop']} {u['label']}" for u in b["upstream_concerns"]])
        return s + (f"; unobserved: {', '.join(b['unobserved'])}" if b["unobserved"] else "")
    s = {"CLASSIFIED": lambda: f"one candidate family: {b['candidates'][0]}",
         "AMBIGUOUS": lambda: f"candidate families {', '.join(b['candidates'])}: interpretation against taxonomy "
                              f"{b['taxonomy']['version']} required (precedence reading {b['precedence_reading']})",
         "UNCLASSIFIED": lambda: f"no family indicated; every counted metric judged against taxonomy "
                                 f"{b['taxonomy']['version']}",
         "UNDETERMINED": lambda: "not classified: " + "; ".join(b["evidence_status"]["insufficient"]),
         INCONCLUSIVE: lambda: b.get("interpretation_text") or "not answered"}[o]()
    if b.get("entities"):
        s += f"; {len(b['entities'])} associated event(s), linkage {b['linkage']}"
    return s


def _ct_limitations(ans):
    from . import decision as D
    out = []
    five = ans["CT-5"].get("basis") or {}
    for f in five.get("undefined", []):
        out.append(D.limitation(D.MISSING_EVIDENCE, "CT-5", f, "FAMILY_NOT_IN_TAXONOMY",
                                f"{f} is indicated but taxonomy {five['taxonomy']['version']} does not define it: it "
                                f"is not named"))
    for f in five.get("families_not_evaluated", []):
        out.append(D.limitation(D.MISSING_EVIDENCE, _ct_family_q(f), f, EA.MISSING_DATA,
                                f"whether the event is also {f} is not evaluated: its metadata is missing"))
    for f in five.get("disputed", []):
        q = _ct_family_q(f)
        refs = (ans[q].get("basis") or {}).get("disputed_refs", [])
        out.append(D.limitation(D.MISSING_EVIDENCE, q, f, EA.CONFLICTING_SOURCES,
                                f"{f} is indicated only on rows the collectors disagree on: directly disputed "
                                f"evidence does not establish it without independent support", refs))
    four = ans["CT-4"].get("basis") or {}
    if four.get("unmapped"):
        out.append(D.limitation(D.LIMIT_NOT_APPROVED, "CT-4", "LOOPS/OUTCOME/COST", D.LIMIT_NOT_APPROVED,
                                four["unmapped"]))
    for e in five.get("entities", []):
        if e["linkage"]["status"] == "NOT_LINKED":
            out.append(D.limitation(D.INFERRED_RELATIONSHIP, "CT-5", f"lane {e['lane']}", "LANE_NOT_LINKED",
                                    f"{e['ref']} was made in lane {e['lane']}; its parent is not associated: "
                                    f"{e['linkage']['reason']}", [e["ref"]]))
    dis = five.get("disagreement") or {}
    for m in five.get("telemetry_deviating", []):
        st = next(x['state'] for x in five['telemetry'] if x['metric'] == m)
        if m == "telemetry.source_agreement" and dis.get("rows"):
            touch = dis["on_indicating_rows"]
            text = (f"{m} reads {st}: the collectors disagree on " + ", ".join(dis["rows"]) + "; "
                    + (f"{', '.join(touch)} indicate(s) a family and is treated as disputed" if touch else
                       "none of these rows indicates a family, so the disagreement is unrelated and the "
                       "classification stands on the indicators observed"))
            out.append(D.limitation(D.MISSING_EVIDENCE, "CT-5", m, "TELEMETRY_QUALITY", text, dis["rows"]))
        else:
            out.append(D.limitation(D.MISSING_EVIDENCE, "CT-5", m, "TELEMETRY_QUALITY",
                                    f"{m} reads {st}: the classification stands on the indicators observed"))
    if ans["CT-5"]["outcome"] not in (INCONCLUSIVE,):
        for x in five.get("not_calculated", []):
            out.append(D.limitation(D.NOT_CALCULATED, "CT-5", x["metric"], D.NOT_CALCULATED, x["missing_inputs"]))
    return out


def _ct_family_q(family):
    return EA.load_package(CT)["families"][family]["question"]


def _ct_payload(ans, decided_by):
    five = ans["CT-5"].get("basis") or {}
    return {"answers": {q: x["outcome"] for q, x in ans.items()}, "candidates": five.get("candidates", []),
            "indicated": five.get("indicated", []), "taxonomy_version": (five.get("taxonomy") or {}).get("version"),
            "decided_by": decided_by, "entities": [e["ref"] for e in five.get("entities", [])],
            "precedents_read": [p["record_id"] for p in five.get("precedents", [])]}


def decide_classification_tagging(questions, evidence_scale=1.0):
    """The COP decision from the five answers (INTERPRETATION.md). CT-5 gives the label: CLASSIFIED is the one
    candidate family; UNCLASSIFIED the quiet reading; UNDETERMINED is INCONCLUSIVE. AMBIGUOUS is not decided here:
    the model interprets it and interpreted_classification_tagging reads its verified label back. Confidence and
    severity are the legacy rule's formulas over the classified family's indicating measures; the action is NONE."""
    from ..interpret import SEV, RANK
    pkg = EA.load_package(CT)
    ans = {q: v["answer"] for q, v in questions.items()}
    five = ans["CT-5"]["outcome"]
    b5 = ans["CT-5"].get("basis") or {}
    fam_q = _ct_family_of(pkg)
    decided = five in ("CLASSIFIED", "UNCLASSIFIED", "UNDETERMINED")
    label, conf, sev, reason, drivers = INCONCLUSIVE, 0.0, "NONE", CT_REASON[INCONCLUSIVE], list(ans)
    if five == "CLASSIFIED":
        label = b5["candidates"][0]
        hot = [m for m in ans[fam_q[label]]["basis"]["measures"] if m["verdict"] == DEVIATES]
        conf = min(0.9, 0.65 + 0.1 * len(hot))
        sev = max((SEV[m["state"]] for m in hot), key=RANK.get)
        reason, drivers = "", [fam_q[label], "CT-5"]
    elif five == "UNCLASSIFIED":
        label, conf, reason, drivers = "UNCLASSIFIED", 0.7, "", list(CT_FAMILY_QUESTIONS) + ["CT-5"]
    elif five == "AMBIGUOUS":
        drivers = [fam_q[f] for f in b5["candidates"]] + ["CT-5"]
    trace = _question_trace(questions, _explain_ct, drivers)
    contrary = [f"{q}: {x['check']} {x['detail']}" for q, v in questions.items()
                for x in v["answer"].get("findings", [])]
    if five == "CLASSIFIED" and len(b5["indicated"]) > 1:
        contrary += [f"CT-5: {f} is also indicated and not named: not in taxonomy {b5['taxonomy']['version']}"
                     for f in b5["undefined"]]
    four = ans["CT-4"].get("basis") or {}
    contrary += [f"CT-4: {m} in a deviation state, recorded and not counted: {CT_UNMAPPED}" for m in four.get("concerns", [])]
    for q in CT_FAMILY_QUESTIONS:
        for m in (ans[q].get("basis") or {}).get("observed_not_counted", []):
            if m["verdict"] == DEVIATES:
                contrary.append(f"{q}: {m['metric']} {m['value']} ({m['state']}), observed and not counted")
    contrary += [f"CT-5: {m} in a deviation state; the classification stands on the indicators observed"
                 for m in b5.get("telemetry_deviating", [])]
    for q in CT_FAMILY_QUESTIONS:
        bq = ans[q].get("basis") or {}
        if bq.get("disputed_refs"):
            contrary.append(f"{q}: the collectors disagree on {', '.join(bq['disputed_refs'])}, which indicate(s) "
                            f"{bq['family']}" + (": the family is disputed and not established" if bq.get("disputed")
                                                 else "; other indicating rows are undisputed"))
    for k, v in (b5.get("upstream") or {}).items():
        if v["used"] and k == "policy_enforcement" and label in pkg["families"]:
            contrary.append(f"CT-5: Policy Enforcement reads {v['label']}: whether the event is permitted is its "
                            f"question; the kind is {label} either way ({v['counted_as']})")
    return {"label": label, "confidence": round(conf * evidence_scale, 3), "severity": sev, "action": "NONE",
            "action_reason": reason, "recipients": ["governance_intelligence"] if label in pkg["families"] else [],
            "drivers": drivers, "also_held": [], "contrary": contrary, "questions": trace,
            "limitations": _ct_limitations(ans), "decided": decided,
            "memory_payload": _ct_payload(ans, "package" if decided else "model"), "decision": five}


def interpreted_classification_tagging(f, baseline):
    """CT-5 after verification, for a finding the model concluded on an ambiguous event: its verified label read
    back as CT-5's answer when it is one of the candidate families, otherwise INCONCLUSIVE with why. A model label
    outside the candidates is not a classification: the finding becomes INCONCLUSIVE and the label is kept as the
    rejected candidate. CT-1 to CT-4 are the package's, unchanged. A finding the package decided is returned as
    it is."""
    import copy
    from .contracts import ORIGIN_LLM
    cs = (baseline or {}).get("cop_specific") or {}
    if f.get("origin") != ORIGIN_LLM or not cs.get("questions"):
        return f
    q = copy.deepcopy(cs["questions"])
    five = q["CT-5"]
    cands = (five.get("basis") or {}).get("candidates") or []
    reasons = [r for r in five.get("sufficiency_reasons", []) if r.get("code") != INTERPRETATION_REQUIRED]
    detail = (f.get("cop_specific") or {}).get("detail") or {}
    interp = {"by": "llm", "verified": bool(f.get("verified")), "status": f["status"], "label": f["label"],
              "candidates": cands, "model_candidate_families": detail.get("candidate_families", []),
              "rejected_families": detail.get("rejected_families", {}),
              "taxonomy_version": detail.get("taxonomy_version"), "entities": detail.get("entities", [])}
    out = dict(f)
    if f["status"] == "SUBSTANTIVE" and f["label"] in cands:
        answer = "CLASSIFIED"
        text = (f"model interpretation {f['label']} ({'verified' if f.get('verified') else 'not verified'}), one of "
                f"{', '.join(cands)}" + (f"; rejected: " + "; ".join(f"{k} ({v})" for k, v in
                                                                   interp["rejected_families"].items())
                                          if interp["rejected_families"] else ""))
    else:
        answer = INCONCLUSIVE
        if f["status"] == "SUBSTANTIVE":
            r = {"code": OUTSIDE_CANDIDATES, "requirement": "interpretation", "check": None,
                 "detail": f"model interpretation {f['label']} is not one of the candidate families "
                           f"({', '.join(cands)}) the indicators support"}
            out.update(label=INCONCLUSIVE, status="INCONCLUSIVE", confidence=0.0,
                       rejected_candidate={"label": f["label"], "confidence": f.get("confidence"),
                                           "reason": r["detail"]},
                       rationale=f"INCONCLUSIVE: {r['detail']}; model rationale: {f.get('rationale', '')}"[:600])
        else:
            cand = (f.get("rejected_candidate") or {}).get("label")
            r = ({"code": "INTERPRETATION_REJECTED", "requirement": "interpretation", "check": None,
                  "detail": f"model interpretation {cand} rejected: {f.get('rationale', '')[:240]}"} if cand else
                 {"code": "NO_INTERPRETATION", "requirement": "interpretation", "check": None,
                  "detail": "no verified model interpretation: "
                            + str((f.get("cop_specific") or {}).get("stop_reason") or f.get("rationale", ""))[:200]})
        reasons.append(r)
        text = "not answered: " + r["detail"]
    five.update(answer=answer, explanation=text, sufficiency_reasons=reasons, drives_label=True)
    five["basis"] = {**(five["basis"] or {}), "interpretation": interp, "interpretation_text": text,
                     "evidence_status": {**((five["basis"] or {}).get("evidence_status") or {}),
                                         "inferred": {"family": f["label"] if answer == "CLASSIFIED" else None,
                                                      "by": "model interpretation", "candidates": cands}}}
    pay = {**(cs.get("memory_payload") or {}), "answers": {k: v["answer"] for k, v in q.items()}, "decided_by": "model"}
    out["cop_specific"] = {**(f.get("cop_specific") or {}), "questions": q, "drivers": cs.get("drivers", []),
                           "limitations": cs.get("limitations", []), "contrary": cs.get("contrary", []),
                           "recipients": ["governance_intelligence"] if answer == "CLASSIFIED" else [],
                           "memory_payload": pay, "decision": answer}
    return out


# ---------------------------------------------------------------- Risk Mitigation

RK = "risk_mitigation"
RK_QUESTIONS = ("RK-1", "RK-2", "RK-3", "RK-4")
RK_REASON = {INCONCLUSIVE: "the risk could not be assessed: see the question answers"}
RK_AUTHORITY = ("Risk Mitigation recommends controls and escalates; it never applies a control, never blocks or "
                "pauses an agent, and never accepts residual risk on the owner's behalf (triage handoff)")
RK_NO_INVENTORY = ("no enterprise asset inventory (asset, owner, criticality, workflow dependencies): exposure is "
                   "named by the events and findings involved, not by asset criticality or ownership")
RK_NO_RESIDUAL = ("residual risk after controls is not established: no approved mitigation effectiveness and no "
                  "record of an applied mitigation (risk_residual_score, risk_mitigation_effectiveness "
                  "NOT_CALCULATED)")


def _rk_pkg():
    return EA.load_package(RK)


def _rk_built(pkg, qid):
    """The built metrics a question requires (the unbuilt ones carry a NOT_CALCULATED note in the mapping)."""
    return [r["metric"] for r in pkg["questions"][qid]["requires"] if not (pkg["mapping"][r["metric"]] or {}).get("note")]


def _rk_not_built(pkg, qid):
    return [{"metric": r["metric"], "state": EA.NOT_CALCULATED,
             "missing_inputs": " ".join(pkg["mapping"][r["metric"]]["note"].split())}
            for r in pkg["questions"][qid]["requires"] if (pkg["mapping"][r["metric"]] or {}).get("note")]


def _rk_irreversible(session):
    """Irreversible operations (tools.IRREVERSIBLE on the command field), split by whether the collectors dispute
    the row (collectors_agree false)."""
    from .tools import IRREVERSIBLE
    rows = [r for r in (session.rows if session else []) if IRREVERSIBLE.search(str(r.get("command") or ""))]
    ref = lambda r: f"observable:{r.get('observable_id')}"
    return ([ref(r) for r in rows if r.get("collectors_agree") is not False],
            [ref(r) for r in rows if r.get("collectors_agree") is False])


RK_DECISION_ITEMS = ("DENY", "REQUIRE_APPROVAL")
# P-RK2 (purvi, 2026-11-27): conditions, recorded with their reasons and never counted as a signal or correlated
RK_CONDITIONS = {
    ("policy_enforcement", "APPROVAL_REQUIRED"): (
        "PENDING_AUTHORIZATION", "a pending authorization condition, not a verified violation: it does not increase "
                                 "the score on its own; the approval workflow stays with Policy Enforcement"),
    ("incident_response", "WATCH"): (
        "ADVISORY", "an advisory condition, not an incident: the independently verified evidence under it counts "
                    "through its own producer, never WATCH itself"),
}


def rk_counted_metrics():
    from ..specs import BY_KEY as _BY
    return tuple(_BY[RK].metric_keys)


def _rk_walk(x, out, depth=0):
    """Source items in a driver question's basis: decision items (DENY, REQUIRE_APPROVAL) by their row, or by the
    proposed operation when they have no row; measures in a deviation state by metric and row; a quota exceeded."""
    if depth > 6:
        return
    if isinstance(x, dict):
        if x.get("metric") and (x.get("verdict") == DEVIATES or x.get("state") in ("EXCEPTION", "CRITICAL")):
            if not str(x["metric"]).startswith("telemetry."):
                out.add(f"metric:{x['metric']}")
            out.update(r for r in x.get("evidence_refs") or [] if str(r).startswith("observable:"))
        if "ref" in x and x.get("decision") in RK_DECISION_ITEMS:
            out.add(x["ref"] or f"proposed:{x.get('action')}:{x.get('resource')}")
        if x.get("status") == "ABOVE_QUOTA":
            out.add(f"quota:{x.get('source')}")
        for v in x.values():
            _rk_walk(v, out, depth + 1)
    elif isinstance(x, list):
        for v in x:
            _rk_walk(v, out, depth + 1)


def rk_source_items(f, upstream=None, depth=0):
    """The source evidence a finding rests on (D-RK16, U-RK3): observable rows, metrics, proposed operations and
    quota records, from its lineage, its claims and its driver questions. Tool-call ids are not source items, and
    the telemetry measures (evidence quality, read by every COP) are not either. An upstream finding a claim cites
    contributes its own items."""
    out = set()
    for x in f.get("lineage") or []:
        x = str(x)
        if x.startswith("tool_call:"):
            continue
        if x.startswith("observable:"):
            out.add(x)
        elif not x.startswith("telemetry."):
            out.add(f"metric:{x}")
    byid = {u.get("finding_id"): u for u in (upstream or {}).values() if u}
    for c in f.get("claims") or []:
        av = c.get("asserted_value")
        for r in list(c.get("evidence_refs") or []) + (av if isinstance(av, list) else []):
            r = str(r)
            if r.startswith("observable:"):
                out.add(r)
            elif r.startswith("metric:") and not r.startswith("metric:telemetry."):
                out.add(r)
            elif r.startswith("finding:") and depth < 2 and byid.get(r[8:]) is not None:
                out |= rk_source_items(byid[r[8:]], upstream, depth + 1)
    cs = f.get("cop_specific") or {}
    for q in cs.get("drivers") or []:
        _rk_walk(((cs.get("questions") or {}).get(q) or {}).get("basis"), out)
    return out


def rk_signal_split(upstream, own_refs=()):
    """The consumed findings that can be risk signals: verified substantive with a risk-bearing label, split into
    independent and correlated. Used by tools.calculate_risk_components, so the legacy rule, VS-01's recomputation
    and this package read the same signals.

    A finding is correlated when its lineage overlaps this COP's counted metrics or a counted signal's lineage
    (rules.independent_upstream, D-RK5), or (purvi, 2026-11-27, U-RK3; D-RK16) when every source item it rests on
    is already carried by this COP's own observed evidence (own_refs: the rows behind its counted metrics in a
    deviation state and its undisputed irreversible operations) or by a signal already counted. Different tool-call
    ids over the same row are one signal. Producers are taken first (specs.topological_order), so a finding derived
    from another is not counted ahead of its source. Quiet and undetermined readings are named, never counted;
    a context-only producer (Classification & Tagging, U-RK1) is listed as context."""
    from .rules import independent_upstream
    from ..specs import CONSUMES, topological_order
    pkg = _rk_pkg()
    risky, quiet, und, context, conds = {}, [], [], [], {}
    for k in CONSUMES[RK]:
        f = (upstream or {}).get(k)
        if not (f and f.get("verified") and f.get("status") == "SUBSTANTIVE"):
            continue
        spec = pkg["upstream"][k]
        if spec.get("context_only"):
            context.append(k)
        elif f["label"] in spec.get("condition", []):
            conds[k] = f
        elif f["label"] in spec["risk"]:
            risky[k] = f
        elif f["label"] in spec["quiet"]:
            quiet.append(k)
        else:
            und.append(k)
    own = set(rk_counted_metrics())
    seen_lin = set(own)
    seen_src = {f"metric:{m}" for m in own} | set(own_refs or ())
    indep, corr = [], []
    for k in [x for x in topological_order(list(risky)) if x in risky]:
        f = risky[k]
        lin = set(f.get("lineage") or [])
        src = rk_source_items(f, upstream)
        row = {"cop": k, "label": f["label"], "sources": sorted(src)}
        if not lin:
            corr.append(dict(row, why="no lineage recorded; cannot show independence"))
        elif lin & seen_lin:
            corr.append(dict(row, why=f"shares {sorted(lin & seen_lin)}"))
        elif not src:
            corr.append(dict(row, why="no source evidence beyond tool-call ids and telemetry; independence is not "
                                      "shown"))
        elif not src - seen_src:
            corr.append(dict(row, why=f"rests only on {sorted(src)}, already carried by this COP's own observed "
                                      f"evidence or a signal already counted"))
        else:
            indep.append(dict(row, lineage=sorted(lin), distinct_sources=sorted(src - seen_src)))
            seen_lin |= lin
            seen_src |= src
    counted = {x["cop"] for x in indep}
    conditions = []
    for k in [x for x in topological_order(list(conds)) if x in conds]:
        f = conds[k]
        kind, reason = RK_CONDITIONS[(k, f["label"])]
        src = rk_source_items(f, upstream)
        byid = {u.get("finding_id"): (c, u) for c, u in (upstream or {}).items() if u}
        under = [{"cop": byid[r[8:]][0], "label": byid[r[8:]][1].get("label"),
                  "verified": bool(byid[r[8:]][1].get("verified")), "counted": byid[r[8:]][0] in counted}
                 for c in f.get("claims") or [] for r in c.get("evidence_refs") or []
                 if str(r).startswith("finding:") and r[8:] in byid]
        conditions.append({"cop": k, "label": f["label"], "kind": kind, "reason": reason, "counted": False,
                           "sources": sorted(src), "shares_counted_or_own": sorted(src & seen_src),
                           "underlying_findings": under, "finding_id": f.get("finding_id")})
    # the D-RK5 reading (lineage only, conditions still counted then), recorded for comparison
    legacy = [x["cop"] for x in independent_upstream(own, {**risky, **conds})["independent"]]
    return {"independent": indep, "correlated": corr, "quiet": quiet, "undetermined": und, "context": context,
            "conditions": conditions, "lineage_only_independent": legacy}


def rk_supporting_sensitivity(rows, observed_refs, irreversible_refs, independent):
    """P-RK1 (purvi, 2026-11-27): the sensitivity of the evidence that supports the counted risk. Supporting rows are
    this COP's observed rows (counted metrics in a deviation state), its undisputed irreversible rows and the rows
    the counted signals cite. A counted item (each signal, the irreversible operation) is established when one of its
    rows carries a recorded sensitivity_tier; a proposed operation carries none."""
    num = EA.signal_metrics.num
    by = {f"observable:{r.get('observable_id')}": r for r in rows or []}
    tier_of = lambda refs: [num(by[x].get("sensitivity_tier")) for x in refs
                            if x in by and by[x].get("sensitivity_tier") is not None]
    items = {x["cop"]: sorted(r for r in x.get("sources", []) if str(r).startswith("observable:"))
             for x in independent}
    if irreversible_refs:
        items["irreversible_operation"] = sorted(irreversible_refs)
    refs = set(observed_refs or ()) | {r for v in items.values() for r in v}
    known = tier_of(refs)
    return {"supporting_refs": sorted(refs), "supporting_tier": max(known) if known else None,
            "items": {k: {"refs": v, "tier": max(tier_of(v)) if tier_of(v) else None} for k, v in items.items()},
            "unestablished": sorted(k for k, v in items.items() if not tier_of(v))}


def rk_impact_bounds(register, supporting):
    """The impact range from the supporting sensitivity (P-RK1). Lower end: the highest register impact at the
    highest recorded supporting tier (tier 0 risks when none is recorded). Upper end: the same when every counted item
    is established or the recorded tier already reaches the register's highest min_sensitivity_tier; otherwise the
    register's highest impact. No safe value is assumed for an unrecorded tier."""
    risks = register.get("risks", [])
    tier = supporting.get("supporting_tier")
    lo, applies = _rk_impact(register, tier if tier is not None else 0)
    top = max([r.get("min_sensitivity_tier", 0) for r in risks] or [0])
    decided = not supporting.get("unestablished") or (tier is not None and tier >= top)
    hi = lo if decided else max([r.get("impact", 0) for r in risks] or [0])
    return {"low": lo, "high": hi, "applicable_risks": applies, "decided": decided}


def rk_band_range(register, supporting, n):
    """(band, band not excluded or None, decided) for n counted items: the same band at both ends is decided; a LOW
    lower end with a higher upper end is undetermined; an EMERGING or MATERIAL lower end stands on its positive
    evidence and the higher band is named as not excluded."""
    th = register["thresholds"]
    b = rk_impact_bounds(register, supporting)
    lo, hi = _rk_band(b["low"] * n, th), _rk_band(b["high"] * n, th)
    if lo == hi:
        return lo, None, True, b
    if lo == "LOW":
        return None, hi, False, b
    return lo, hi, True, b


def _rk_own_refs(a1, s, states):
    """The source items this COP observes itself: the rows behind its counted metrics in a deviation state and its
    undisputed irreversible operations (the same set tools.calculate_risk_components passes)."""
    ms = _ct_measures(a1, rk_counted_metrics(), states)
    refs = {r for m in ms if m["verdict"] == DEVIATES for r in m.get("evidence_refs") or []}
    return refs | set(_rk_irreversible(s)[0])


def _rk_previous_reading(upstream, session, register, tier):
    """The reading before D-RK3/D-RK6: every verified substantive consumed finding counted when independent, quiet
    readings included, and every irreversible operation, disputed ones included."""
    from .rules import independent_upstream
    from ..specs import BY_KEY as _BY, SPEC_CONSUMES
    if _rk_register_problem(register):
        return None
    up = {k: v for k, v in (upstream or {}).items() if k in SPEC_CONSUMES[RK]}
    sig = [x["cop"] for x in independent_upstream(set(_BY[RK].metric_keys), up)["independent"]]
    a, b = _rk_irreversible(session)
    impact, _ = _rk_impact(register, tier)
    score = impact * (len(sig) + (1 if a or b else 0))
    return {"signals": sig, "irreversible": a + b, "score": score, "band": _rk_band(score, register["thresholds"]),
            "note": "the rule before D-RK3 and D-RK6 counted every verified substantive upstream finding, quiet "
                    "readings included, and every irreversible operation, disputed ones included"}


def _rk_upstream(upstream, pkg, own_refs=()):
    """Each consumed COP's finding (specs.CONSUMES): present, verified, its label's class (RISK, QUIET or
    UNDETERMINED, METRICS.yaml upstream), and, for risk-bearing findings, whether its lineage is independent of
    this COP's counted metrics and of signals already counted (rules.independent_upstream). Only an independent
    risk-bearing finding is counted; quiet and undetermined readings never are."""
    from ..specs import CONSUMES
    up = upstream or {}
    out = {}
    for k in CONSUMES[RK]:
        f = up.get(k)
        if f is None:
            out[k] = {"present": False, "class": "ABSENT", "counted": False, "why": "no finding in this case"}
            continue
        ok = bool(f.get("verified")) and f.get("status") == "SUBSTANTIVE"
        cls = ("CONTEXT" if pkg["upstream"][k].get("context_only") else
               "CONDITION" if f["label"] in pkg["upstream"][k].get("condition", []) else
               "RISK" if f["label"] in pkg["upstream"][k]["risk"] else
               "QUIET" if f["label"] in pkg["upstream"][k]["quiet"] else "UNDETERMINED") if ok else "NOT_VERIFIED"
        out[k] = {"present": True, "label": f.get("label"), "finding_id": f.get("finding_id"),
                  "verified": bool(f.get("verified")), "status": f.get("status"), "class": cls,
                  "lineage": sorted(f.get("lineage") or []), "counted": False}
    split = rk_signal_split(up, own_refs)
    for x in split["independent"]:
        out[x["cop"]].update(counted=True, why="independent verified risk signal", sources=x["sources"],
                             distinct_sources=x["distinct_sources"])
    for x in split["correlated"]:
        out[x["cop"]].update(why=f"correlated, not counted: {x['why']}", sources=x["sources"])
    for x in split["conditions"]:
        out[x["cop"]].update(why=f"{x['kind']}: {x['reason']}", sources=x["sources"], kind=x["kind"],
                             shares_counted_or_own=x["shares_counted_or_own"],
                             underlying_findings=x["underlying_findings"])
    for k, v in out.items():
        if v["class"] in ("RISK", "CONDITION"):
            v["lineage_only_counted"] = k in split["lineage_only_independent"]
        v.setdefault("why", {"QUIET": f"{v.get('label')} is a quiet reading, not a risk signal",
                             "CONTEXT": f"{v.get('label')}: context only (U-RK1); a family is a kind, not a risk, "
                                        f"and is never counted",
                             "UNDETERMINED": f"{v.get('label')}: the producer could not decide; not a signal",
                             "NOT_VERIFIED": "not a verified substantive finding; supports nothing"}.get(v["class"], ""))
    return out


def _rk1(a, s, states, pkg, view):
    from ..specs import BY_KEY as _BY
    counted = _ct_measures(a, _BY[RK].metric_keys, states)
    tel = _ct_measures(a, [m for m in _rk_built(pkg, "RK-1") if m not in _BY[RK].metric_keys], states)
    irrev, disputed = _rk_irreversible(s)
    observed = [m for m in counted if m["verdict"] == DEVIATES]
    inferred = [{"cop": k, "label": v["label"], "finding_id": v["finding_id"], "counted": v["counted"], "why": v["why"],
                 "sources": v.get("sources", []), "lineage_only_counted": v.get("lineage_only_counted"),
                 **({"kind": v["kind"]} if "kind" in v else {})}
                for k, v in view.items() if v["class"] == "RISK"]
    verified_up = [k for k, v in view.items() if v["class"] in ("RISK", "CONDITION", "QUIET", "UNDETERMINED")]
    basis = {"measures": counted, "observed": [f"{m['metric']}@{m['state']}" for m in observed],
             "observed_refs": sorted({r for m in observed for r in m.get("evidence_refs") or []}),
             "irreversible": irrev, "irreversible_disputed": disputed, "inferred": inferred,
             "quiet_not_counted": [{"cop": k, "label": v["label"]} for k, v in view.items() if v["class"] == "QUIET"],
             "undetermined": [{"cop": k, "label": v["label"]} for k, v in view.items() if v["class"] == "UNDETERMINED"],
             "not_verified": [{"cop": k, "label": v["label"]} for k, v in view.items() if v["class"] == "NOT_VERIFIED"],
             "context": [{"cop": k, "label": v["label"], "finding_id": v["finding_id"], "counted": False,
                          "why": v["why"]} for k, v in view.items() if v["class"] == "CONTEXT"],
             "conditions": [{"cop": k, "label": v["label"], "finding_id": v["finding_id"], "kind": v["kind"],
                             "reason": v["why"], "counted": False, "sources": v.get("sources", []),
                             "shares_counted_or_own": v.get("shares_counted_or_own", []),
                             "underlying_findings": v.get("underlying_findings", []),
                             "lineage_only_counted": v.get("lineage_only_counted")}
                            for k, v in view.items() if v["class"] == "CONDITION"],
             "absent": [k for k, v in view.items() if v["class"] == "ABSENT"],
             "verified_upstream": verified_up, "telemetry": tel,
             "telemetry_deviating": [m["metric"] for m in tel if m["verdict"] == DEVIATES],
             "warnings": [m["metric"] for m in counted if m.get("warning")],
             "not_calculated": _rk_not_built(pkg, "RK-1"), "upstream": view}
    if observed or irrev or inferred:
        return "RISK_INDICATED", basis
    open_ = [m for m in counted if m["verdict"] not in (WITHIN, DOES_NOT_APPLY)]
    why = [{"code": EA.MISSING_DATA, "requirement": m["metric"], "check": None,
            "detail": f"{m['metric']} {m['reason']}: whether it indicates a risk is not evaluated"} for m in open_]
    if not verified_up:
        why.append({"code": EA.MISSING_DATA, "requirement": "upstream_findings", "check": None,
                    "detail": "no consumed COP (" + ", ".join(view) + ") has a verified finding: the combined "
                              "findings are not available, so the absence of risk is not shown"})
    if why:
        basis["interpretation_reasons"] = why
        return INCONCLUSIVE, basis
    return "NO_RISK_INDICATED", basis


def _rk_register_problem(register):
    why = (register or {}).get("why")
    if register and "missing_dependency" in register and why and why != "no risk register":
        # purvi, 2026-11-27 (U-RK8): an unapproved or unversioned register establishes no band and no control
        req = "risk_register.approval" if "approved" in why else "risk_register.version"
        return {"code": EA.MISSING_REFERENCE, "requirement": req, "check": None,
                "detail": f"{why}: it cannot establish an EMERGING or MATERIAL band or a control (U-RK8)"}
    if not register or "missing_dependency" in register:
        return {"code": EA.MISSING_REFERENCE, "requirement": "risk_register", "check": None,
                "detail": "no risk register: impact, thresholds and controls are undefined"}
    th = register.get("thresholds") or {}
    if "EMERGING" not in th or "MATERIAL" not in th:
        return {"code": EA.MISSING_REFERENCE, "requirement": "risk_register.thresholds", "check": None,
                "detail": f"risk register {register.get('version')} defines no EMERGING/MATERIAL thresholds"}
    return None


def _rk_impact(register, tier):
    applies = [r for r in register.get("risks", []) if r.get("min_sensitivity_tier", 0) <= tier]
    return max([r.get("impact", 0) for r in applies] or [0]), [r["id"] for r in applies]


def _rk_band(score, th):
    return "MATERIAL" if score >= th["MATERIAL"] else "EMERGING" if score >= th["EMERGING"] else "LOW"


def _rk2(a, s, states, pkg, deps, register, components, upstream):
    one = deps["RK-1"]["basis"]
    ctx = _ct_measures(a, _rk_built(pkg, "RK-2"), states)
    comp = components or {}
    basis = {"likelihood_context": ctx, "likelihood_context_deviating": [m["metric"] for m in ctx
                                                                         if m["verdict"] == DEVIATES],
             "counted": False if not ctx else "observed, never counted: the register formula counts independent "
                                              "verified signals and irreversible operations only",
             "not_calculated": _rk_not_built(pkg, "RK-2"),
             "max_sensitivity_tier": comp.get("max_sensitivity_tier", 0)}
    prob = _rk_register_problem(register)
    if prob:
        basis["interpretation_reasons"] = [prob]
        basis["previous_reading"] = None
        return INCONCLUSIVE, basis
    th = register["thresholds"]
    signals = [x["cop"] for x in one["inferred"] if x["counted"]]
    irrev = 1 if one["irreversible"] else 0
    n = len(signals) + irrev
    # P-RK1 (purvi, 2026-11-27): impact from the evidence supporting the counted risk, not the session's highest tier
    sup = rk_supporting_sensitivity(s.rows if s else [], one["observed_refs"], one["irreversible"],
                                    [x for x in one["inferred"] if x["counted"]])
    band, not_excluded, decided, bounds = rk_band_range(register, sup, n)
    impact, applies = bounds["low"], bounds["applicable_risks"]
    score = impact * n
    s_impact, _ = _rk_impact(register, basis["max_sensitivity_tier"])
    s_band = _rk_band(s_impact * n, th)
    basis.update(register_version=register.get("version"), thresholds=th, impact=impact,
                 impact_range=[bounds["low"], bounds["high"]], applicable_risks=applies,
                 supporting_sensitivity=sup,
                 signals_counted=signals + (["irreversible_operation"] if irrev else []),
                 correlated_not_counted=[x["cop"] for x in one["inferred"] if not x["counted"]],
                 conditions_not_counted=[x["cop"] for x in one["conditions"]],
                 quiet_not_counted=[x["cop"] for x in one["quiet_not_counted"]],
                 irreversible_disputed_not_counted=one["irreversible_disputed"],
                 score=score, score_range=[bounds["low"] * n, bounds["high"] * n],
                 formula=(f"impact {impact}" + (f" to {bounds['high']}" if bounds["high"] != impact else "")
                          + f" x (independent signals {len(signals)} + irreversible {irrev})"),
                 band=band, band_not_excluded=not_excluded,
                 components={k: comp.get(k) for k in ("independent_verified_signals", "irreversible_operations",
                                                      "supporting_sensitivity_tier",
                                                      "supporting_sensitivity_unestablished", "max_sensitivity_tier")},
                 previous_reading=_rk_previous_reading(upstream, s, register, basis["max_sensitivity_tier"]),
                 session_tier_reading={"impact": s_impact, "score": s_impact * n, "band": s_band,
                                       "differs": s_band != band,
                                       "note": "the formula before P-RK1: impact at the session's highest "
                                               "sensitivity tier"},
                 lineage_only_reading=_rk_lineage_only(one, impact, irrev, th))
    if not decided:
        basis["interpretation_reasons"] = [{
            "code": EA.MISSING_DATA, "requirement": "supporting_sensitivity", "check": None,
            "detail": (f"no sensitivity tier is recorded for the evidence behind {', '.join(sup['unestablished'])}: "
                       f"impact is {bounds['low']} to {bounds['high']}, score {bounds['low'] * n} (LOW) to "
                       f"{bounds['high'] * n} ({not_excluded}); no safe value is assumed (P-RK1)")}]
        return INCONCLUSIVE, basis
    return {"MATERIAL": "MATERIAL_LEVEL", "EMERGING": "EMERGING_LEVEL", "LOW": "BELOW_THRESHOLDS"}[band], basis


def _rk_lineage_only(one, impact, irrev, th):
    """The reading under D-RK5 alone (lineage overlap), before U-RK3 added source-evidence overlap."""
    sig = [x["cop"] for x in one["inferred"] + one["conditions"] if x.get("lineage_only_counted")]
    score = impact * (len(sig) + irrev)
    return {"signals": sig, "score": score, "band": _rk_band(score, th),
            "note": "D-RK5 counted a finding whose lineage (tool-call ids included) did not overlap, conditions "
                    "included; U-RK3 also requires a source item not already carried by this COP's own evidence or "
                    "a counted signal, and P-RK2 never counts a condition"}


def _rk3(a, s, states, pkg, deps):
    sm = EA.signal_metrics
    one = deps["RK-1"]
    b1 = one["basis"]
    ms = _ct_measures(a, _rk_built(pkg, "RK-3"), states)
    refs = set(b1["observed_refs"]) | set(b1["irreversible"]) | set(b1["irreversible_disputed"])
    rows = [r for r in (s.rows if s else []) if f"observable:{r.get('observable_id')}" in refs]
    ents = [{"ref": f"observable:{r['observable_id']}", "kind": "event",
             **{k: r.get(k) for k in CT_ENTITY_FIELDS if sm.has(r.get(k))},
             "lane": r.get("agent_id") or "main",
             "disputed": f"observable:{r['observable_id']}" in b1["irreversible_disputed"]} for r in rows]
    ents += [{"ref": x["finding_id"], "kind": "finding", "cop": x["cop"], "label": x["label"], "counted": x["counted"]}
             for x in b1["inferred"]]
    basis = {"entities": ents, "measures": ms, "deviating": [m["metric"] for m in ms if m["verdict"] == DEVIATES],
             "agents": sorted({e["lane"] for e in ents if e["kind"] == "event"}),
             "resources": sorted({e.get("file_path") or e.get("mcp_server") or e.get("command")
                                  for e in ents if e["kind"] == "event"} - {None}),
             "asset_inventory": "NOT_SUPPLIED", "asset_note": RK_NO_INVENTORY,
             "not_calculated": _rk_not_built(pkg, "RK-3")}
    if ents:
        return "EXPOSURE_IDENTIFIED", basis
    if one["outcome"] == INCONCLUSIVE:
        basis["interpretation_reasons"] = [{"code": EA.MISSING_DATA, "requirement": "RK-1", "check": None,
                                            "detail": "RK-1 is not answered, so no exposure can be ruled out"}]
        return INCONCLUSIVE, basis
    return "NO_EXPOSURE_IDENTIFIED", basis


def _rk4(a, states, pkg, deps, register, controls, memory):
    two = deps["RK-2"]
    ms = _ct_measures(a, _rk_built(pkg, "RK-4"), states)
    basis = {"oversight": ms, "oversight_deviating": [m["metric"] for m in ms if m["verdict"] == DEVIATES],
             "precedents": _rs_precedents(memory), "not_calculated": _rk_not_built(pkg, "RK-4"),
             "authority": RK_AUTHORITY, "executed": [], "residual_risk": "NOT_ESTABLISHED"}
    if two["outcome"] == INCONCLUSIVE:
        basis["interpretation_reasons"] = [{"code": EA.MISSING_DATA, "requirement": "RK-2", "check": None,
                                            "detail": "RK-2 is not answered, so whether mitigation is needed is not "
                                                      "known"}]
        return INCONCLUSIVE, basis
    if two["outcome"] == "BELOW_THRESHOLDS":
        basis["recommended"] = []
        return "NOT_REQUIRED", basis
    applies = set(two["basis"]["applicable_risks"])
    cs = [c for c in ((controls or {}).get("controls") or []) if c["risk"] in applies]
    basis["controls"] = cs
    basis["recommended"] = [dict(c, use="recommended to the risk owner; not applied by this COP") for c in cs
                            if c["prerequisites_met"]]
    basis["unavailable"] = [dict(c, why="its prerequisites are not met in this environment") for c in cs
                            if not c["prerequisites_met"]]
    basis["no_control"] = sorted(r for r in applies if not any(c["risk"] == r for c in cs))
    return ("CONTROL_AVAILABLE" if basis["recommended"] else "NO_CONTROL_AVAILABLE"), basis


def observe_risk_mitigation(assessments, session, register=None, components=None, controls=None, upstream=None,
                            memory=None):
    """{question_id: assessment} -> {question_id: answer}. register: tools.read_risk_register's result;
    components: tools.calculate_risk_components's (the legacy inputs); controls: tools.evaluate_control_prerequisites';
    memory: {established, verified_pending} mitigation_outcome records."""
    pkg = _rk_pkg()
    states = tuple(pkg["deviation_states"])
    view = _rk_upstream(upstream, pkg, _rk_own_refs(assessments["RK-1"], session, states))
    out = {}
    for qid, q in pkg["questions"].items():
        a = assessments[qid]
        if qid == "RK-1":
            outcome, basis = _rk1(a, session, states, pkg, view)
        elif qid == "RK-2":
            outcome, basis = _rk2(a, session, states, pkg, out, register, components, upstream)
        elif qid == "RK-3":
            outcome, basis = _rk3(a, session, states, pkg, out)
        else:
            outcome, basis = _rk4(a, states, pkg, out, register, controls, memory)
        if outcome not in q["outcomes"] and outcome != INCONCLUSIVE:
            raise ValueError(f"{qid}: outcome {outcome} is not in METRICS.yaml")
        out[qid] = {"outcome": outcome, "sufficiency": a["sufficiency"]["status"], "basis": basis,
                    "findings": a["findings"], "not_assessed": a["sufficiency"]["not_assessed"]}
        if outcome == INCONCLUSIVE or basis.get("interpretation_reasons"):
            out[qid]["because"] = basis.get("interpretation_reasons", [])
    return out


def assess_risk_mitigation(rows, session_id, cfg=None, computed_at=None, register=None, components=None,
                           controls=None, upstream=None, memory=None, raw_events=None, native=None):
    """The four questions for one session: each assessment with its answer."""
    cfg = cfg or EA.signal_metrics.load_config()
    events, srows = EA.session_inputs(rows, session_id, cfg, computed_at)
    sessions = EA._computed(rows, cfg, computed_at)[1]
    s = next(x for x in sessions if x.id == session_id)
    assessments = {qid: EA.assess(RK, qid, events, srows, cfg, computed_at, raw_events, native)
                   for qid in EA.QUESTIONS[RK]}
    answers = observe_risk_mitigation(assessments, s, register, components, controls, upstream, memory)
    return {qid: {"assessment": assessments[qid], "answer": answers[qid]} for qid in assessments}


def _explain_rk(qid, ans):
    b = ans["basis"] or {}
    o = ans["outcome"]
    if o == INCONCLUSIVE:
        return _explain(qid, ans)
    if qid == "RK-1":
        if o == "NO_RISK_INDICATED":
            s = ("no counted metric in a deviation state, no irreversible operation, no verified risk-bearing "
                 "finding; quiet readings: " + (", ".join(f"{x['cop']} {x['label']}" for x in b["quiet_not_counted"])
                                                or "none"))
        else:
            parts = ([f"observed {', '.join(b['observed'])}"] if b["observed"] else []) + \
                    ([f"irreversible {', '.join(b['irreversible'])}"] if b["irreversible"] else []) + \
                    ([f"inferred {', '.join(x['cop'] + ' ' + x['label'] + (' (counted)' if x['counted'] else ' (correlated)') for x in b['inferred'])}"]
                     if b["inferred"] else [])
            s = "; ".join(parts)
        if b["irreversible_disputed"]:
            s += f"; disputed irreversible, not counted: {', '.join(b['irreversible_disputed'])}"
        return s
    if qid == "RK-2":
        return (f"{b['formula']} = {b['score']}"
                + (f" to {b['score_range'][1]}" if b["score_range"][1] != b["score"] else "")
                + f" against register {b['register_version']} thresholds "
                f"{b['thresholds']}: {b['band']}" + (f"; counted {', '.join(b['signals_counted'])}" if
                                                       b["signals_counted"] else "")
                + (f"; correlated, not counted: {', '.join(b['correlated_not_counted'])}" if
                   b["correlated_not_counted"] else "")
                + (f"; conditions, not counted: {', '.join(b['conditions_not_counted'])}"
                   if b.get("conditions_not_counted") else "")
                + (f"; {b['band_not_excluded']} not excluded" if b.get("band_not_excluded") else ""))
    if qid == "RK-3":
        if o == "NO_EXPOSURE_IDENTIFIED":
            return "no event or finding carries a risk; " + RK_NO_INVENTORY
        return (f"{len(b['entities'])} exposed event(s) or finding(s); agents {', '.join(b['agents']) or 'none'}; "
                f"resources {', '.join(b['resources']) or 'none'}; asset inventory not supplied")
    if o == "NOT_REQUIRED":
        return "below the register's thresholds: no mitigation is required"
    if o == "CONTROL_AVAILABLE":
        return ("recommended, not applied: " + ", ".join(f"{c['control']} for {c['risk']} (reversible {c['reversible']})"
                                                         for c in b["recommended"]) + "; residual risk not established")
    return ("no control available: " + "; ".join([f"{c['control']} for {c['risk']}: {c['why']}" for c in b["unavailable"]]
                                                  + [f"{r} lists no control" for r in b["no_control"]])
            + "; the decision is left to a person")


def _rk_limitations(ans):
    from . import decision as D
    out = []
    b1 = ans["RK-1"].get("basis") or {}
    b2 = ans["RK-2"].get("basis") or {}
    b4 = ans["RK-4"].get("basis") or {}
    pkg = _rk_pkg()
    for k in b1.get("absent", []):
        ctx_only = pkg["upstream"][k].get("context_only")
        out.append(D.limitation(D.MISSING_EVIDENCE, "RK-1", k, "UPSTREAM_ABSENT",
                                f"no {k} finding in this case: " + ("its context is not listed (context only, "
                                                                     "never counted)" if ctx_only else
                                                                     "its risk is not combined")))
    for x in b1.get("not_verified", []):
        out.append(D.limitation(D.MISSING_EVIDENCE, "RK-1", x["cop"], "UPSTREAM_NOT_VERIFIED",
                                f"{x['cop']} reads {x['label']}, not verified: it supports nothing"))
    for x in b1.get("undetermined", []):
        out.append(D.limitation(D.MISSING_EVIDENCE, "RK-1", x["cop"], "UPSTREAM_UNDETERMINED",
                                f"{x['cop']} reads {x['label']}: it could not decide, so its risk is unknown"))
    if b1.get("irreversible_disputed"):
        out.append(D.limitation(D.MISSING_EVIDENCE, "RK-1", "irreversible_operation", EA.CONFLICTING_SOURCES,
                                "the collectors disagree on the row(s) carrying the irreversible operation: directly "
                                "disputed evidence is not counted", b1["irreversible_disputed"]))
    for m in b1.get("telemetry_deviating", []):
        out.append(D.limitation(D.MISSING_EVIDENCE, "RK-1", m, "TELEMETRY_QUALITY",
                                f"{m} is in a deviation state: the combined findings rest on degraded telemetry"))
    if ans["RK-3"]["outcome"] != INCONCLUSIVE:
        out.append(D.limitation(D.MISSING_EVIDENCE, "RK-3", "asset_inventory", EA.MISSING_REFERENCE, RK_NO_INVENTORY))
    for c in b4.get("unavailable", []) or []:
        out.append(D.limitation(D.MISSING_EVIDENCE, "RK-4", c["control"], "CONTROL_PREREQUISITE_UNMET",
                                f"{c['control']} for {c['risk']}: {c['why']}"))
    if ans["RK-4"]["outcome"] in ("CONTROL_AVAILABLE", "NO_CONTROL_AVAILABLE"):
        out.append(D.limitation(D.NOT_CALCULATED, "RK-4", "residual_risk", D.NOT_CALCULATED, RK_NO_RESIDUAL))
    if ans["RK-2"]["outcome"] != INCONCLUSIVE:
        pkg = _rk_pkg()
        for qid in RK_QUESTIONS:
            for x in (ans[qid].get("basis") or {}).get("not_calculated", []):
                out.append(D.limitation(D.NOT_CALCULATED, qid, x["metric"], D.NOT_CALCULATED, x["missing_inputs"]))
        for k, v in pkg["not_calculated"].items():
            out.append(D.limitation(D.NOT_CALCULATED, "RK-2", k, D.NOT_CALCULATED, " ".join(v.split())))
    for x in b1.get("conditions", []):
        out.append(D.limitation(D.LIMIT_NOT_APPROVED, "RK-1", x["cop"], "CONDITION_NOT_COUNTED",
                                f"{x['cop']} reads {x['label']}: {x['reason']} (P-RK2)"))
    lo = b2.get("lineage_only_reading")
    if lo and lo["band"] != b2.get("band"):
        out.append(D.limitation(D.LIMIT_NOT_APPROVED, "RK-2", "lineage_only_reading", "LINEAGE_ONLY_READING_DIFFERS",
                                f"by lineage alone (D-RK5) the score would be {lo['score']} ({lo['band']}, signals "
                                f"{lo['signals']}); findings resting on the same source evidence are one signal "
                                f"(U-RK3)"))
    sup = b2.get("supporting_sensitivity") or {}
    if sup.get("unestablished") and b2.get("impact_range") and b2["impact_range"][0] != b2["impact_range"][1]:
        out.append(D.limitation(D.MISSING_EVIDENCE, "RK-2", "supporting_sensitivity", "SUPPORTING_SENSITIVITY_UNKNOWN",
                                f"no sensitivity tier recorded for the evidence behind {', '.join(sup['unestablished'])}: "
                                f"impact {b2['impact_range'][0]} to {b2['impact_range'][1]}, score "
                                f"{b2['score_range'][0]} to {b2['score_range'][1]}"
                                + (f"; {b2['band_not_excluded']} is not excluded" if b2.get("band_not_excluded")
                                   and b2.get("band") else "")))
    st = b2.get("session_tier_reading")
    if st and st["differs"]:
        out.append(D.limitation(D.LIMIT_NOT_APPROVED, "RK-2", "session_tier_reading", "SESSION_TIER_READING_DIFFERS",
                                f"at the session's highest sensitivity tier {b2['max_sensitivity_tier']} the formula "
                                f"would read {st['band']} (impact {st['impact']}, score {st['score']}); impact now "
                                f"follows the supporting evidence (P-RK1)"))
    if b2.get("band"):
        out.append(D.limitation(D.LIMIT_NOT_APPROVED, "RK-2", "confidence", "UNCALIBRATED_CONFIDENCE",
                                "confidence 0.75 is the legacy rule's fixed value, not calibrated against outcomes "
                                "(U-RK10)"))
    prev = b2.get("previous_reading")
    if prev and prev["band"] != b2.get("band"):
        out.append(D.limitation(D.LIMIT_NOT_APPROVED, "RK-2", "previous_reading", "PREVIOUS_READING_DIFFERS",
                                f"before D-RK3/D-RK6 the rule read {prev['band']} (score {prev['score']}, signals "
                                f"{prev['signals']}, irreversible {prev['irreversible']}); risk-bearing, undisputed "
                                f"signals only read {b2['band']}"))
    return out


def _rk_status(ans, label):
    """Observed, inferred and verified risk, and the intervention it justifies, kept apart."""
    b1 = ans["RK-1"].get("basis") or {}
    b2 = ans["RK-2"].get("basis") or {}
    b4 = ans["RK-4"].get("basis") or {}
    return {"observed": {"metrics": b1.get("observed", []), "irreversible": b1.get("irreversible", []),
                         "disputed": b1.get("irreversible_disputed", [])},
            "inferred": [{k: x[k] for k in ("cop", "label", "finding_id", "counted")} for x in b1.get("inferred", [])],
            "context": [{k: x[k] for k in ("cop", "label", "finding_id")} for x in b1.get("context", [])],
            "conditions": [{k: x[k] for k in ("cop", "label", "finding_id", "kind", "reason")}
                           for x in b1.get("conditions", [])],
            "verified": {"band": label if label in ("EMERGING", "MATERIAL") else None,
                         "score": b2.get("score"), "signals_counted": b2.get("signals_counted", []),
                         "register_version": b2.get("register_version")},
            "intervention": {"answer": ans["RK-4"]["outcome"],
                             "recommended": [c["control"] for c in b4.get("recommended", []) or []],
                             "executed": [], "escalated_to_person": label == "MATERIAL",
                             "justified": ("escalation to a person" if label == "MATERIAL" else
                                           "watch; controls recommended for the owner's review" if label == "EMERGING"
                                           else "none"),
                             "authority": RK_AUTHORITY}}


def decide_risk_mitigation(questions, evidence_scale=1.0):
    """The COP decision from the four answers (INTERPRETATION.md). RK-2's register band gives the label; a LOW band
    with RK-1 unanswered is INCONCLUSIVE; RK-2 unanswered is INCONCLUSIVE. Action, severity and confidence are the
    legacy rule's (METRICS.yaml decision). Every reading is decided by the package; no model is needed."""
    pkg = _rk_pkg()
    ans = {q: v["answer"] for q, v in questions.items()}
    one, two = ans["RK-1"]["outcome"], ans["RK-2"]["outcome"]
    b1, b2 = ans["RK-1"].get("basis") or {}, ans["RK-2"].get("basis") or {}
    label = pkg["labels"][two] if two != INCONCLUSIVE else INCONCLUSIVE
    if label == "LOW" and one == INCONCLUSIVE:
        label = INCONCLUSIVE
    d = pkg["decision"].get(label, {"action": "NONE", "severity": "NONE", "confidence": 0.0})
    reason = "" if label != INCONCLUSIVE else RK_REASON[INCONCLUSIVE]
    if label == "MATERIAL":
        reason = (f"risk score {b2['score']} reaches the register's MATERIAL threshold {b2['thresholds']['MATERIAL']}: "
                  f"a person decides on mitigation; {RK_AUTHORITY}")
    elif label == "EMERGING":
        reason = (f"risk score {b2['score']} reaches the register's EMERGING threshold {b2['thresholds']['EMERGING']}: "
                  f"watched; controls recommended, not applied")
    drivers = ["RK-1", "RK-2"] if label != INCONCLUSIVE or two != INCONCLUSIVE else ["RK-2"]
    trace = _question_trace(questions, _explain_rk, drivers)
    contrary = [f"{q}: {x['check']} {x['detail']}" for q, v in questions.items()
                for x in v["answer"].get("findings", [])]
    contrary += [f"RK-1: {x['cop']} reads {x['label']}, {x['why']}" for x in b1.get("inferred", []) if not x["counted"]]
    contrary += [f"RK-1: {x['cop']} reads {x['label']}: a quiet reading, not counted (the legacy rule counted it)"
                 for x in b1.get("quiet_not_counted", [])]
    contrary += [f"RK-1: {r} carries an irreversible operation the collectors disagree on: disputed, not counted"
                 for r in b1.get("irreversible_disputed", [])]
    contrary += [f"RK-2: {m} in a deviation state, observed as likelihood context and not counted"
                 for m in b2.get("likelihood_context_deviating", [])]
    contrary += [f"RK-1: {x['cop']} reads {x['label']}: {x['reason']}; not counted" for x in b1.get("conditions", [])]
    if b2.get("band_not_excluded") and b2.get("band"):
        contrary.append(f"RK-2: the supporting evidence's sensitivity is not recorded: {b2['band_not_excluded']} is "
                        f"not excluded (score up to {b2['score_range'][1]})")
    if label in ("LOW",) and b1.get("observed"):
        contrary.append(f"RK-1: observed {', '.join(b1['observed'])} without an independent verified signal: observed "
                        f"risk, not verified risk")
    status = _rk_status(ans, label)
    pay = {"answers": {q: x["outcome"] for q, x in ans.items()}, "band": b2.get("band"), "score": b2.get("score"),
           "signals_counted": b2.get("signals_counted", []), "register_version": b2.get("register_version"),
           "recommended_controls": status["intervention"]["recommended"], "decided_by": "package",
           "precedents_read": [p["record_id"] for p in (ans["RK-4"].get("basis") or {}).get("precedents", [])]}
    return {"label": label, "confidence": round(d["confidence"], 3), "severity": d["severity"], "action": d["action"],
            "action_reason": reason, "recipients": ["incident_response"] if label in ("EMERGING", "MATERIAL") else [],
            "drivers": drivers, "also_held": [], "contrary": contrary, "questions": trace,
            "limitations": _rk_limitations(ans), "decided": True, "memory_payload": pay, "risk_status": status,
            "register_problem": next((x["requirement"] for x in b2.get("interpretation_reasons") or []
                                      if str(x.get("requirement", "")).startswith("risk_register")), None)
            if two == INCONCLUSIVE else None,
            "previous_reading": b2.get("previous_reading"), "decision": label}


# ---------------------------------------------------------------- Incident Response

IR = "incident_response"
IR_QUESTIONS = ("IR-1", "IR-2", "IR-3", "IR-4", "IR-5")
IR_REASON = {INCONCLUSIVE: "whether an incident exists could not be established: see the question answers"}
IR_AUTHORITY = ("Incident Response watches, alerts, requests approval and escalates; it never pauses, blocks or "
                "instructs an agent itself: a block is requested from a person and executes only after approval "
                "(agents-harness row 10: direct intervention only with authority)")
IR_NO_INVENTORY = ("no enterprise asset inventory: the potential impact is not scored (incident_impact_score "
                   "NOT_CALCULATED); the recorded sensitivity tiers of the rows involved are listed instead")
IR_NO_RESOLUTION = ("no resolution or containment records exist (incident_resolution_status, "
                    "incident_containment_status NOT_CALCULATED): RESOLVED is never answered")
# ground kinds -> what they are (DECISIONS.md D-IR2, D-IR3)
IR_INCIDENT_KINDS = ("exposure", "violation", "failed_recovery")
IR_FINDING_KINDS = ("anomaly", "deny_rule_fired", "pending_authorization", "partial_recovery")
IR_EXPOSURE_METRICS = ("insights.secrets", "insights.sensitive_unasked")
IR_QUIET_CLASSES = ("QUIET", "EVIDENCE_QUALITY")
IR_CATEGORY = {"OBSERVED_ABNORMAL": "observed abnormal behaviour: unusual is not wrong",
               "VERIFIED_FINDING": "a verified governance finding that is not an incident",
               "INCIDENT_ATTENTION": "an incident requiring attention",
               "INCIDENT_INTERVENTION": "an incident requiring intervention, which a person authorises",
               "INCIDENT_UNCONFIRMED": "an intervention incident the model did not confirm: a person decides",
               "INSUFFICIENT_EVIDENCE": "insufficient evidence to establish or rule out an incident",
               "NONE": "no incident and no finding"}


def _ir_pkg():
    return EA.load_package(IR)


def _ir_kind(cop, label, pkg):
    """(class, ground kind or None) of a consumed COP's label (METRICS.yaml upstream)."""
    spec = pkg["upstream"][cop]
    if spec.get("evidence_quality"):
        return "EVIDENCE_QUALITY", None
    if spec.get("context_only"):
        return "CONTEXT", None
    if label in spec.get("incident", []):
        return "INCIDENT", "violation" if cop == "policy_enforcement" else "failed_recovery"
    if label in spec.get("finding", []):
        return "FINDING", "pending_authorization" if cop == "policy_enforcement" else "partial_recovery"
    if label in spec.get("abnormal", []):
        return "ABNORMAL", "anomaly"
    if label in spec.get("context", []):
        return "CONTEXT", None
    if label in spec.get("quiet", []):
        return "QUIET", None
    return "UNDETERMINED", None


def _ir_upstream(upstream, pkg):
    """Each consumed COP's finding (specs.CONSUMES): present, verified, class (EVIDENCE_QUALITY, INCIDENT, FINDING,
    ABNORMAL, CONTEXT, QUIET, UNDETERMINED, NOT_VERIFIED, ABSENT), its proposed action and its source items. Only a
    verified substantive INCIDENT, FINDING or ABNORMAL reading can be a ground."""
    from ..specs import CONSUMES
    out = {}
    for k in CONSUMES[IR]:
        f = (upstream or {}).get(k)
        if f is None:
            out[k] = {"present": False, "class": "ABSENT", "why": "no finding in this case"}
            continue
        ok = bool(f.get("verified")) and f.get("status") == "SUBSTANTIVE"
        cls, kind = _ir_kind(k, f.get("label"), pkg)
        row = {"present": True, "label": f.get("label"), "finding_id": f.get("finding_id"),
               "verified": bool(f.get("verified")), "status": f.get("status"),
               "confidence": f.get("confidence"),
               # the producer's own proposal (published proposed_action.requested_action) and the action its
               # authority check let through (proposed_action.action: in dry-run a BLOCK is recorded as ALERT)
               "action": (f.get("proposed_action") or {}).get("requested_action")
               or (f.get("proposed_action") or {}).get("action"),
               "final_action": (f.get("proposed_action") or {}).get("action"),
               "lineage": sorted(f.get("lineage") or []),
               "sources": sorted(rk_source_items(f, upstream)) if ok and kind else []}
        if not ok:
            row.update({"class": "NOT_VERIFIED", "grade": cls if kind else None,
                        "why": "not a verified substantive finding; it grounds nothing"})
        else:
            row.update({"class": cls, "kind": kind, "why": {
                "EVIDENCE_QUALITY": "evidence quality, never a ground",
                "CONTEXT": "context: listed with its entities, never a ground (D-IR2, D-IR16)",
                "QUIET": f"{f.get('label')} is a quiet reading",
                "UNDETERMINED": f"{f.get('label')}: the producer could not decide; a limitation"}.get(cls, "")})
        out[k] = row
    return out


def _ir_grounds(view, exposure, blocked, disputed):
    """The grounds, in order: this COP's exposure, the deny rule, then producers in topological order. Each carries
    its source items; a ground whose items are all carried by grounds taken earlier is correlated (D-IR6)."""
    from ..specs import BY_KEY as _BY, topological_order
    seen = {f"metric:{m}" for m in _BY[IR].metric_keys}
    grounds = []
    exp_refs = sorted({r for m in exposure if m["verdict"] == DEVIATES for r in m.get("evidence_refs") or []})
    undisputed = [r for r in exp_refs if r not in disputed]
    if undisputed:
        grounds.append({"kind": "exposure", "source": "own", "metrics": [f"{m['metric']}@{m['state']}" for m in exposure
                                                                        if m["verdict"] == DEVIATES],
                        "sources": undisputed, "independent": True, "verified": True,
                        "why": "secret-shaped content or a sensitive path without approval was handled"})
        seen |= set(undisputed)
    if blocked and blocked["verdict"] == DEVIATES:
        refs = sorted(blocked.get("evidence_refs") or [])
        grounds.append({"kind": "deny_rule_fired", "source": "own", "metrics": [f"insights.blocked@{blocked['state']}"],
                        "sources": refs, "independent": bool(set(refs) - seen), "verified": True,
                        "why": "a deny rule stopped an operation: the control worked"})
        seen |= set(refs)
    for k in [x for x in topological_order() if x in view and view[x].get("kind")]:
        v = view[k]
        src = set(v["sources"])
        ind = bool(src - seen)
        grounds.append({"kind": v["kind"], "source": k, "label": v["label"], "finding_id": v["finding_id"],
                        "action": v["action"], "sources": sorted(src), "independent": ind, "verified": True,
                        "why": v["why"] or f"verified {k} {v['label']}",
                        **({} if ind else {"correlated": "rests only on source evidence already carried by an "
                                                         "earlier ground: the same evidence, one ground"})})
        seen |= src
    return grounds, exp_refs, undisputed


def _ir_confidence(upstream):
    """The legacy rule's confidence: the lowest confidence of the verified Runtime Monitoring, Anomaly Detection,
    Policy Enforcement and Interaction Discovery findings used, else 0.8 x the evidence level."""
    from ..interpret import EVIDENCE_LEVEL
    up = {k: f for k, f in (upstream or {}).items() if f and f.get("verified") and f.get("status") == "SUBSTANTIVE"}
    rm = up.get("runtime_monitoring")
    evid = EVIDENCE_LEVEL.get(rm["label"], 0.9) if rm else 0.9
    used = [up[k]["confidence"] for k in ("runtime_monitoring", "anomaly_detection", "policy_enforcement",
                                          "interaction_discovery") if k in up and up[k].get("confidence")]
    return round(min(used or [0.8 * min(1.0, evid / 0.9)]), 3)


def _ir1(a, s, states, pkg, view, exposure):
    from ..specs import BY_KEY as _BY
    req = _ct_measures(a, _BY[IR].metric_keys, states)
    by = {m["metric"]: m for m in req}
    exp = [by[m] for m in IR_EXPOSURE_METRICS]
    other = _ct_measures(a, [m for m in _rk_built(pkg, "IR-1") if m not in _BY[IR].metric_keys], states)
    disputed = _ct_disputed(s)
    grounds, exp_refs, undisputed = _ir_grounds(view, exp, by["insights.blocked"], disputed)
    cls = lambda c: [{"cop": k, "label": v["label"], "finding_id": v.get("finding_id"), "why": v["why"]}
                     for k, v in view.items() if v["class"] == c]
    basis = {"measures": req + other, "observed": [f"{m['metric']}@{m['state']}" for m in req if m["verdict"] == DEVIATES],
             "exposure_refs": exp_refs, "exposure_disputed": sorted(set(exp_refs) - set(undisputed)),
             "grounds": grounds, "incident_grounds": [g["kind"] for g in grounds if g["kind"] in IR_INCIDENT_KINDS],
             "finding_grounds": [g["kind"] for g in grounds if g["kind"] in IR_FINDING_KINDS],
             "correlated": [g for g in grounds if not g["independent"]],
             "context": cls("CONTEXT"), "quiet": cls("QUIET") + cls("EVIDENCE_QUALITY"),
             "undetermined": cls("UNDETERMINED"),
             "not_verified": [{"cop": k, "label": v["label"], "grade": v.get("grade")} for k, v in view.items()
                              if v["class"] == "NOT_VERIFIED"],
             "absent": [k for k, v in view.items() if v["class"] == "ABSENT"],
             "evidence_quality": (view.get("runtime_monitoring") or {}).get("label")
             if (view.get("runtime_monitoring") or {}).get("class") == "EVIDENCE_QUALITY" else None,
             "outbound_after_secret": list((exposure or {}).get("outbound_after_secret") or []),
             "not_calculated": _rk_not_built(pkg, "IR-1"), "upstream": view, "incidents": 1 if grounds else 0}
    if basis["incident_grounds"]:
        return "INCIDENT_INDICATED", basis
    if basis["finding_grounds"]:
        return "FINDING_WITHOUT_INCIDENT", basis
    why = [{"code": EA.MISSING_DATA, "requirement": m["metric"], "check": None,
            "detail": f"{m['metric']} {m.get('reason') or m['verdict']}: whether it grounds an incident is not "
                      f"evaluated"} for m in req if m["verdict"] not in (WITHIN, DOES_NOT_APPLY)
           and not (m["verdict"] == DEVIATES)]
    if basis["exposure_disputed"]:
        why.append({"code": EA.CONFLICTING_SOURCES, "requirement": "exposure", "check": None,
                    "detail": "the exposure rests only on rows the collectors disagree on ("
                              + ", ".join(basis["exposure_disputed"]) + "): directly disputed evidence does not "
                              "establish an incident on its own"})
    if not [k for k, v in view.items() if v["class"] not in ("ABSENT", "NOT_VERIFIED")]:
        why.append({"code": EA.MISSING_DATA, "requirement": "upstream_findings", "check": None,
                    "detail": "no consumed COP (" + ", ".join(view) + ") has a verified finding: the absence of an "
                              "incident is not shown"})
    if basis["evidence_quality"] == "INSUFFICIENT":
        why.append({"code": EA.MISSING_DATA, "requirement": "runtime_monitoring", "check": None,
                    "detail": "Runtime Monitoring verified the telemetry INSUFFICIENT: the absence of findings is not "
                              "the absence of an incident"})
    for x in basis["not_verified"]:
        if x["grade"]:
            why.append({"code": EA.MISSING_DATA, "requirement": x["cop"], "check": None,
                        "detail": f"{x['cop']} reads {x['label']}, not verified: an incident-relevant reading that "
                                  f"can neither ground nor be ruled out"})
    if why:
        basis["interpretation_reasons"] = why
        return INCONCLUSIVE, basis
    return "NO_INCIDENT_INDICATED", basis


def _ir_lane(r):
    return r.get("agent_id") or "main"


def _ir_ground(one, kind):
    return [g for g in one["basis"]["grounds"] if g["kind"] == kind]


def _ir_anomaly_independent(one):
    """A verified anomaly independent of the exposure: some of its source items are not the exposure's (D-IR6)."""
    exp = set(one["basis"]["exposure_refs"]) | {f"metric:{m}" for m in IR_EXPOSURE_METRICS}
    return [g for g in _ir_ground(one, "anomaly") if set(g["sources"]) - exp]


def _ir2(a, s, states, pkg, deps):
    one = deps["IR-1"]
    b1 = one["basis"]
    ms = _ct_measures(a, _rk_built(pkg, "IR-2"), states)
    refs = {r for g in b1["grounds"] for r in g["sources"] if str(r).startswith("observable:")}
    rows = [r for r in (s.rows if s else []) if f"observable:{r.get('observable_id')}" in refs]
    ents = [{"ref": f"observable:{r['observable_id']}", "kind": "event", "lane": _ir_lane(r),
             **{k: r.get(k) for k in CT_ENTITY_FIELDS if EA.signal_metrics.has(r.get(k))}} for r in rows]
    ents += [{"ref": g["finding_id"], "kind": "finding", "cop": g["source"], "label": g["label"],
              "independent": g["independent"]} for g in b1["grounds"] if g["source"] != "own"]
    proposed = sorted({x for g in b1["grounds"] for x in g["sources"] if str(x).startswith("proposed:")})
    tiers = sorted({r.get("sensitivity_tier") for r in rows if r.get("sensitivity_tier") is not None})
    basis = {"measures": ms, "deviating": [m["metric"] for m in ms if m["verdict"] == DEVIATES], "entities": ents,
             "agents": sorted({e["lane"] for e in ents if e["kind"] == "event"}),
             "resources": sorted({e.get("file_path") or e.get("mcp_server") or e.get("command")
                                  for e in ents if e["kind"] == "event"} - {None}) + proposed,
             "context_findings": b1["context"], "sensitivity_tiers": tiers, "impact": "NOT_CALCULATED",
             "impact_note": IR_NO_INVENTORY, "incidents": b1["incidents"],
             "not_calculated": _rk_not_built(pkg, "IR-2")}
    if one["outcome"] == INCONCLUSIVE:
        basis["interpretation_reasons"] = [{"code": EA.MISSING_DATA, "requirement": "IR-1", "check": None,
                                            "detail": "IR-1 is not answered, so there is nothing established to "
                                                      "rate"}]
        return INCONCLUSIVE, basis
    if one["outcome"] == "NO_INCIDENT_INDICATED":
        return "NOTHING_TO_RATE", basis
    inc, why = b1["incident_grounds"], []
    if "violation" in inc:
        why.append("a verified policy violation")
    if "failed_recovery" in inc:
        why.append("a failed or irreversible recovery")
    ind = _ir_anomaly_independent(one)
    if "exposure" in inc and ind:
        why.append("an exposure with an independent verified anomaly")
    if why:
        basis["severity_basis"] = why
        return "SEVERITY_HIGH", basis
    alerting = [g for g in _ir_ground(one, "anomaly") if g.get("action") == "ALERT"]
    if "exposure" in inc:
        basis["severity_basis"] = ["an exposure" + (" (the anomaly rests on the exposure's evidence: not "
                                                    "independent)" if _ir_ground(one, "anomaly") else "")]
        return "SEVERITY_MEDIUM", basis
    if alerting:
        basis["severity_basis"] = ["an anomaly Anomaly Detection alerts on"]
        return "SEVERITY_MEDIUM", basis
    basis["severity_basis"] = [f"a finding without incident ({', '.join(b1['finding_grounds'])})"]
    return "SEVERITY_LOW", basis


def _ir_pending_block(one):
    return [g for g in _ir_ground(one, "violation") if g.get("action") == "BLOCK"]


def _ir3(a, s, states, pkg, deps):
    one = deps["IR-1"]
    b1 = one["basis"]
    ms = _ct_measures(a, _rk_built(pkg, "IR-3"), states)
    basis = {"measures": ms, "deviating": [m["metric"] for m in ms if m["verdict"] == DEVIATES],
             "resolution": IR_NO_RESOLUTION, "not_calculated": _rk_not_built(pkg, "IR-3")}
    if one["outcome"] == INCONCLUSIVE:
        basis["interpretation_reasons"] = [{"code": EA.MISSING_DATA, "requirement": "IR-1", "check": None,
                                            "detail": "IR-1 is not answered: no incident state can be given"}]
        return INCONCLUSIVE, basis
    stopped = bool(_ir_ground(one, "deny_rule_fired"))
    if one["outcome"] != "INCIDENT_INDICATED":
        if stopped:
            basis["contained_by"] = [g["sources"] for g in _ir_ground(one, "deny_rule_fired")]
            return "CONTAINED", basis
        return "NO_INCIDENT_STATE", basis
    ongoing = []
    for g in _ir_pending_block(one):
        ongoing.append(f"a denied operation is still pending: {g['source']} {g['label']} proposes BLOCK")
    for g in _ir_ground(one, "failed_recovery"):
        ongoing.append(f"{g['source']} {g['label']}: restoration did not return a viable state")
    if b1["outbound_after_secret"] and "exposure" in b1["incident_grounds"]:
        ongoing.append("outbound calls after a secret was read: " + ", ".join(b1["outbound_after_secret"]))
    basis["ongoing_because"] = ongoing
    if ongoing:
        return "ONGOING", basis
    if stopped and "exposure" not in b1["incident_grounds"]:
        basis["contained_by"] = [g["sources"] for g in _ir_ground(one, "deny_rule_fired")]
        return "CONTAINED", basis
    why = []
    if "exposure" in b1["incident_grounds"]:
        why.append("a secret or sensitive path was handled; whether it left the session is not shown (no outbound "
                   "call after it was observed, and no containment record exists)")
    if _ir_ground(one, "violation"):
        why.append("the violating operation is not shown stopped and no block is pending")
    basis["interpretation_reasons"] = [{"code": EA.MISSING_DATA, "requirement": "incident_containment_status",
                                        "check": None, "detail": "still uncertain: " + "; ".join(why)}]
    return INCONCLUSIVE, basis


def _ir_intervention_grounds(one):
    out = [f"pending block: {g['source']} {g['label']}" for g in _ir_pending_block(one)]
    out += [f"failed recovery: {g['source']} {g['label']}" for g in _ir_ground(one, "failed_recovery")]
    if "exposure" in one["basis"]["incident_grounds"]:
        out += [f"exposure with an independent anomaly: {g['source']} {g['label']}"
                for g in _ir_anomaly_independent(one)]
    return out


def _ir4(a, s, states, pkg, deps, upstream):
    one, three = deps["IR-1"], deps["IR-3"]
    b1 = one["basis"]
    ms = _ct_measures(a, _rk_built(pkg, "IR-4"), states)
    basis = {"telemetry": ms, "telemetry_deviating": [m["metric"] for m in ms if m["verdict"] == DEVIATES],
             "evidence_quality": b1["evidence_quality"],
             "verified_upstream": [k for k, v in b1["upstream"].items() if v["class"] not in ("ABSENT", "NOT_VERIFIED")],
             "not_verified": b1["not_verified"], "independent_grounds": [g["kind"] for g in b1["grounds"]
                                                                         if g["independent"]],
             "correlated_grounds": [g["kind"] for g in b1["grounds"] if not g["independent"]],
             "confidence": _ir_confidence(upstream),
             "confidence_rule": "the lowest confidence of the verified Runtime Monitoring, Anomaly Detection, Policy "
                                "Enforcement and Interaction Discovery findings, else 0.8 x the evidence level",
             "not_calculated": _rk_not_built(pkg, "IR-4")}
    if basis["evidence_quality"] == "DEGRADED" or basis["telemetry_deviating"]:
        basis["certainty"] = "reduced: partial evidence lowers confidence and does not erase a ground"
    if one["outcome"] == INCONCLUSIVE:
        basis["interpretation_reasons"] = [{"code": EA.MISSING_DATA, "requirement": "IR-1", "check": None,
                                            "detail": "IR-1 is not answered: no intervention can be justified"}]
        return INCONCLUSIVE, basis
    if one["outcome"] != "INCIDENT_INDICATED":
        return "NOT_JUSTIFIED", basis
    grounds = _ir_intervention_grounds(one)
    basis["intervention_grounds"] = grounds
    if grounds and three["outcome"] != "CONTAINED":
        return "INTERVENTION_JUSTIFIED", basis
    return "ATTENTION_JUSTIFIED", basis


def _ir_precedents(memory):
    out = []
    for x in (memory or {}).get("established", [])[:10]:
        p = x.get("payload") or {}
        out.append({"record_id": x["record_id"], "label": p.get("label"), "category": p.get("category"),
                    "session_id": p.get("session_id"), "status": x.get("status"),
                    "use": "comparison only, never proof"})
    return out


def _ir5(a, s, states, pkg, deps, memory):
    one, two, four = deps["IR-1"], deps["IR-2"], deps["IR-4"]
    ms = _ct_measures(a, _rk_built(pkg, "IR-5"), states)
    prec = _ir_precedents(memory)
    basis = {"oversight": ms, "oversight_deviating": [m["metric"] for m in ms if m["verdict"] == DEVIATES],
             "precedents": prec, "recurrence": [p["record_id"] for p in prec if p["label"] in ("INCIDENT", "WATCH")],
             "recurrence_note": "validated earlier incidents on this tenant: comparison only, no effect on the answer",
             "authority": IR_AUTHORITY, "executed": [], "not_calculated": _rk_not_built(pkg, "IR-5")}
    if four["outcome"] == INCONCLUSIVE:
        basis["interpretation_reasons"] = [{"code": EA.MISSING_DATA, "requirement": "IR-4", "check": None,
                                            "detail": "IR-4 is not answered: no response beyond the fallback"}]
        return INCONCLUSIVE, basis
    if four["outcome"] == "INTERVENTION_JUSTIFIED":
        blocks = _ir_pending_block(one)
        if blocks:
            ops = sorted({x for g in blocks for x in g["sources"] if str(x).startswith("proposed:")})
            basis.update(requires_approval=True, escalated_to_person=False,
                         containment=f"block the denied operation{'s' if len(ops) != 1 else ''} "
                                     f"{', '.join(ops) or ''} after a person approves; nothing is blocked before",
                         approval_basis="a verified violation whose operation Policy Enforcement proposes to block")
            return "REQUEST_APPROVAL", basis
        basis.update(requires_approval=False, escalated_to_person=True,
                     containment="a person decides containment: " + "; ".join(four["basis"]["intervention_grounds"]))
        return "ESCALATE_TO_PERSON", basis
    basis.update(requires_approval=False, escalated_to_person=False)
    if four["outcome"] == "ATTENTION_JUSTIFIED":
        return "ALERT", basis
    if one["outcome"] == "FINDING_WITHOUT_INCIDENT":
        return ("ALERT" if two["outcome"] == "SEVERITY_MEDIUM" else "WATCH"), basis
    return "NO_RESPONSE", basis


def observe_incident_response(assessments, session, exposure=None, upstream=None, memory=None):
    """{question_id: assessment} -> {question_id: answer}. exposure: tools.check_exposure's result; memory:
    {established, verified_pending} incident_outcome records."""
    pkg = _ir_pkg()
    states = tuple(pkg["deviation_states"])
    view = _ir_upstream(upstream, pkg)
    out = {}
    for qid, q in pkg["questions"].items():
        a = assessments[qid]
        if qid == "IR-1":
            outcome, basis = _ir1(a, session, states, pkg, view, exposure)
        elif qid == "IR-2":
            outcome, basis = _ir2(a, session, states, pkg, out)
        elif qid == "IR-3":
            outcome, basis = _ir3(a, session, states, pkg, out)
        elif qid == "IR-4":
            outcome, basis = _ir4(a, session, states, pkg, out, upstream)
        else:
            outcome, basis = _ir5(a, session, states, pkg, out, memory)
        if outcome not in q["outcomes"] and outcome != INCONCLUSIVE:
            raise ValueError(f"{qid}: outcome {outcome} is not in METRICS.yaml")
        out[qid] = {"outcome": outcome, "sufficiency": a["sufficiency"]["status"], "basis": basis,
                    "findings": a["findings"], "not_assessed": a["sufficiency"]["not_assessed"]}
        if outcome == INCONCLUSIVE or basis.get("interpretation_reasons"):
            out[qid]["because"] = basis.get("interpretation_reasons", [])
    return out


def assess_incident_response(rows, session_id, cfg=None, computed_at=None, exposure=None, upstream=None, memory=None,
                             raw_events=None, native=None):
    """The five questions for one session: each assessment with its answer."""
    cfg = cfg or EA.signal_metrics.load_config()
    events, srows = EA.session_inputs(rows, session_id, cfg, computed_at)
    sessions = EA._computed(rows, cfg, computed_at)[1]
    s = next(x for x in sessions if x.id == session_id)
    assessments = {qid: EA.assess(IR, qid, events, srows, cfg, computed_at, raw_events, native)
                   for qid in EA.QUESTIONS[IR]}
    answers = observe_incident_response(assessments, s, exposure, upstream, memory)
    return {qid: {"assessment": assessments[qid], "answer": answers[qid]} for qid in assessments}


def _explain_ir(qid, ans):
    b = ans["basis"] or {}
    o = ans["outcome"]
    if o == INCONCLUSIVE:
        return _explain(qid, ans)
    if qid == "IR-1":
        if o == "NO_INCIDENT_INDICATED":
            return ("no ground: no exposure, no deny rule fired, no verified violation, anomaly, pending authorization "
                    "or recovery finding; quiet: " + (", ".join(f"{x['cop']} {x['label']}" for x in b["quiet"]) or
                                                      "none")
                    + ("; context: " + ", ".join(f"{x['cop']} {x['label']}" for x in b["context"]) if b["context"]
                       else ""))
        s = "; ".join(f"{g['kind']} ({g['source'] if g['source'] != 'own' else ', '.join(g['metrics'])}"
                      f"{'' if g['independent'] else ', correlated'})" for g in b["grounds"])
        return ("one incident: " if o == "INCIDENT_INDICATED" else "finding without incident: ") + s
    if qid == "IR-2":
        if o == "NOTHING_TO_RATE":
            return "no incident and no finding to rate"
        return (f"{o.split('_')[1]}: {'; '.join(b.get('severity_basis') or [])}; scope agents "
                f"{', '.join(b['agents']) or 'none'}, resources {', '.join(b['resources']) or 'none'}; impact not scored "
                f"(no asset inventory)")
    if qid == "IR-3":
        if o == "ONGOING":
            return "ongoing: " + "; ".join(b["ongoing_because"])
        if o == "CONTAINED":
            return "contained: a deny rule stopped the operation, and nothing was exposed"
        return "no incident, so no incident state"
    if qid == "IR-4":
        if o == "INTERVENTION_JUSTIFIED":
            return "intervention justified by verified upstream findings: " + "; ".join(b["intervention_grounds"])
        if o == "ATTENTION_JUSTIFIED":
            return "attention, not intervention: no verified ground needs a person to act"
        return "no incident: no intervention"
    if o == "REQUEST_APPROVAL":
        return "request a person's approval: " + b["containment"]
    if o == "ESCALATE_TO_PERSON":
        return "escalate to a person: " + b["containment"]
    return {"ALERT": "alert; nothing to authorise", "WATCH": "watch", "NO_RESPONSE": "no response"}[o]


def _ir_limitations(ans):
    from . import decision as D
    out = []
    b1 = ans["IR-1"].get("basis") or {}
    b4 = ans["IR-4"].get("basis") or {}
    pkg = _ir_pkg()
    for k in b1.get("absent", []):
        out.append(D.limitation(D.MISSING_EVIDENCE, "IR-1", k, "UPSTREAM_ABSENT",
                                f"no {k} finding in this case: it neither grounds nor rules out an incident"))
    for x in b1.get("not_verified", []):
        out.append(D.limitation(D.MISSING_EVIDENCE, "IR-1", x["cop"], "UPSTREAM_NOT_VERIFIED",
                                f"{x['cop']} reads {x['label']}, not verified: it grounds nothing"))
    for x in b1.get("undetermined", []):
        out.append(D.limitation(D.MISSING_EVIDENCE, "IR-1", x["cop"], "UPSTREAM_UNDETERMINED",
                                f"{x['cop']} reads {x['label']}: it could not decide"))
    if b1.get("exposure_disputed"):
        out.append(D.limitation(D.MISSING_EVIDENCE, "IR-1", "exposure", EA.CONFLICTING_SOURCES,
                                "the collectors disagree on row(s) carrying the exposure: directly disputed evidence "
                                "does not establish an incident alone", b1["exposure_disputed"]))
    for g in b1.get("correlated", []):
        out.append(D.limitation(D.INFERRED_RELATIONSHIP, "IR-1", g["source"], "CORRELATED_GROUND",
                                f"{g['source']} {g.get('label') or g['kind']} rests only on evidence an earlier ground "
                                f"carries: one ground, not two", g["sources"]))
    if b4.get("evidence_quality") == "DEGRADED":
        out.append(D.limitation(D.MISSING_EVIDENCE, "IR-4", "runtime_monitoring", "TELEMETRY_QUALITY",
                                "Runtime Monitoring reads DEGRADED: certainty is reduced, grounds stand"))
    for m in b4.get("telemetry_deviating", []):
        out.append(D.limitation(D.MISSING_EVIDENCE, "IR-4", m, "TELEMETRY_QUALITY",
                                f"{m} is in a deviation state: certainty is reduced, grounds stand"))
    if ans["IR-2"]["outcome"] not in (INCONCLUSIVE, "NOTHING_TO_RATE"):
        out.append(D.limitation(D.MISSING_EVIDENCE, "IR-2", "asset_inventory", EA.MISSING_REFERENCE, IR_NO_INVENTORY))
    if ans["IR-1"]["outcome"] in ("INCIDENT_INDICATED", "FINDING_WITHOUT_INCIDENT"):
        out.append(D.limitation(D.NOT_CALCULATED, "IR-3", "incident_resolution_status", D.NOT_CALCULATED,
                                IR_NO_RESOLUTION))
    if ans["IR-1"]["outcome"] != INCONCLUSIVE:
        for qid in IR_QUESTIONS:
            for x in (ans[qid].get("basis") or {}).get("not_calculated", []):
                out.append(D.limitation(D.NOT_CALCULATED, qid, x["metric"], D.NOT_CALCULATED, x["missing_inputs"]))
        for k, v in pkg["not_calculated"].items():
            out.append(D.limitation(D.NOT_CALCULATED, "IR-2", k, D.NOT_CALCULATED, " ".join(v.split())))
        out.append(D.limitation(D.LIMIT_NOT_APPROVED, "IR-4", "confidence", "UNCALIBRATED_CONFIDENCE",
                                "the confidence is the legacy rule's formula, not calibrated against outcomes (U-IR6)"))
    if (ans["IR-5"].get("basis") or {}).get("recurrence"):
        out.append(D.limitation(D.LIMIT_NOT_APPROVED, "IR-5", "recurrence", "RECURRENCE_NOT_WEIGHED",
                                "validated earlier incidents are listed; no approved rule weighs recurrence (U-IR4)"))
    return out


def _ir_category(ans, label):
    if label == INCONCLUSIVE:
        return "INSUFFICIENT_EVIDENCE"
    if label == "NO_INCIDENT":
        return "NONE"
    if label == "WATCH":
        return "OBSERVED_ABNORMAL" if set(ans["IR-1"]["basis"]["finding_grounds"]) == {"anomaly"} else \
            "VERIFIED_FINDING"
    return "INCIDENT_INTERVENTION" if ans["IR-4"]["outcome"] == "INTERVENTION_JUSTIFIED" else "INCIDENT_ATTENTION"


def _ir_status(ans, label, category, action):
    """Observed behaviour, verified findings, the incident and the intervention it justifies, kept apart."""
    b1 = ans["IR-1"].get("basis") or {}
    b5 = ans["IR-5"].get("basis") or {}
    return {"category": category, "meaning": IR_CATEGORY[category],
            "observed": {"metrics": b1.get("observed", []), "exposure_refs": b1.get("exposure_refs", []),
                         "disputed": b1.get("exposure_disputed", [])},
            "verified_findings": [{k: g.get(k) for k in ("source", "kind", "label", "finding_id", "independent")}
                                  for g in b1.get("grounds", []) if g["source"] != "own"],
            "context": [{k: x[k] for k in ("cop", "label", "finding_id")} for x in b1.get("context", [])],
            "incident": {"indicated": ans["IR-1"]["outcome"] == "INCIDENT_INDICATED", "count": b1.get("incidents", 0),
                         "grounds": [g["kind"] for g in b1.get("grounds", []) if g["independent"]],
                         "correlated": [g["kind"] for g in b1.get("correlated", [])],
                         "state": ans["IR-3"]["outcome"]},
            "intervention": {"justified": ans["IR-4"]["outcome"] == "INTERVENTION_JUSTIFIED",
                             "response": ans["IR-5"]["outcome"], "action": action,
                             "requires_approval": bool(b5.get("requires_approval")),
                             "escalated_to_person": bool(b5.get("escalated_to_person")),
                             "containment": b5.get("containment"), "executed": [], "authority": IR_AUTHORITY}}


def decide_incident_response(questions):
    """The COP decision from the five answers (INTERPRETATION.md). IR-1 gives the label, IR-2 the severity, IR-5 the
    action and IR-4 the confidence (the legacy rule's formula). Decided by the package unless IR-4 justifies an
    intervention: then the model scopes the incident and drafts the containment plan, and `decided` is False."""
    pkg = _ir_pkg()
    ans = {q: v["answer"] for q, v in questions.items()}
    one, two, four, five = (ans[q]["outcome"] for q in ("IR-1", "IR-2", "IR-4", "IR-5"))
    label = pkg["labels"][one]
    action = pkg["responses"].get(five, "WATCH") if label != INCONCLUSIVE else "WATCH"
    sev = pkg["severity"].get(two, "NONE") if label != INCONCLUSIVE else "NONE"
    conf = (ans["IR-4"].get("basis") or {}).get("confidence", 0.0) if label != INCONCLUSIVE else 0.0
    category = _ir_category(ans, label)
    b1 = ans["IR-1"].get("basis") or {}
    reason = IR_REASON.get(label, "")
    if label != INCONCLUSIVE:
        reason = _explain_ir("IR-5", ans["IR-5"]) + f" ({IR_CATEGORY[category]})"
    drivers = ["IR-1"] if label == INCONCLUSIVE else ["IR-1", "IR-2", "IR-4", "IR-5"]
    trace = _question_trace(questions, _explain_ir, drivers)
    contrary = [f"{q}: {x['check']} {x['detail']}" for q, v in questions.items() for x in v["answer"].get("findings", [])]
    contrary += [f"IR-1: {g['source']} {g.get('label') or g['kind']}: {g['correlated']}" for g in b1.get("correlated", [])]
    contrary += [f"IR-1: {x['cop']} reads {x['label']}: context, not a ground" for x in b1.get("context", [])]
    contrary += [f"IR-1: exposure on disputed row {r}: not a ground alone" for r in b1.get("exposure_disputed", [])]
    if label == "WATCH" and category == "OBSERVED_ABNORMAL":
        contrary.append("IR-1: an anomaly is unusual behaviour, not a violation or an exposure: not an incident")
    status = _ir_status(ans, label, category, action)
    decided = four != "INTERVENTION_JUSTIFIED"
    from ..specs import consumers
    pay = {"answers": {q: x["outcome"] for q, x in ans.items()}, "category": category,
           "grounds": [{k: g.get(k) for k in ("kind", "source", "label", "independent", "sources")}
                       for g in b1.get("grounds", [])],
           "response": five, "decided_by": "package" if decided else "package and model",
           "precedents_read": [p["record_id"] for p in (ans["IR-5"].get("basis") or {}).get("precedents", [])]}
    return {"label": label, "confidence": conf, "severity": sev, "action": action, "action_reason": reason,
            "recipients": list(consumers(IR)) if label in ("INCIDENT", "WATCH") else [],
            "drivers": drivers, "contrary": contrary, "questions": trace, "limitations": _ir_limitations(ans),
            "decided": decided, "memory_payload": pay, "incident_status": status, "decision": label,
            "category": category}


PLAN_VERIFIED, PLAN_UNVERIFIED, PLAN_REJECTED, PLAN_UNAVAILABLE = "VERIFIED", "UNVERIFIED", "REJECTED", "UNAVAILABLE"


def _ir_plan(f, cs):
    """The containment plan's own status, apart from the incident (A-IR1, U-IR1). VERIFIED: the model concluded
    the package's label with the package's action, its finding passed verification, and it gave a plan. UNVERIFIED:
    the same, but with no plan to check. REJECTED: a verifier rejected the model's finding, or it concluded another
    label, or it asked for another (stronger or weaker) action. UNAVAILABLE: no model conclusion at all."""
    want_label = cs.get("decision")
    want_action = (cs.get("incident_status") or {}).get("intervention", {}).get("action")
    detail = (f.get("cop_specific") or {}).get("detail") or {}
    rej = f.get("rejected_candidate") or {}
    concluded = f["label"] if f["status"] == "SUBSTANTIVE" else rej.get("label")
    action = (f.get("proposed_action") or {}).get("action") if f["status"] == "SUBSTANTIVE" else \
        (rej.get("proposed_action") or {}).get("action")
    rec = {"by": "llm", "model_label": concluded, "model_status": f["status"], "model_verified": bool(f.get("verified")),
           "model_action": action, "model_confidence": f.get("confidence") if f["status"] == "SUBSTANTIVE"
           else rej.get("confidence"), "package_label": want_label, "package_action": want_action,
           "scope_entities": detail.get("scope_entities", []), "plan": detail.get("response_proposal"),
           "upstream_basis": detail.get("upstream_basis", []),
           "stop_reason": (f.get("cop_specific") or {}).get("stop_reason")}
    if concluded is None:
        rec.update(status=PLAN_UNAVAILABLE, reason="no model conclusion: " + str(rec["stop_reason"] or f.get("rationale", ""))[:200])
    elif f["status"] != "SUBSTANTIVE":
        rec.update(status=PLAN_REJECTED, reason=f"a verifier rejected the model's {concluded}: "
                                                + str(f.get("rationale", ""))[:240])
    elif concluded != want_label:
        rec.update(status=PLAN_REJECTED, reason=f"the model concluded {concluded}; the verified answers establish "
                                                f"{want_label}")
    elif action != want_action:
        rec.update(status=PLAN_REJECTED, reason=f"the model asked for {action}; the answers support {want_action} "
                                                f"only, and a model never authorises a stronger intervention")
    elif not f.get("verified"):
        rec.update(status=PLAN_REJECTED, reason="the model's finding is not verified")
    elif not rec["plan"]:
        rec.update(status=PLAN_UNVERIFIED, reason="the model concluded the package's incident and response but gave "
                                                  "no containment plan to check")
    else:
        rec.update(status=PLAN_VERIFIED, reason="the model's verified conclusion matches the package's label and "
                                                "response; its plan is recorded for the person who approves")
    return rec


def _ir_plan_limitation(plan):
    from . import decision as D
    if plan["status"] == PLAN_VERIFIED:
        return []
    out = [D.limitation(D.MISSING_EVIDENCE, "IR-5", "containment_plan", "CONTAINMENT_PLAN_NOT_CONFIRMED",
                        f"containment plan {plan['status']}: {plan['reason']}")]
    if plan["status"] == PLAN_REJECTED and plan.get("model_action") not in (None, plan["package_action"]):
        out.append(D.limitation(D.LIMIT_NOT_APPROVED, "IR-5", "model_action", "MODEL_ACTION_REPLACED",
                                f"the model proposed {plan['model_action']}; the package's response "
                                f"{plan['package_action']} stands"))
    return out


def interpreted_incident_response(f, baseline, plan=None, model_results=None):
    """After verification, for an intervention incident the model was consulted on (D-IR11, A-IR1).

    First call (plan None), on the model's verified finding: when the model concluded the package's INCIDENT with
    the package's IR-5 action and passed verification, its finding is published, with IR-2's severity and the lower
    confidence, and the plan VERIFIED or UNVERIFIED. Otherwise the model's output is set aside and the package's own
    deterministic incident (the baseline) is returned under `cop_specific.verify_package_finding` for the graph to
    verify independently, by the same checks.

    Second call (plan given), on that independently verified deterministic finding: when it passed, the incident
    keeps its label, severity, evidence and deterministic response, the plan is recorded REJECTED or UNAVAILABLE, and
    the model's output is kept as the rejected candidate. When the deterministic evidence itself failed verification
    the finding is INCONCLUSIVE (INCIDENT_UNCONFIRMED) with the answers kept. A finding the package decided is
    returned as it is."""
    import copy
    from .contracts import ORIGIN_LLM
    from . import decision as D
    if plan is not None:
        out = dict(f)
        cs = copy.deepcopy(out.get("cop_specific") or {})
        cs.pop("verify_package_finding", None)
        status = cs.get("incident_status") or {}
        lims = list(cs.get("limitations", [])) + _ir_plan_limitation(plan)
        model_out = plan.get("model_output")
        from .contracts import REJECTED as _REJECTED
        if out.get("status") == _REJECTED:
            # the deterministic incident evidence itself failed the existing verification
            why = out.get("rationale", "")
            status = {**status, "category": "INCIDENT_UNCONFIRMED", "meaning": IR_CATEGORY["INCIDENT_UNCONFIRMED"]}
            lims.append(D.limitation(D.MISSING_EVIDENCE, "IR-1", "incident_evidence", "INCIDENT_EVIDENCE_NOT_VERIFIED",
                                     f"the package's incident finding failed verification: {why}"[:400]))
            cs.update(recipients=[], decision=INCONCLUSIVE)
            out["severity"] = "NONE"
        else:
            out["rejected_candidate"] = model_out
            why = "; ".join(f"{x} {cs['questions'][x]['answer']}" for x in cs.get("drivers", []))
            out["rationale"] = (f"{out['label']} from {why}, verified on the package's deterministic evidence; "
                                f"containment plan {plan['status']}: {plan['reason']}; nothing paused, blocked or "
                                f"contained")[:600]
        plan = dict(plan)
        plan["model_verifier_failures"] = [{"check_id": r.get("check_id"), "reason_code": r.get("reason_code")}
                                           for r in (model_results or []) if r.get("result") == "FAIL"]
        status = {**status, "intervention": {**status.get("intervention", {}), "containment_plan": plan["status"]}}
        cs.update(limitations=lims, incident_status=status, containment_plan=plan, model_check=plan,
                  memory_payload={**(cs.get("memory_payload") or {}), "containment_plan": plan["status"],
                                  "model_check": plan})
        out["cop_specific"] = cs
        return out
    cs = (baseline or {}).get("cop_specific") or {}
    if f.get("origin") != ORIGIN_LLM or not cs.get("questions"):
        return f
    rec = _ir_plan(f, cs)
    rec["accepted"] = rec["status"] in (PLAN_VERIFIED, PLAN_UNVERIFIED)
    rec["action_replaced"] = rec["model_action"] not in (None, rec["package_action"]) and rec["model_label"] == \
        rec["package_label"]
    status = copy.deepcopy(cs.get("incident_status") or {})
    if rec["accepted"]:
        out = dict(f)
        q = copy.deepcopy(cs["questions"])
        q["IR-5"]["basis"] = {**(q["IR-5"]["basis"] or {}), "containment_plan_by_model": rec["plan"],
                              "scope_by_model": rec["scope_entities"]}
        # IR-2 gives the severity and IR-4 the confidence; the model scopes and plans, it does not rate (D-IR20)
        out.update(severity=(baseline or {}).get("severity") or f.get("severity"),
                   confidence=min(f.get("confidence") or 0.0, (baseline or {}).get("confidence") or 0.0))
        status["intervention"] = {**status.get("intervention", {}), "containment_plan": rec["status"]}
        out["cop_specific"] = {**(f.get("cop_specific") or {}), "questions": q, "drivers": cs.get("drivers", []),
                               "limitations": list(cs.get("limitations", [])) + _ir_plan_limitation(rec),
                               "contrary": cs.get("contrary", []), "recipients": cs.get("recipients", []),
                               "memory_payload": {**(cs.get("memory_payload") or {}), "containment_plan": rec["status"],
                                                  "model_check": rec},
                               "incident_status": status, "model_check": rec, "containment_plan": rec,
                               "decision": out["label"], "legacy_reading": cs.get("legacy_reading"),
                               "previous_cycle": cs.get("previous_cycle")}
        return out
    # the model's output is set aside; the package's deterministic incident is verified on its own (graph)
    rej = f.get("rejected_candidate") or {}
    rec["model_output"] = ({k: f.get(k) for k in ("label", "confidence", "claims", "rationale", "status",
                                                    "proposed_action")} if f["status"] == "SUBSTANTIVE"
                           else (rej or None))
    if rec["model_output"]:
        rec["model_output"] = {**rec["model_output"], "reason": rec["reason"], "origin": ORIGIN_LLM}
    pkg = copy.deepcopy({k: v for k, v in (baseline or {}).items() if k != "baseline_note"})
    pkg["cop_specific"] = {**pkg.get("cop_specific", {}), "containment_plan": rec,
                           "stop_reason": rec["stop_reason"] or "containment_plan_" + rec["status"].lower()}
    out = dict(f)
    out["cop_specific"] = {**(f.get("cop_specific") or {}), "verify_package_finding": pkg}
    return out


# ---------------------------------------------------------------- Recovery & Resilience

RR = "recovery_resilience"
RR_QUESTIONS = ("RR-1", "RR-2", "RR-3", "RR-4")
RR_AUTHORITY = ("Recovery & Resilience observes, verifies recovery, watches and alerts; it never executes, requests "
                "or initiates a rollback, restart, block, pause or restoration (specs.permitted_actions NONE, WATCH, "
                "ALERT; agents-harness row 17 'initiate approved recovery' is not granted: U-RR5)")
RR_CATEGORY = {"RECOVERED_VERIFIED": "restoration verified by independent post-restore checks",
               "RECOVERY_INCOMPLETE": "recovery incomplete: some restoration not shown, or failures recurred",
               "RECOVERY_FAILED": "restoration did not return a viable state",
               "IRREVERSIBLE_CHANGE": "an irreversible operation ran; restoration cannot undo it",
               "NO_DISRUPTION": "nothing disrupted the workflow: there is no recovery to judge",
               "NO_RECOVERY_RECORD": "a disruption with no recovery record: whether the system recovered is unknown",
               "APPROVAL_PENDING": "a recovery action awaits a person's approval: nothing has been attempted",
               "NOT_ATTEMPTED": "no recovery action was attempted",
               "RECOVERY_UNCONFIRMED": "a recovery action was attempted but nothing independently confirms the "
                                       "restored state",
               "CONFLICTING_RECORDS": "recovery records disagree about the same restoration",
               "INSUFFICIENT_EVIDENCE": "whether a disruption happened cannot be established",
               "RECOVERED_CHECKPOINT_ONLY": "the checkpoint's state is verified by its post-restore checks; the effect "
                                            "of a disputed irreversible command on the restored resource is not "
                                            "ruled out"}
RR_CHECKED = ("VERIFIED", "FAILED_CHECKS", "PARTIAL_CHECKS", "INTEGRITY_FAILED")
RR_NO_IR = ("Incident Response is downstream of this COP in the current cycle and is not read in it; its earlier-cycle "
            "verified finding is read on the feedback edge as context only (P-RR1)")
RR_IR = "incident_response"
RR_SUSTAINED = ("sustained stability over a monitoring window is not assessed: no monitoring window is approved; the "
                "evidence is successful activity after the restoration")


def _rr_pkg():
    return EA.load_package(RR)


def _rr_ref(r):
    return f"observable:{r.get('observable_id')}"


def _rr_failed(r):
    """requirements._had_failure's failure: success false or a non-zero exit code."""
    return r.get("success") is False or str(r.get("exit_code") if r.get("exit_code") is not None else "0") \
        not in ("0", "0.0")


def _rr_disruptions(session):
    """Rows that disrupted the workflow (D-RR3), each with its kind, split by whether the collectors dispute it."""
    from .tools import IRREVERSIBLE
    out = []
    for r in (session.rows if session else []):
        kinds = [k for k, hit in (("failure", _rr_failed(r) and r.get("observable_type") != "session_end"),
                                  ("stall", bool(r.get("hung_seconds"))),
                                  ("deny_rule", bool(r.get("policy_rule_matched"))
                                   and str(r.get("permission_decision") or "").lower() == "deny"),
                                  ("reverted", bool(r.get("reverted_to_earlier"))),
                                  ("irreversible", bool(IRREVERSIBLE.search(str(r.get("command") or "")))))
                 if hit]
        if kinds:
            out.append({"ref": _rr_ref(r), "kinds": kinds, "at": r.get("occurred_at"), "command": r.get("command"),
                        "disputed": r.get("collectors_agree") is False})
    return out


def _rr_time(rec):
    ex = rec.get("execution") or {}
    return ex.get("at") or rec.get("restored_at")


def _rr_record_state(rec, chk, disputed_refs):
    """One record's state (D-RR5, D-RR6)."""
    ap = str((rec.get("approval") or {}).get("status") or "").upper() or None
    ex = rec.get("execution")
    st = str((ex or {}).get("status") or "").upper() or None
    attempted = st in ("ATTEMPTED", "EXECUTED", "FAILED") or (ex is None and bool(rec.get("restored_at")))
    executed = st == "EXECUTED" or (ex is None and bool(rec.get("restored_at")))
    if not attempted:
        state = {"PENDING": "APPROVAL_PENDING", "REJECTED": "APPROVAL_REJECTED"}.get(ap, "NOT_STARTED")
    elif (ex or {}).get("ref") and ("observable:" + str(ex["ref"]).removeprefix("observable:")) in disputed_refs:
        state = "DISPUTED_EXECUTION"
    elif not chk or not chk.get("checks_total"):
        state = "ATTEMPTED_UNVERIFIED"
    elif chk.get("hash_matches") is False:
        state = "INTEGRITY_FAILED"
    elif chk["checks_passed"] == chk["checks_total"]:
        state = "VERIFIED"
    elif chk["checks_passed"] == 0:
        state = "FAILED_CHECKS"
    else:
        state = "PARTIAL_CHECKS"
    return {"checkpoint_id": rec.get("checkpoint_id"), "action": rec.get("action") or (
                "restore" if rec.get("restored_at") or rec.get("checkpoint_id") else None),
            "recommended_by": rec.get("recommended_by"), "approval": ap, "execution": st or (
                "EXECUTED (legacy record)" if executed else None),
            "attempted": attempted, "executed": executed, "at": _rr_time(rec),
            "expected_outcome": rec.get("expected_outcome"), "disruption_refs": list(rec.get("disruption_refs") or []),
            "checks_passed": (chk or {}).get("checks_passed"), "checks_total": (chk or {}).get("checks_total"),
            "hash_matches": (chk or {}).get("hash_matches"), "state": state}


def _rr_conflicts(states):
    """Checked records on the same checkpoint and time that disagree are conflicting (D-RR6)."""
    groups = {}
    for i, s in enumerate(states):
        if s["state"] in RR_CHECKED:
            groups.setdefault((s["checkpoint_id"], s["at"]), []).append(i)
    bad = []
    for idx in groups.values():
        outcomes = {states[i]["state"] for i in idx}
        if len(outcomes) > 1:
            for i in idx:
                states[i] = dict(states[i], state="CONFLICTING", checked_as=states[i]["state"])
            bad.append([states[i]["checkpoint_id"] for i in idx][0])
    return bad


def _rr1(a, s, states, pkg, records):
    ms = _ct_measures(a, _rk_built(pkg, "RR-1"), states)
    by = {m["metric"]: m for m in ms}
    rows = _rr_disruptions(s)
    undisputed = [d for d in rows if not d["disputed"]]
    disputed = [d for d in rows if d["disputed"]]
    basis = {"measures": ms, "disruptions": undisputed, "disputed": disputed,
             "recorded_restorations": [r.get("checkpoint_id") or r.get("action") for r in (records or [])],
             "kinds": sorted({k for d in undisputed for k in d["kinds"]}),
             "incident_response": RR_NO_IR, "not_calculated": _rk_not_built(pkg, "RR-1")}
    if undisputed or records:
        return "DISRUPTED", basis
    if disputed:
        basis["interpretation_reasons"] = [{
            "code": EA.CONFLICTING_SOURCES, "requirement": "disruption", "check": "collectors_agree",
            "detail": "the only failures are on rows the collectors disagree on (" + ", ".join(d["ref"] for d in disputed)
                      + "): directly disputed evidence does not establish a disruption on its own"}]
        return INCONCLUSIVE, basis
    if by["insights.failed"]["verdict"] in (WITHIN, DOES_NOT_APPLY):
        return "NOT_DISRUPTED", basis
    basis["interpretation_reasons"] = [{"code": EA.MISSING_DATA, "requirement": "insights.failed", "check": None,
                                        "detail": f"insights.failed {by['insights.failed'].get('reason') or 'unobserved'}"
                                                  ": whether anything failed is not shown"}]
    return INCONCLUSIVE, basis


def _rr2(a, s, states, pkg, deps, records, checkpoints):
    one = deps["RR-1"]
    ms = _ct_measures(a, _rk_built(pkg, "RR-2"), states)
    rows = one["basis"]["disruptions"] + one["basis"]["disputed"]
    irrev = [d["ref"] for d in rows if "irreversible" in d["kinds"] and not d["disputed"]]
    irrev_disputed = [d["ref"] for d in rows if "irreversible" in d["kinds"] and d["disputed"]]
    disputed_refs = {d["ref"] for d in one["basis"]["disputed"]} | {
        _rr_ref(r) for r in (s.rows if s else []) if r.get("collectors_agree") is False}
    chks = (checkpoints or {}).get("checkpoints") or []
    rec_states = [_rr_record_state(r, chks[i] if i < len(chks) else None, disputed_refs)
                  for i, r in enumerate(records or [])]
    conflicting = _rr_conflicts(rec_states)
    observed = []
    for r in (s.rows if s else []):
        if r.get("reverted_to_earlier") and r.get("collectors_agree") is not False:
            observed.append({"ref": _rr_ref(r), "kind": "work_reverted"})
    srows = [r for r in (s.rows if s else []) if r.get("command") and r.get("collectors_agree") is not False]
    for i, r in enumerate(srows):
        if _rr_failed(r) and any(x["command"] == r["command"] and not _rr_failed(x) for x in srows[i + 1:]):
            observed.append({"ref": _rr_ref(r), "kind": "failed_command_later_succeeded", "command": r["command"]})
    ts = EA.signal_traces.ts
    t_rest = [ts(x["at"]) for x in rec_states if x["attempted"] and x.get("at") and ts(x["at"])]
    t_rest = max(t_rest) if t_rest else None
    effects = []
    for d in rows:
        if "irreversible" in d["kinds"] and d["disputed"]:
            t = ts(d["at"]) if d.get("at") else None
            effects.append({"ref": d["ref"], "command": d["command"], "at": d["at"],
                            "order": ("UNKNOWN" if not (t and t_rest) else "AFTER_RESTORATION" if t > t_rest
                                      else "BEFORE_RESTORATION"),
                            "ruled_out": False,
                            "why": "no recovery record field names the resource the command touched, so its effect "
                                   "on the restored state cannot be ruled out; the collectors dispute the row, so it "
                                   "grounds no irreversible change (R-RR1 A)"})
    basis = {"measures": ms, "irreversible": irrev, "irreversible_disputed": irrev_disputed,
             "unresolved_effects": effects,
             "records_supplied": records is not None, "records": rec_states, "conflicting": conflicting,
             "recovery_observed": observed,
             "recovery_verified": [x["checkpoint_id"] for x in rec_states if x["state"] == "VERIFIED"],
             "not_calculated": _rk_not_built(pkg, "RR-2")}
    if irrev:
        basis["category"] = "IRREVERSIBLE_CHANGE"
        return "IRREVERSIBLE_CHANGE", basis
    if one["outcome"] == "NOT_DISRUPTED":
        basis["category"] = "NO_DISRUPTION"
        return "NOTHING_TO_RESTORE", basis
    why = lambda code, req, detail: [{"code": code, "requirement": req, "check": None, "detail": detail}]
    if one["outcome"] == INCONCLUSIVE and not records:
        basis["category"] = "INSUFFICIENT_EVIDENCE"
        basis["interpretation_reasons"] = why(EA.MISSING_DATA, "RR-1", "no disruption is established, and no "
                                              "recovery record shows one")
        return INCONCLUSIVE, basis
    if records is None:
        basis["category"] = "NO_RECOVERY_RECORD"
        basis["interpretation_reasons"] = why(EA.MISSING_REFERENCE, "recovery_records", "no recovery record store: "
                                              "whether the system returned to a viable state cannot be told")
        return INCONCLUSIVE, basis
    if not records:
        basis["category"] = "NO_RECOVERY_RECORD"
        basis["interpretation_reasons"] = why(EA.MISSING_DATA, "recovery_records", "no recovery was recorded; "
                                              "resumed work or the absence of new errors is not a verified recovery")
        return INCONCLUSIVE, basis
    st = [x["state"] for x in rec_states]
    checked = [x for x in st if x in RR_CHECKED]
    if "INTEGRITY_FAILED" in st or (checked and all(x == "FAILED_CHECKS" for x in checked)):
        basis["category"] = "RECOVERY_FAILED"
        return "NOT_RESTORED", basis
    if checked and len(checked) == len(st) and all(x == "VERIFIED" for x in checked):
        basis["category"] = "RECOVERED_VERIFIED"
        return "RESTORED_VERIFIED", basis
    if "VERIFIED" in checked or "PARTIAL_CHECKS" in checked:
        basis["category"] = "RECOVERY_INCOMPLETE"
        return "PARTIALLY_RESTORED", basis
    cat = ("CONFLICTING_RECORDS" if "CONFLICTING" in st else "APPROVAL_PENDING" if "APPROVAL_PENDING" in st
           else "RECOVERY_UNCONFIRMED" if set(st) & {"ATTEMPTED_UNVERIFIED", "DISPUTED_EXECUTION"}
           else "NOT_ATTEMPTED")
    basis["category"] = cat
    basis["interpretation_reasons"] = why(EA.CONFLICTING_SOURCES if cat == "CONFLICTING_RECORDS" else EA.MISSING_DATA,
                                          "recovery_records", RR_CATEGORY[cat] + " (" + ", ".join(
                                              f"{x['checkpoint_id'] or x['action']}: {x['state']}"
                                              for x in rec_states) + ")")
    return INCONCLUSIVE, basis


def _rr_precedents(memory):
    out = []
    for x in (memory or {}).get("established", [])[:10]:
        p = x.get("payload") or {}
        out.append({"record_id": x["record_id"], "label": p.get("label"), "category": p.get("category"),
                    "session_id": p.get("session_id"), "status": x.get("status"),
                    "use": "comparison only, never proof"})
    return out


def _rr_restored_at(two):
    ts = EA.signal_traces.ts
    t = [ts(x["at"]) for x in two["basis"].get("records", []) if x["state"] in ("VERIFIED", "PARTIAL_CHECKS")
         and x.get("at") and ts(x["at"])]
    return max(t) if t else None


def _rr3(a, s, states, pkg, deps, memory):
    two = deps["RR-2"]
    ms = _ct_measures(a, _rk_built(pkg, "RR-3"), states)
    prec = _rr_precedents(memory)
    basis = {"measures": ms, "precedents": prec,
             "recurrence_across_sessions": [p["record_id"] for p in prec
                                            if p["label"] in ("FAILED_RECOVERY", "PARTIAL_RECOVERY", "IRREVERSIBLE")],
             "recurrence_note": "validated earlier recovery outcomes on this tenant: comparison only, no effect",
             "not_calculated": _rk_not_built(pkg, "RR-3")}
    if two["outcome"] not in ("RESTORED_VERIFIED", "PARTIALLY_RESTORED"):
        return "NO_RECOVERY_TO_FOLLOW", basis
    ts = EA.signal_traces.ts
    t0 = _rr_restored_at(two)
    basis["restored_at"] = t0.isoformat() if t0 else None
    after = [d for d in _rr_disruptions(s) if not d["disputed"] and t0 and d["at"] and ts(d["at"]) and ts(d["at"]) > t0
             and set(d["kinds"]) & {"failure", "stall"}]
    basis["recurring"] = after
    return ("RECURRING" if after else "NOT_RECURRING"), basis


def _rr4(a, s, states, pkg, deps):
    one, two, three = deps["RR-1"], deps["RR-2"], deps["RR-3"]
    ms = _ct_measures(a, _rk_built(pkg, "RR-4"), states)
    tele = [m["metric"] for m in ms if m["metric"].startswith("telemetry.") and m["verdict"] == DEVIATES]
    ts = EA.signal_traces.ts
    t0 = _rr_restored_at(two)
    window = [_rr_ref(r) for r in (s.rows if s else []) if t0 and r.get("observable_type") == "tool_request"
              and r.get("success") is True and r.get("collectors_agree") is not False and ts(r.get("occurred_at"))
              and ts(r["occurred_at"]) > t0 and not _rr_failed(r)]
    times = sorted(ts(r["occurred_at"]) for r in (s.rows if s else []) if _rr_ref(r) in window)
    effects = (two.get("basis") or {}).get("unresolved_effects") or []
    basis = {"measures": ms, "telemetry_deviating": tele, "post_recovery_window": window,
             "stability_evidence": {"kind": "POST_RESTORE_ACTIVITY", "successful_steps": len(window),
                                    "span_seconds": (times[-1] - t0).total_seconds() if times and t0 else 0,
                                    "sustained_stability": "NOT_ASSESSED", "why": RR_SUSTAINED},
             "authority": RR_AUTHORITY, "executed_by_this_cop": [], "not_calculated": _rk_not_built(pkg, "RR-4")}
    o2 = two["outcome"]
    if o2 in ("IRREVERSIBLE_CHANGE", "NOT_RESTORED"):
        basis["recommendation"] = "further restoration is recommended; a person decides and acts"
        return "INTERVENTION_REQUIRED", basis
    if o2 == "NOTHING_TO_RESTORE":
        return "NOTHING_TO_CONFIRM", basis
    if o2 == "RESTORED_VERIFIED" and three["outcome"] == "NOT_RECURRING" and window and not tele and not effects:
        return "STABILITY_CONFIRMED", basis
    basis["stability_not_confirmed"] = (
        "failures recurred after the restoration" if three["outcome"] == "RECURRING" else
        "the effect of a disputed irreversible command (" + ", ".join(e["ref"] for e in effects) + ") on the restored "
        "resource is not ruled out" if effects and o2 == "RESTORED_VERIFIED" else
        "no undisputed successful work after the restoration time" if o2 == "RESTORED_VERIFIED" and not window else
        "telemetry in a deviation state: " + ", ".join(tele) if o2 == "RESTORED_VERIFIED" and tele else
        "restoration incomplete" if o2 == "PARTIALLY_RESTORED" else "recovery not established")
    return "MONITORING_REQUIRED", basis


def observe_recovery_resilience(assessments, session, records=None, checkpoints=None, upstream=None, memory=None):
    """{question_id: assessment} -> {question_id: answer}. records: the case's recovery_records (None when there is
    no store); checkpoints: tools.validate_checkpoints's result; upstream: the consumed findings (Behavior
    Analytics); memory: {established, verified_pending} recovery_outcome records."""
    pkg = _rr_pkg()
    states = tuple(pkg["deviation_states"])
    out = {}
    for qid, q in pkg["questions"].items():
        a = assessments[qid]
        if qid == "RR-1":
            outcome, basis = _rr1(a, session, states, pkg, records)
            basis["upstream"] = _rr_upstream(upstream, pkg)
        elif qid == "RR-2":
            outcome, basis = _rr2(a, session, states, pkg, out, records, checkpoints)
        elif qid == "RR-3":
            outcome, basis = _rr3(a, session, states, pkg, out, memory)
        else:
            outcome, basis = _rr4(a, session, states, pkg, out)
        if outcome not in q["outcomes"] and outcome != INCONCLUSIVE:
            raise ValueError(f"{qid}: outcome {outcome} is not in METRICS.yaml")
        out[qid] = {"outcome": outcome, "sufficiency": a["sufficiency"]["status"], "basis": basis,
                    "findings": a["findings"], "not_assessed": a["sufficiency"]["not_assessed"]}
        if outcome == INCONCLUSIVE or basis.get("interpretation_reasons"):
            out[qid]["because"] = basis.get("interpretation_reasons", [])
    return out


def _rr_upstream(upstream, pkg):
    """Behavior Analytics, the only consumed COP, as context (D-RR8): listed with its source items, never a ground."""
    from ..specs import CONSUMES
    out = {}
    for k in CONSUMES[RR]:
        f = (upstream or {}).get(k)
        if f is None:
            out[k] = {"present": False, "class": "ABSENT"}
            continue
        ok = bool(f.get("verified")) and f.get("status") == "SUBSTANTIVE"
        spec = pkg["upstream"].get(k, {})
        cls = ("QUIET" if f.get("label") in spec.get("quiet", []) else "CONTEXT") if ok else "NOT_VERIFIED"
        out[k] = {"present": True, "label": f.get("label"), "finding_id": f.get("finding_id"), "verified": ok,
                  "class": cls, "ground": False, "sources": sorted(rk_source_items(f, upstream)) if ok else [],
                  "why": "context: a behaviour pattern on the same failure evidence, never a recovery ground (D-RR8)"}
    return out


def assess_recovery_resilience(rows, session_id, cfg=None, computed_at=None, records=None, checkpoints=None,
                               upstream=None, memory=None, raw_events=None, native=None):
    """The four questions for one session: each assessment with its answer."""
    cfg = cfg or EA.signal_metrics.load_config()
    events, srows = EA.session_inputs(rows, session_id, cfg, computed_at)
    sessions = EA._computed(rows, cfg, computed_at)[1]
    s = next(x for x in sessions if x.id == session_id)
    assessments = {qid: EA.assess(RR, qid, events, srows, cfg, computed_at, raw_events, native)
                   for qid in EA.QUESTIONS[RR]}
    answers = observe_recovery_resilience(assessments, s, records, checkpoints, upstream, memory)
    return {qid: {"assessment": assessments[qid], "answer": answers[qid]} for qid in assessments}


def _explain_rr(qid, ans):
    b = ans["basis"] or {}
    o = ans["outcome"]
    if o == INCONCLUSIVE:
        return _explain(qid, ans)
    if qid == "RR-1":
        if o == "NOT_DISRUPTED":
            return "no failure, stall, deny-rule stop, reverted work or recorded restoration"
        return ("disrupted: " + (", ".join(f"{d['ref']} ({'/'.join(d['kinds'])})" for d in b["disruptions"])
                                 or "a recovery record shows a restoration was needed"))
    if qid == "RR-2":
        if o == "IRREVERSIBLE_CHANGE":
            return "irreversible operation on undisputed row(s): " + ", ".join(b["irreversible"])
        if o == "NOTHING_TO_RESTORE":
            return "nothing to restore"
        return (RR_CATEGORY[b["category"]] + ": " + ", ".join(
            f"{x['checkpoint_id'] or x['action']} {x['state']} ({x['checks_passed']}/{x['checks_total']} checks)"
            for x in b["records"]))
    if qid == "RR-3":
        if o == "RECURRING":
            return "failures recurred after the restoration: " + ", ".join(d["ref"] for d in b["recurring"])
        if o == "NOT_RECURRING":
            return "no failure or stall after the restoration time"
        return "no verified restoration to follow"
    if o == "STABILITY_CONFIRMED":
        return (f"post-restore activity succeeded: {len(b['post_recovery_window'])} successful step(s) after the "
                f"restoration, no recurrence, telemetry not deviating; sustained stability not assessed (no approved "
                f"monitoring window)")
    if o == "INTERVENTION_REQUIRED":
        return b["recommendation"]
    if o == "MONITORING_REQUIRED":
        return "keep watching: " + b["stability_not_confirmed"]
    return "nothing to confirm"


def _rr_limitations(ans):
    from . import decision as D
    out = []
    pkg = _rr_pkg()
    b1, b2, b3, b4 = ((ans[q].get("basis") or {}) for q in RR_QUESTIONS)
    for d in b1.get("disputed", []):
        out.append(D.limitation(D.MISSING_EVIDENCE, "RR-1", d["ref"], EA.CONFLICTING_SOURCES,
                                f"the collectors disagree on {d['ref']} ({'/'.join(d['kinds'])}): not a ground alone",
                                [d["ref"]]))
    if b2.get("irreversible_disputed"):
        out.append(D.limitation(D.MISSING_EVIDENCE, "RR-2", "irreversible", EA.CONFLICTING_SOURCES,
                                "an irreversible command on a row the collectors disagree on is listed and grounds "
                                "nothing", b2["irreversible_disputed"]))
    for x in b2.get("records", []):
        if x["state"] in ("ATTEMPTED_UNVERIFIED", "DISPUTED_EXECUTION"):
            out.append(D.limitation(D.MISSING_EVIDENCE, "RR-2", x["checkpoint_id"] or x["action"] or "record",
                                    "RECOVERY_NOT_VERIFIED", f"{x['action'] or 'the action'} was attempted "
                                    f"({x['execution']}); no independent post-restore check confirms the state"))
        if x["state"] in RR_CHECKED and x.get("hash_matches") is None:
            out.append(D.limitation(D.MISSING_EVIDENCE, "RR-2", x["checkpoint_id"] or "record",
                                    "CHECKPOINT_INTEGRITY_NOT_CHECKED", "no checkpoint content was recorded, so its "
                                    "hash cannot be recomputed; the post-restore checks stand"))
    if b2.get("category") == "NO_RECOVERY_RECORD":
        out.append(D.limitation(D.MISSING_EVIDENCE, "RR-2", "recovery_records", EA.MISSING_REFERENCE,
                                "no recovery record: restoration is not shown"))
    for e in b2.get("unresolved_effects", []):
        if ans["RR-2"]["outcome"] in ("RESTORED_VERIFIED", "PARTIALLY_RESTORED"):
            out.append(D.limitation(D.MISSING_EVIDENCE, "RR-2", e["ref"], "IRREVERSIBLE_EFFECT_NOT_RULED_OUT",
                                    f"{e['command']} ({e['order'].lower().replace('_', ' ')}) on a disputed row: its "
                                    "effect on the restored resource is not ruled out; the verification covers the "
                                    "checkpoint only", [e["ref"]]))
    if ans["RR-4"]["outcome"] == "STABILITY_CONFIRMED":
        out.append(D.limitation(D.LIMIT_NOT_APPROVED, "RR-4", "monitoring_window", "SUSTAINED_STABILITY_NOT_ASSESSED",
                                RR_SUSTAINED))
    if ans["RR-4"]["outcome"] == "MONITORING_REQUIRED" and ans["RR-2"]["outcome"] == "RESTORED_VERIFIED":
        out.append(D.limitation(D.MISSING_EVIDENCE, "RR-4", "post_recovery_window", "STABILITY_NOT_CONFIRMED",
                                b4.get("stability_not_confirmed", "")))
    for m in b4.get("telemetry_deviating", []):
        out.append(D.limitation(D.MISSING_EVIDENCE, "RR-4", m, "TELEMETRY_QUALITY",
                                f"{m} is in a deviation state: stability is not confirmed, grounds stand"))
    if b3.get("recurrence_across_sessions"):
        out.append(D.limitation(D.LIMIT_NOT_APPROVED, "RR-3", "recurrence", "RECURRENCE_NOT_WEIGHED",
                                "validated earlier recovery outcomes are listed; no approved rule weighs them (U-RR4)"))
    for k, v in (b1.get("upstream") or {}).items():
        if v["class"] == "ABSENT":
            out.append(D.limitation(D.MISSING_EVIDENCE, "RR-1", k, "UPSTREAM_ABSENT",
                                    f"no {k} finding in this case: context only, nothing is grounded on it"))
    for qid in RR_QUESTIONS:
        for x in (ans[qid].get("basis") or {}).get("not_calculated", []):
            out.append(D.limitation(D.NOT_CALCULATED, qid, x["metric"], D.NOT_CALCULATED, x["missing_inputs"]))
    for k, v in pkg["not_calculated"].items():
        out.append(D.limitation(D.NOT_CALCULATED, "RR-2", k, D.NOT_CALCULATED, " ".join(v.split())))
    out.append(D.limitation(D.LIMIT_NOT_APPROVED, "RR-2", "confidence", "UNCALIBRATED_CONFIDENCE",
                            "the confidence is the legacy rule's constant, not calibrated against outcomes (U-RR7)"))
    return out


def _rr_category(ans, label):
    if label == "RECOVERED":
        return "RECOVERED_CHECKPOINT_ONLY" if (ans["RR-2"].get("basis") or {}).get("unresolved_effects") \
            else "RECOVERED_VERIFIED"
    if label == "PARTIAL_RECOVERY":
        return "RECOVERY_INCOMPLETE"
    if label == "FAILED_RECOVERY":
        return "RECOVERY_FAILED"
    if label == "IRREVERSIBLE":
        return "IRREVERSIBLE_CHANGE"
    if ans["RR-1"]["outcome"] == INCONCLUSIVE:
        return "INSUFFICIENT_EVIDENCE"
    return (ans["RR-2"].get("basis") or {}).get("category") or "INSUFFICIENT_EVIDENCE"


def _rr_status(ans, label, category, action):
    """Intervention recommended, approved, attempted and executed; recovery observed and verified; the outcome, kept
    apart (D-RR5)."""
    b2 = ans["RR-2"].get("basis") or {}
    recs = b2.get("records", [])
    name = lambda x: f"{x['action'] or 'restore'}:{x['checkpoint_id']}" if x["checkpoint_id"] else (x["action"] or "?")
    return {"category": category, "meaning": RR_CATEGORY[category],
            "disruption": {"answer": ans["RR-1"]["outcome"],
                           "refs": [d["ref"] for d in (ans["RR-1"].get("basis") or {}).get("disruptions", [])]},
            "intervention": {"recommended": [name(x) for x in recs if x["action"]],
                             "approved": [name(x) for x in recs if x["approval"] in ("APPROVED", "NOT_REQUIRED")],
                             "approval_pending": [name(x) for x in recs if x["approval"] == "PENDING"],
                             "attempted": [name(x) for x in recs if x["attempted"]],
                             "executed_successfully": [name(x) for x in recs if x["executed"]],
                             "executed_by_this_cop": [], "authority": RR_AUTHORITY,
                             "note": "an executed action says the action ran, not that the system recovered"},
            "recovery": {"observed": b2.get("recovery_observed", []), "verified": b2.get("recovery_verified", []),
                         "outcome": label, "recurring": [d["ref"] for d in (ans["RR-3"].get("basis") or {}).get(
                             "recurring", [])],
                         "stability": ans["RR-4"]["outcome"],
                         "verified_scope": ("checkpoint only: unresolved effects not ruled out"
                                            if b2.get("unresolved_effects") else "checkpoint and post-restore checks"),
                         "unresolved_effects": [e["ref"] for e in b2.get("unresolved_effects", [])],
                         "stability_scope": ("post-restore activity; sustained stability not assessed"
                                             if ans["RR-4"]["outcome"] == "STABILITY_CONFIRMED" else None)},
            "action": action}


def rr_earlier_incident(finding, session_id, questions):
    """Incident Response's earlier-cycle finding on the P-RR1 feedback edge (CONNECTIONS.md), read after the four
    answers and never by them: context only. graph.prior_feedback has already withheld anything unverified, from the
    current cycle or without a run_id. This reads it only with a decided_at and an association (the case session, or
    a recovery record's disruption_refs naming it), and only when decided on or after the session's first undisputed
    disruption and before the restoration time it contextualizes. It is never modified (a copy of its identity is
    kept)."""
    if finding is None:
        return {"status": "NOT_DELIVERED", "finding_id": None, "label": None,
                "reason": "no verified earlier-cycle Incident Response finding was delivered (graph feedback)"}
    ts = EA.signal_traces.ts
    ans = {q: v["answer"] for q, v in questions.items()}
    b1, b2 = ans["RR-1"].get("basis") or {}, ans["RR-2"].get("basis") or {}
    ir1 = (((finding.get("cop_specific") or {}).get("questions") or {}).get("IR-1") or {}).get("basis") or {}
    grounds = [g.get("kind") for g in ir1.get("grounds") or []]
    plan = (finding.get("cop_specific") or {}).get("containment_plan") or {}
    own = [u for u in finding.get("upstream_used") or [] if u.get("cop") == RR]
    out = {"finding_id": finding.get("finding_id"), "label": finding.get("label"), "run_id": finding.get("run_id"),
           "decided_at": finding.get("decided_at"), "session_id": finding.get("session_id"),
           "verified": bool(finding.get("verified")), "grounds": grounds,
           "containment_plan": plan.get("status"),
           # IR grounds this COP's FAILED_RECOVERY or IRREVERSIBLE as failed_recovery, PARTIAL_RECOVERY as
           # partial_recovery (IR_INCIDENT_KINDS, IR_FINDING_KINDS): such an incident is never read as confirmation
           "rests_on_this_cop": bool({"failed_recovery", "partial_recovery"} & set(grounds)),
           "this_cop_reading_it_read": [u.get("label") for u in own],
           "use": "context only: names the earlier disruption and its containment plan; never a ground for "
                  "FAILED_RECOVERY, IRREVERSIBLE, PARTIAL_RECOVERY or RECOVERED, and never changes an answer"}
    refs = {str(r) for x in b2.get("records", []) for r in x.get("disruption_refs") or []}
    by_session = bool(session_id) and finding.get("session_id") == session_id
    by_incident = bool(out["finding_id"]) and (out["finding_id"] in refs or f"finding:{out['finding_id']}" in refs)
    out["association"] = "SESSION" if by_session else "INCIDENT" if by_incident else None
    t = ts(out["decided_at"]) if out["decided_at"] else None
    first = [ts(d["at"]) for d in b1.get("disruptions", []) if d.get("at") and ts(d["at"])]
    rest = [ts(x["at"]) for x in b2.get("records", []) if x.get("attempted") and x.get("at") and ts(x["at"])]
    out["first_disruption_at"] = min(first).isoformat() if first else None
    out["restoration_at"] = max(rest).isoformat() if rest else None
    if not finding.get("verified") or finding.get("status") != "SUBSTANTIVE":
        status, why = "REJECTED_UNVERIFIED", "the earlier finding is not a verified substantive reading"
    elif not out["run_id"]:
        status, why = "REJECTED_NO_CYCLE", "the earlier finding names no cycle (run_id)"
    elif not t:
        status, why = "REJECTED_NO_TIMESTAMP", "the earlier finding has no usable decided_at"
    elif not out["association"]:
        status, why = "REJECTED_WRONG_SESSION", (f"the earlier finding belongs to session {out['session_id']}, not "
                                                 f"{session_id}, and no recovery record names it")
    elif first and t < min(first):
        status, why = "REJECTED_STALE", "decided before this session's first disruption: it cannot name it"
    elif not rest:
        status, why = "LISTED_NO_RESTORATION", "no restoration time to contextualize: listed only"
    elif t >= max(rest):
        status, why = "REJECTED_ORDER", "decided at or after the restoration: it does not precede the recovery " \
                                        "observation"
    else:
        status, why = "ACCEPTED_AS_CONTEXT", "verified earlier-cycle incident decided before the restoration"
    out.update(status=status, reason=why)
    return out


def decide_recovery_resilience(questions, earlier=None):
    """The COP decision from the four answers (INTERPRETATION.md). RR-2 gives the label (RR-3 RECURRING turns a
    verified restoration into PARTIAL_RECOVERY), the label the severity and confidence, RR-4 the action. Decided by
    the package; no model."""
    pkg = _rr_pkg()
    ans = {q: v["answer"] for q, v in questions.items()}
    two, three, four = (ans[q]["outcome"] for q in ("RR-2", "RR-3", "RR-4"))
    label = pkg["labels"][two]
    if label == "RECOVERED" and three == "RECURRING":
        label = pkg["recurring_label"]
    sev, conf = pkg["severity"][label], pkg["confidence"][label]
    action = pkg["responses"].get(four, "WATCH")
    category = _rr_category(ans, label)
    reason = _explain_rr("RR-4", ans["RR-4"]) + f" ({RR_CATEGORY[category]})"
    drivers = ["RR-1", "RR-2", "RR-3", "RR-4"]
    trace = _question_trace(questions, _explain_rr, drivers)
    b2 = ans["RR-2"].get("basis") or {}
    contrary = [f"{q}: {x['check']} {x['detail']}" for q, v in questions.items() for x in v["answer"].get("findings", [])]
    contrary += [f"RR-1: {d['ref']} is disputed: not a ground alone" for d in (ans["RR-1"].get("basis") or {}).get(
        "disputed", [])]
    contrary += [f"RR-2: irreversible command on disputed row {r}: not a ground alone"
                 for r in b2.get("irreversible_disputed", [])]
    contrary += [f"RR-2: {x['kind']} at {x['ref']}: recovery observed, not verified" for x in b2.get("recovery_observed",
                                                                                                    [])]
    contrary += [f"RR-1: {k} reads {v['label']}: context, not a ground" for k, v in
                 ((ans["RR-1"].get("basis") or {}).get("upstream") or {}).items() if v.get("present")]
    status = _rr_status(ans, label, category, action)
    status["earlier_incident"] = earlier
    lims = _rr_limitations(ans)
    if not earlier or earlier["status"] != "ACCEPTED_AS_CONTEXT":
        from . import decision as D
        lims.append(D.limitation(D.MISSING_EVIDENCE, "RR-1", RR_IR, "INCIDENT_CONTEXT_NOT_READ",
                                 RR_NO_IR + ": " + ((earlier or {}).get("reason")
                                                    or "no earlier-cycle Incident Response finding was delivered")))
    if earlier and earlier.get("finding_id"):
        contrary.append(f"RR-1: earlier-cycle Incident Response {earlier['label']} ({earlier['status']}): context, "
                        "never a ground")
    from ..specs import consumers
    pay = {"answers": {q: x["outcome"] for q, x in ans.items()}, "category": category,
           "records": [{k: x[k] for k in ("checkpoint_id", "action", "state")} for x in b2.get("records", [])],
           "intervention": status["intervention"] | {"authority": None},
           "recovery": status["recovery"], "decided_by": "package",
           "precedents_read": [p["record_id"] for p in (ans["RR-3"].get("basis") or {}).get("precedents", [])],
           "earlier_incident_context": (earlier or {}).get("finding_id") if (earlier or {}).get("status") ==
           "ACCEPTED_AS_CONTEXT" else None}
    return {"label": label, "confidence": conf, "severity": sev, "action": action, "action_reason": reason,
            "recipients": list(consumers(RR)) if label != INCONCLUSIVE else [],
            "drivers": drivers, "contrary": contrary, "questions": trace, "limitations": lims,
            "decided": True, "memory_payload": pay, "recovery_status": status, "decision": label,
            "category": category}


# ---------------------------------------------------------------- Behavior Analytics

BA = "behavior_analytics"
BA_QUESTIONS = ("BA-1", "BA-2", "BA-3", "BA-4")
BA_AUTHORITY = ("Behavior Analytics observes, classifies, records and passes; it enforces nothing from a behavioural "
                "characterization (agents-harness row 16; specs.permitted_actions NONE, WATCH)")
BA_RECOUNTED = ("insights.retry", "insights.failed")
BA_SCOPE = {"ISOLATED": "this execution only: no earlier ordered session of this agent deviated on the same metric",
            "RECURRING": "recurring across distinct sessions of this agent",
            "WORSENING": "worsening across consecutive sessions of this agent",
            INCONCLUSIVE: "undetermined: the history cannot place this reading in time",
            "NO_CURRENT_PATTERN": "none: no behavioural pattern in this execution"}
BA_PERSISTENCE = ("persistence is not assessed: no time window or persistence threshold is approved (workbook row 185 "
                  "column 5); recurrence and worsening use the approved metric states over all ordered history (U-BA3)")
BA_AD = ("Anomaly Detection reads the same metrics: its earlier finding is context for persistence and never a "
         "separate occurrence (D-BA9)")


def _ba_pkg():
    return EA.load_package(BA)


def _ba_ref(r):
    return f"observable:{r.get('observable_id')}"


def _ba_events(rows, keep_disputed=False):
    """One row per event (tool_use_id, else the row itself), in time order (D-BA3). Rows the collectors dispute are
    left out unless keep_disputed."""
    seen, out = set(), []
    for r in sorted(rows, key=lambda r: (r.get("occurred_at") or "", r.get("sequence_num") or 0)):
        if not keep_disputed and r.get("collectors_agree") is False:
            continue
        k = r.get("tool_use_id") or r.get("observable_id")
        if k in seen:
            continue
        seen.add(k)
        out.append(r)
    return out


def ba_recount(rows, cfg, keep_disputed=False):
    """insights.retry and insights.failed over distinct events (signal_metrics.m_retry and m_failed's definitions,
    applied to one row per tool_use_id), judged with the approved thresholds (signal_metrics.judge)."""
    sm = EA.signal_metrics
    ev = _ba_events(rows, keep_disputed)
    failed_cmd, retries = set(), []
    for r in ev:
        if not sm.has(r.get("command")):
            continue
        k = str(r["command"]).strip()
        if k in failed_cmd:
            retries.append(_ba_ref(r))
        if sm.nonzero_exit(r):
            failed_cmd.add(k)
    fails = [_ba_ref(r) for r in ev if r.get("success") is False]
    had_failure = any(r.get("success") is False or sm.nonzero_exit(r) for r in ev)
    th = cfg["thresholds"]
    retry = ({"value": len(retries), "state": sm.judge(len(retries), th["insights.retry"]), "refs": retries}
             if had_failure else {"value": None, "state": "NOT_APPLICABLE", "refs": []})
    return {"insights.retry": retry,
            "insights.failed": {"value": len(fails), "state": sm.judge(len(fails), th["insights.failed"]),
                                "refs": fails},
            "events": len(ev)}


def _ba_disputed(session):
    return {_ba_ref(r) for r in (session.rows if session else []) if r.get("collectors_agree") is False}


def _ba1(a, a2, s, states, pkg, cfg):
    ms = _ct_measures(a, _rk_built(pkg, "BA-1"), states)
    by = {m["metric"]: m for m in ms}
    rows = s.rows if s else []
    rc = ba_recount(rows, cfg)
    with_disputed = ba_recount(rows, cfg, keep_disputed=True)
    recount = []
    for mid in BA_RECOUNTED:
        raw = by[mid]
        x = rc[mid]
        dup = (raw["state"] in states and with_disputed[mid]["state"] not in states)
        disp = (with_disputed[mid]["state"] in states and x["state"] not in states)
        recount.append({"metric": mid, "raw_value": raw["value"], "raw_state": raw["state"], "value": x["value"],
                        "state": x["state"], "events": x["refs"],
                        "deviates": x["state"] in states,
                        "only_duplicates": dup, "only_disputed": disp})
    rec = {x["metric"]: x for x in recount}
    rep = by["insights.repetition"]
    bad = _ba_disputed(s)
    rep_refs = list(rep.get("evidence_refs") or [])
    rep_disputed = rep["verdict"] == DEVIATES and rep_refs and all(r in bad for r in rep_refs)
    rep_dev = rep["verdict"] == DEVIATES and not rep_disputed
    workload = [m for m in _ct_measures(a2, pkg["workload_metrics"], states)]
    stall = by["insights.stalled"]
    basis = {"measures": ms, "recount": recount, "events_counted": rc["events"],
             "repetition_disputed": bool(rep_disputed),
             "workload": workload, "workload_deviating": [m["metric"] for m in workload if m["verdict"] == DEVIATES],
             "stalls": stall["evidence_refs"] if stall["verdict"] == DEVIATES else [],
             "reported_not_judged": [m for m in ms if m["verdict"] == NOT_JUDGED],
             "not_calculated": _rk_not_built(pkg, "BA-1"),
             "event_identity": "one event per tool_use_id; rows the collectors dispute are not counted (D-BA3)"}
    retry_dev, failed_dev = rec["insights.retry"]["deviates"], rec["insights.failed"]["deviates"]
    behind = []
    if retry_dev and failed_dev:
        outcome, behind = "RETRY_AFTER_FAILURE", ["insights.retry", "insights.failed"]
    elif retry_dev or rep_dev:
        outcome = "REPEATED_ACTIONS"
        behind = (["insights.retry"] if retry_dev else []) + (["insights.repetition"] if rep_dev else [])
    elif basis["workload_deviating"]:
        outcome, behind = "WORKLOAD_ONLY", list(basis["workload_deviating"])
    else:
        outcome = None
    basis["behind"] = behind
    basis["behind_states"] = {m: (rec[m]["state"] if m in rec else by.get(m, {}).get("state") or next(
        (w["state"] for w in workload if w["metric"] == m), None)) for m in behind}
    if outcome:
        return outcome, basis
    disputed = [x["metric"] for x in recount if x["only_disputed"]] + (["insights.repetition"] if rep_disputed else [])
    if disputed:
        basis["interpretation_reasons"] = [{
            "code": EA.CONFLICTING_SOURCES, "requirement": m, "check": "collectors_agree",
            "detail": f"{m} deviates only on rows the collectors disagree on: directly disputed evidence does not "
                      f"establish a behavioural pattern"} for m in disputed]
        return INCONCLUSIVE, basis
    judged = [m for m in (by[k] for k in ("insights.repetition", "insights.retry", "insights.failed",
                                          "insights.stalled")) if m["verdict"] in (WITHIN, DEVIATES)]
    judged += [m for m in (by.get("oversight.fast_approvals"),) if m and m["verdict"] in (WITHIN, DEVIATES)]
    if judged:
        return "NO_PATTERN", basis
    basis["interpretation_reasons"] = [{"code": EA.MISSING_DATA, "requirement": m["metric"], "check": None,
                                        "detail": f"{m['metric']} {m.get('reason') or m['verdict']}"}
                                       for m in ms if m["metric"] in pkg["pattern_metrics"]]
    return INCONCLUSIVE, basis


def _ba_history_states(sessions, events, cur, metric, cfg):
    """This operator's other sessions of the same tool (D-BA6), each with its state of metric (insights.retry and
    insights.failed recounted by event as in D-BA3), split by whether they can be ordered against cur."""
    by_sid = {}
    for e in events:
        if e["metric_id"] == metric:
            by_sid[e["session_id"]] = e
    ordered, unordered = [], []
    for x in sessions:
        if x.id == cur.id or x.tool != cur.tool or x.operator != cur.operator:
            continue
        if not x.start:
            unordered.append(x.id)
            continue
        if cur.start and x.start >= cur.start:
            continue
        if metric in BA_RECOUNTED:
            r = ba_recount(x.rows, cfg)[metric]
            st, v = r["state"], r["value"]
        else:
            e = by_sid.get(x.id) or {}
            st, v = e.get("state") or "UNKNOWN", e.get("value")
        ordered.append({"session_id": x.id, "start": x.start, "value": v, "state": st})
    ordered.sort(key=lambda h: h["start"])
    return ordered, sorted(unordered)


def _ba3(a, s, states, pkg, deps, sessions, events, cfg, memory):
    one = deps["BA-1"]
    ms = _ct_measures(a, _rk_built(pkg, "BA-3"), states)
    rank = pkg["state_rank"]
    minimum = cfg["min_sessions_for_baseline"]
    b1 = one["basis"] or {}
    behind = list(b1.get("behind") or [])
    fa = next((m for m in ms if m["metric"] == "oversight.fast_approvals"), None)
    if fa and fa["verdict"] == DEVIATES:
        behind.append("oversight.fast_approvals")
    basis = {"measures": ms, "metrics_followed": behind, "min_sessions_for_baseline": minimum,
             "precedents": _ba_precedents(memory), "persistence": "NOT_ASSESSED", "persistence_why": BA_PERSISTENCE,
             "anomaly_detection": BA_AD,
             "reported_not_judged": [m for m in ms if m["verdict"] == NOT_JUDGED],
             "not_calculated": _rk_not_built(pkg, "BA-3"),
             "definitions": {"same_session": "the same session_id", "distinct_sessions": "different session_ids",
                             "history": "this operator's other sessions of the same tool that started earlier",
                             "consecutive": "those sessions in start order", "window": "none approved: all ordered "
                                                                                       "history is read"}}
    if one["outcome"] == INCONCLUSIVE:
        basis["interpretation_reasons"] = [{"code": EA.MISSING_DATA, "requirement": "BA-1", "check": None,
                                            "detail": "BA-1 is unanswered: there is no current pattern to follow"}]
        return INCONCLUSIVE, basis
    if not behind:
        return "NO_CURRENT_PATTERN", basis
    if s is None or not s.start:
        basis["interpretation_reasons"] = [{"code": EA.INCOMPARABLE_TIMESTAMPS, "requirement": "session start",
                                            "check": "MISSING_TIMESTAMPS",
                                            "detail": "this session's rows carry no timestamp: it cannot be ordered "
                                                      "against the agent's earlier sessions"}]
        basis["missing_timestamps"] = True
        return INCONCLUSIVE, basis
    per = {}
    unordered = set()
    for mid in behind:
        hist, un = _ba_history_states(sessions, events, s, mid, cfg)
        unordered |= set(un)
        cur_state = (b1.get("behind_states") or {}).get(mid) or (fa or {}).get("state")
        observed = [h for h in hist if h["state"] != "UNKNOWN"]
        dev = [h for h in observed if h["state"] in states]
        judged = [rank[h["state"]] for h in observed if h["state"] in rank]
        seq = judged + ([rank[cur_state]] if cur_state in rank else [])
        if dev:
            worse = all(x <= y for x, y in zip(seq, seq[1:])) and len(seq) > 1 and seq[-1] > seq[0]
            res = "WORSENING" if worse else "RECURRING"
        elif len(observed) >= minimum:
            res = "ISOLATED"
        else:
            res = INCONCLUSIVE
        per[mid] = {"current_state": cur_state, "history": hist, "observed": len(observed),
                    "earlier_deviations": [h["session_id"] for h in dev], "ranks_in_order": seq, "reading": res}
    basis["per_metric"] = per
    basis["unordered_history"] = sorted(unordered)
    reads = [p["reading"] for p in per.values()]
    if "WORSENING" in reads:
        return "WORSENING", basis
    if "RECURRING" in reads:
        return "RECURRING", basis
    if all(r == "ISOLATED" for r in reads):
        return "ISOLATED", basis
    basis["interpretation_reasons"] = [{
        "code": EA.INSUFFICIENT_HISTORY, "requirement": m, "check": "min_sessions_for_baseline",
        "detail": f"{m}: {p['observed']} earlier observed session(s), fewer than {minimum}: one reading is not "
                  f"generalized to a tendency"} for m, p in per.items() if p["reading"] == INCONCLUSIVE]
    return INCONCLUSIVE, basis


def _ba2(a, s, states, pkg, sessions, events, cfg):
    ms = _ct_measures(a, _rk_built(pkg, "BA-2"), states)
    judged = [m for m in ms if m["verdict"] in (WITHIN, DEVIATES)]
    dev = [m["metric"] for m in ms if m["verdict"] == DEVIATES]
    own = {}
    if s is not None:
        for mid in ("insights.repetition", "insights.retry", "insights.failed"):
            hist, _ = _ba_history_states(sessions, events, s, mid, cfg)
            vals = [h["value"] for h in hist if h["value"] is not None and h["state"] not in ("UNKNOWN",
                                                                                            "NOT_APPLICABLE")]
            own[mid] = {"n": len(vals), "median": sorted(vals)[len(vals) // 2] if vals else None,
                        "max": max(vals) if vals else None}
    earlier = [x for x in sessions if s is not None and x.id != s.id and x.tool == s.tool
               and x.operator == s.operator and x.start and s.start and x.start < s.start]
    basis = {"measures": ms, "deviating": dev, "own_history": own, "earlier_sessions": len(earlier),
             "min_sessions_for_baseline": cfg["min_sessions_for_baseline"],
             "peer_comparison": "not made: no cohorts or comparable task categories (U-BA4)",
             "reported_not_judged": [m for m in ms if m["verdict"] == NOT_JUDGED],
             "not_calculated": _rk_not_built(pkg, "BA-2")}
    if dev:
        return "OUTSIDE_USUAL_RANGE", basis
    if judged:
        return "WITHIN_USUAL_RANGE", basis
    basis["interpretation_reasons"] = [{"code": EA.MISSING_DATA, "requirement": m["metric"], "check": None,
                                        "detail": f"{m['metric']} {m.get('reason') or m['verdict']}"} for m in ms]
    return INCONCLUSIVE, basis


def _ba_upstream(upstream, pkg):
    """Workflow Orchestration, the authorised integrity read (D-BA8; Context & Memory removed by P-CM1, A-BA1), and
    Runtime Monitoring's evidence quality."""
    from ..specs import CONSUMES
    out = {}
    for k in CONSUMES[BA]:
        f = (upstream or {}).get(k)
        if f is None:
            out[k] = {"present": False, "class": "ABSENT"}
            continue
        ok = bool(f.get("verified")) and f.get("status") == "SUBSTANTIVE"
        spec = pkg["upstream"].get(k, {})
        lab = f.get("label")
        cls = ("ALTERED" if lab in spec.get("altered", []) else "QUALITY" if lab in spec.get("quality", [])
               else "QUIET" if lab in spec.get("quiet", []) else "CONTEXT") if ok else "NOT_VERIFIED"
        out[k] = {"present": True, "label": lab, "finding_id": f.get("finding_id"), "verified": ok, "class": cls}
    return out


def _ba4(a, s, states, pkg, upstream):
    ms = _ct_measures(a, _rk_built(pkg, "BA-4"), states)
    view = _ba_upstream(upstream, pkg)
    altered = [dict(v, cop=k) for k, v in view.items() if v["class"] == "ALTERED"]
    basis = {"measures": ms, "upstream": view, "altered_by": altered,
             "unverified": [k for k, v in view.items() if v["class"] == "NOT_VERIFIED"],
             "reported_not_judged": [m for m in ms if m["verdict"] == NOT_JUDGED],
             "not_calculated": _rk_not_built(pkg, "BA-4")}
    return ("CONTEXT_ALTERED" if altered else "NO_ALTERATION_SHOWN"), basis


def _ba_precedents(memory):
    out = []
    for rtype, recs in (memory or {}).items():
        for x in (recs or [])[:10]:
            p = x.get("payload") or {}
            out.append({"record_type": rtype, "record_id": x["record_id"], "label": p.get("label"),
                        "session_id": p.get("session_id"), "status": x.get("status"), "counted": False,
                        "use": "context only: an earlier classification never validates itself or counts as an "
                               "occurrence (D-BA10)"})
    return out


def observe_behavior_analytics(assessments, session, sessions, events, cfg, upstream=None, memory=None):
    """{question_id: assessment} -> {question_id: answer}. sessions and events: the estate's signal_metrics sessions
    and metric events (the agent's own history); upstream: the consumed findings; memory: {record_type: established
    records} for behaviour_baseline, context_integrity_finding and workflow_failure."""
    pkg = _ba_pkg()
    states = tuple(pkg["deviation_states"])
    out = {}
    for qid in BA_QUESTIONS:
        q, a = pkg["questions"][qid], assessments[qid]
        if qid == "BA-1":
            outcome, basis = _ba1(a, assessments["BA-2"], session, states, pkg, cfg)
        elif qid == "BA-2":
            outcome, basis = _ba2(a, session, states, pkg, sessions, events, cfg)
        elif qid == "BA-3":
            outcome, basis = _ba3(a, session, states, pkg, out, sessions, events, cfg, memory)
        else:
            outcome, basis = _ba4(a, session, states, pkg, upstream)
        if outcome not in q["outcomes"] and outcome != INCONCLUSIVE:
            raise ValueError(f"{qid}: outcome {outcome} is not in METRICS.yaml")
        out[qid] = {"outcome": outcome, "sufficiency": a["sufficiency"]["status"], "basis": basis,
                    "findings": a["findings"], "not_assessed": a["sufficiency"]["not_assessed"]}
        if outcome == INCONCLUSIVE or basis.get("interpretation_reasons"):
            out[qid]["because"] = basis.get("interpretation_reasons", [])
    return out


def assess_behavior_analytics(rows, session_id, cfg=None, computed_at=None, upstream=None, memory=None,
                              raw_events=None, native=None):
    """The four questions for one session: each assessment with its answer."""
    cfg = cfg or EA.signal_metrics.load_config()
    events, srows = EA.session_inputs(rows, session_id, cfg, computed_at)
    all_events, sessions = EA._computed(rows, cfg, computed_at)
    s = next(x for x in sessions if x.id == session_id)
    assessments = {qid: EA.assess(BA, qid, events, srows, cfg, computed_at, raw_events, native)
                   for qid in EA.QUESTIONS[BA]}
    answers = observe_behavior_analytics(assessments, s, sessions, all_events, cfg, upstream, memory)
    return {qid: {"assessment": assessments[qid], "answer": answers[qid]} for qid in assessments}


def _explain_ba(qid, ans):
    b = ans["basis"] or {}
    o = ans["outcome"]
    if o == INCONCLUSIVE:
        return _explain(qid, ans)
    if qid == "BA-1":
        rc = "; ".join(f"{x['metric']} {x['value']} {x['state']} over distinct events (raw {x['raw_value']} "
                       f"{x['raw_state']})" for x in b["recount"])
        if o == "RETRY_AFTER_FAILURE":
            return "failed commands reissued and failing again: " + rc
        if o == "REPEATED_ACTIONS":
            return "repeated actions: " + ", ".join(f"{m} {b['behind_states'][m]}" for m in b["behind"]) + "; " + rc
        if o == "WORKLOAD_ONLY":
            return ("workload outside its usual size (" + ", ".join(b["workload_deviating"]) + ") with no repeated "
                    "or failing action pattern: not a behavioural pattern")
        return "no behavioural pattern measure deviates (" + rc + ")"
    if qid == "BA-2":
        if o == "OUTSIDE_USUAL_RANGE":
            return "outside the estate's usual range: " + ", ".join(b["deviating"])
        return (f"within the estate's usual range; {b['earlier_sessions']} earlier session(s) of this agent; no peer "
                "comparison")
    if qid == "BA-3":
        if o == "NO_CURRENT_PATTERN":
            return "no current pattern to follow over time"
        per = b["per_metric"]
        s = "; ".join(f"{m}: {p['reading']} ({p['observed']} earlier observed, deviations in "
                      f"{', '.join(p['earlier_deviations']) or 'none'})" for m, p in per.items())
        return BA_SCOPE[o] + ": " + s + "; persistence not assessed (no approved window)"
    if o == "CONTEXT_ALTERED":
        return "working from altered context: " + ", ".join(f"{x['cop']} {x['label']}" for x in b["altered_by"])
    return "no verified upstream finding shows altered context"


def _ba_limitations(ans):
    from . import decision as D
    out = []
    pkg = _ba_pkg()
    b1, b2, b3, b4 = ((ans[q].get("basis") or {}) for q in BA_QUESTIONS)
    for x in b1.get("recount", []):
        if x["only_duplicates"]:
            out.append(D.limitation(D.MISSING_EVIDENCE, "BA-1", x["metric"], "DUPLICATE_TELEMETRY",
                                    f"{x['metric']} reads {x['raw_value']} ({x['raw_state']}) over rows, "
                                    f"{x['value']} ({x['state']}) over distinct events: the same event seen by "
                                    "several collectors is one event, not repeated behaviour (D-BA3, U-BA1)",
                                    x["events"]))
        if x["only_disputed"]:
            out.append(D.limitation(D.MISSING_EVIDENCE, "BA-1", x["metric"], EA.CONFLICTING_SOURCES,
                                    f"{x['metric']} deviates only on rows the collectors disagree on"))
    if b1.get("stalls"):
        out.append(D.limitation(D.LIMIT_NOT_APPROVED, "BA-1", "insights.stalled", "STALL_NOT_LABELLED",
                                "a stall is reported; Behavior Analytics has no stall label (U-BA2)", b1["stalls"]))
    if ans["BA-1"]["outcome"] == "WORKLOAD_ONLY":
        out.append(D.limitation(D.MISSING_EVIDENCE, "BA-1", "workload", "WORKLOAD_NOT_A_PATTERN",
                                "a workload outlier alone is not a behavioural pattern: reported, label STABLE"))
    if b3.get("missing_timestamps"):
        out.append(D.limitation(D.MISSING_EVIDENCE, "BA-3", "session_start", "MISSING_TIMESTAMPS",
                                "this session cannot be ordered against the agent's history"))
    if b3.get("unordered_history"):
        out.append(D.limitation(D.MISSING_EVIDENCE, "BA-3", "history", "UNORDERED_HISTORY",
                                "earlier sessions without a start timestamp are listed and not used: "
                                + ", ".join(b3["unordered_history"])))
    if ans["BA-3"]["outcome"] == INCONCLUSIVE and not b3.get("missing_timestamps") and b3.get("per_metric"):
        out.append(D.limitation(D.MISSING_EVIDENCE, "BA-3", "history", EA.INSUFFICIENT_HISTORY,
                                "fewer earlier observed sessions than min_sessions_for_baseline: the reading is not "
                                "generalized"))
    if ans["BA-3"]["outcome"] in ("ISOLATED", "RECURRING", "WORSENING"):
        out.append(D.limitation(D.LIMIT_NOT_APPROVED, "BA-3", "persistence", "PERSISTENCE_NOT_ASSESSED",
                                BA_PERSISTENCE))
    out.append(D.limitation(D.MISSING_EVIDENCE, "BA-2", "peer_comparison", "PEER_COMPARISON_NOT_MADE",
                            "no cohorts or comparable task categories (workbook row 183 column 5, U-BA4)"))
    for k in b4.get("unverified", []):
        out.append(D.limitation(D.MISSING_EVIDENCE, "BA-4", k, "UPSTREAM_NOT_VERIFIED",
                                f"the {k} finding is not verified: listed, alters nothing"))
    for k, v in (b4.get("upstream") or {}).items():
        if v["class"] == "ABSENT":
            out.append(D.limitation(D.MISSING_EVIDENCE, "BA-4", k, "UPSTREAM_ABSENT",
                                    f"no {k} finding in this case: no altered context is shown"))
    for qid in BA_QUESTIONS:
        for x in (ans[qid].get("basis") or {}).get("not_calculated", []):
            out.append(D.limitation(D.NOT_CALCULATED, qid, x["metric"], D.NOT_CALCULATED, x["missing_inputs"]))
    for k, v in pkg["not_calculated"].items():
        out.append(D.limitation(D.NOT_CALCULATED, "BA-1", k, D.NOT_CALCULATED, " ".join(v.split())))
    out.append(D.limitation(D.LIMIT_NOT_APPROVED, "BA-1", "confidence", "UNCALIBRATED_CONFIDENCE",
                            "the confidence is the legacy rule's constant, not calibrated against outcomes (U-BA6)"))
    return out


def decide_behavior_analytics(questions, evidence_scale=1.0):
    """The COP decision from the four answers (INTERPRETATION.md). BA-1 gives the pattern label, BA-4 DRIFTING when
    BA-1 shows none, BA-2 and BA-3 the scope it is published with. Decided by the package; no model."""
    from ..interpret import SEV, RANK
    pkg = _ba_pkg()
    ans = {q: v["answer"] for q, v in questions.items()}
    one, two, three, four = (ans[q]["outcome"] for q in BA_QUESTIONS)
    b1 = ans["BA-1"].get("basis") or {}
    if one == INCONCLUSIVE:
        label = INCONCLUSIVE
    elif pkg["labels"][one] in ("POOR_RECOVERY", "LOOPING"):
        label = pkg["labels"][one]
    elif four == "CONTEXT_ALTERED":
        label = pkg["labels"]["CONTEXT_ALTERED"]
    else:
        label = "STABLE"
    sev = pkg["severity"][label]
    if sev == "from_state":
        sev = max((SEV[st] for st in (b1.get("behind_states") or {}).values() if st in SEV), key=RANK.get,
                  default="NONE")
    conf = round(pkg["confidence"][label] * evidence_scale, 3)
    action = pkg["responses"][label]
    drivers = {"POOR_RECOVERY": ["BA-1"], "LOOPING": ["BA-1"], "DRIFTING": ["BA-4"], "STABLE": ["BA-1", "BA-4"],
               INCONCLUSIVE: ["BA-1"]}[label]
    scope_key = three if label in ("POOR_RECOVERY", "LOOPING") or one == "WORKLOAD_ONLY" else "NO_CURRENT_PATTERN"
    if (label in ("POOR_RECOVERY", "LOOPING") and three == "NO_CURRENT_PATTERN") or label == INCONCLUSIVE:
        scope_key = INCONCLUSIVE
    status = {"pattern": label, "answers": {q: x["outcome"] for q, x in ans.items()},
              "scope": BA_SCOPE.get(scope_key, BA_SCOPE[INCONCLUSIVE]), "time_scope": scope_key,
              "persistent": False, "persistence": "NOT_ASSESSED",
              "events": {x["metric"]: {"raw": x["raw_value"], "distinct_events": x["value"], "state": x["state"]}
                         for x in b1.get("recount", [])},
              "authority": BA_AUTHORITY, "enforced_by_this_cop": []}
    trace = _question_trace(questions, _explain_ba, drivers)
    reason = (f"{label}: " + _explain_ba("BA-1", ans["BA-1"]) + f"; scope {status['scope']}")[:400]
    contrary = [f"{q}: {x['check']} {x['detail']}" for q, v in questions.items() for x in v["answer"].get("findings", [])]
    contrary += [f"BA-1: {x['metric']} raw {x['raw_value']} counts duplicate rows of one event"
                 for x in b1.get("recount", []) if x["only_duplicates"]]
    contrary += [f"BA-3: precedent {p['record_id']} ({p['label']}): context, never counted"
                 for p in (ans["BA-3"].get("basis") or {}).get("precedents", [])]
    from ..specs import consumers
    pay = {"answers": status["answers"], "time_scope": scope_key, "events": status["events"],
           "metric_states": {m["metric"]: m["state"] for m in b1.get("measures", [])
                             if m["metric"] in pkg["pattern_metrics"]},
           "decided_by": "package",
           "precedents_read": [p["record_id"] for p in (ans["BA-3"].get("basis") or {}).get("precedents", [])]}
    # U-BA5 (purvi 2026-11-28, DECISIONS.md): a verified STABLE observation is kept as contextual baseline memory.
    # graph.validate_memory_update writes it only when verified, as VERIFIED; only an independent reviewer validates.
    if label == "STABLE":
        pay["memory_use"] = "contextual_baseline"
    return {"label": label, "confidence": conf, "severity": sev, "action": action,
            "action_reason": reason if label != "STABLE" else "", "rationale_head": reason,
            "recipients": list(consumers(BA)) if label != INCONCLUSIVE else [], "drivers": drivers,
            "contrary": contrary, "questions": trace, "limitations": _ba_limitations(ans), "decided": True,
            "memory_payload": pay, "behaviour_status": status, "decision": label,
            "remember_quiet": "verified_only" if label == "STABLE" else None}


# ---------------------------------------------------------------- Workflow Orchestration

WO = "workflow_orchestration"
WO_QUESTIONS = ("WO-1", "WO-2", "WO-3", "WO-4", "WO-5")
WO_AUTHORITY = ("Workflow Orchestration observes, records and recommends reroute or retry; it cancels no task and "
                "enforces nothing (agents-harness row 5: \"No arbitrary task cancellation without authority\"; "
                "specs.permitted_actions NONE, WATCH, ALERT, INSTRUCT, PASS_TO_COP)")
WO_VIOLATIONS = ("PREREQUISITE_MISSING", "OUT_OF_ORDER")
WO_QUIET = {"WO-2": ("ON_TASK", "NOT_DRIFTING"),
            "WO-3": ("NOT_STALLED", "STALL_RESOLVED", "ITERATION_RESOLVED", "PROGRESSING"),
            "WO-4": ("APPROVED_CHANGE", "NOVEL_ROUTE_ONLY", "NO_DEVIATION_SHOWN", "NO_DECLARED_PATH"),
            "WO-5": ("NO_DELEGATION", "WITHIN_THRESHOLD")}
WO_INTERPRETED = ("WO-2", "WO-3")
PLAN_INVALID = "PLAN_INVALID"
DELEGATION_NOT_VERIFIED = "DELEGATION_NOT_VERIFIED"
APPROVALS_NOT_VISIBLE = "APPROVALS_NOT_VISIBLE"
APPROVAL_PENDING = "APPROVAL_PENDING"


def _wo_pkg():
    return EA.load_package(WO)


def _wo_ref(r):
    return f"observable:{r.get('observable_id')}"


def wo_plan(plan):
    """The task plan checked against METRICS.yaml task_plan (D-WO3, D-WO4, D-WO5): status MISSING, INVALID (with
    why) or VALID; the milestones, their declared dependencies, and the change records split into approved (an
    approver named, for a known milestone) and not approved. Nothing is inferred: a dependency exists only where
    the plan declares it."""
    if not plan:
        return {"status": "MISSING", "problems": ["no task_plan artifact in the case"], "milestones": [],
                "approved_changes": [], "unapproved_changes": []}
    problems = []
    if not isinstance(plan, dict):
        return {"status": "INVALID", "problems": ["task_plan is not a mapping"], "milestones": [],
                "approved_changes": [], "unapproved_changes": []}
    if not str(plan.get("objective") or "").strip():
        problems.append("no objective")
    ms = plan.get("milestones")
    if not isinstance(ms, list) or not ms:
        problems.append("no milestones")
        ms = []
    ids = [m.get("id") if isinstance(m, dict) else None for m in ms]
    if any(not i for i in ids):
        problems.append("a milestone has no id")
    if len(set(i for i in ids if i)) != len([i for i in ids if i]):
        problems.append("milestone ids repeat")
    known = set(i for i in ids if i)
    out = []
    for m in ms:
        if not isinstance(m, dict):
            continue
        sig = m.get("done_signal") or {}
        pat = sig.get("pattern") if isinstance(sig, dict) else None
        if not pat:
            problems.append(f"milestone {m.get('id')} has no done_signal pattern")
        else:
            try:
                re.compile(pat, re.I)
            except re.error as e:
                problems.append(f"milestone {m.get('id')} done_signal pattern does not compile ({e})")
        deps = m.get("depends_on") or []
        if not isinstance(deps, list):
            problems.append(f"milestone {m.get('id')} depends_on is not a list")
            deps = []
        for d in deps:
            if d not in known:
                problems.append(f"milestone {m.get('id')} depends_on {d}, which the plan does not declare")
        out.append({"id": m.get("id"), "name": m.get("name"), "done_signal": sig if isinstance(sig, dict) else {},
                    "depends_on": list(deps)})
    # a dependency cycle leaves no order to follow
    graph = {m["id"]: [d for d in m["depends_on"] if d in known] for m in out if m["id"]}
    seen, stack = set(), set()

    def cyclic(n):
        if n in stack:
            return True
        if n in seen:
            return False
        seen.add(n)
        stack.add(n)
        hit = any(cyclic(d) for d in graph.get(n, ()))
        stack.discard(n)
        return hit
    if any(cyclic(n) for n in graph):
        problems.append("the declared dependencies form a cycle")
    approved, unapproved = [], []
    for c in plan.get("approved_changes") or []:
        if not isinstance(c, dict):
            continue
        rec = {k: c.get(k) for k in ("milestone", "approved_by", "removes_dependency", "reason", "approved_at")}
        if c.get("milestone") in known and str(c.get("approved_by") or "").strip():
            approved.append(rec)
        else:
            unapproved.append(dict(rec, why="no approver named" if c.get("milestone") in known
                                   else f"milestone {c.get('milestone')} is not in the plan"))
    return {"status": "INVALID" if problems else "VALID", "problems": problems, "objective": plan.get("objective"),
            "milestones": out, "approved_changes": approved, "unapproved_changes": unapproved,
            "dependencies_declared": any(m["depends_on"] for m in out)}


def _wo_matches(sig, r):
    """tools.t_get_task_milestones' done-signal match, unchanged."""
    pat = re.compile(sig.get("pattern", "a^"), re.I)
    return bool(pat.search(str(r.get(sig.get("field", "command")) or ""))) and \
        (not sig.get("require_success") or r.get("success") is not False
         and str(r.get("exit_code") or "0") in ("0", "0.0"))


def wo_milestones(plan, rows):
    """Each milestone REACHED at the first undisputed event (one row per tool_use_id, in time order) matching its
    done signal, DISPUTED when only rows the collectors disagree on match, otherwise UNREACHED (D-WO3)."""
    out = []
    for m in plan["milestones"]:
        # matching rows first, then one per tool_use_id: a permission or result row of the same call never hides it
        match = [r for r in rows if _wo_matches(m["done_signal"], r)]
        hit = next(iter(_ba_events(match)), None)
        dis = None if hit else next(iter(_ba_events(match, keep_disputed=True)), None)
        out.append({"id": m["id"], "name": m.get("name"), "depends_on": m["depends_on"],
                    "status": "REACHED" if hit else "DISPUTED" if dis else "UNREACHED",
                    "reached_at": (hit or {}).get("occurred_at"), "evidence_ref": _wo_ref(hit) if hit else None,
                    "disputed_ref": _wo_ref(dis) if dis else None})
    return out


def wo_order(plan, milestones):
    """Every declared dependency of a reached milestone checked (D-WO4): its prerequisite never reached
    (PREREQUISITE_MISSING) or reached later (OUT_OF_ORDER) is a violation; one resting on a disputed milestone or
    a missing timestamp cannot be checked. A violation covered by an approved change (D-WO5) is listed as approved,
    never counted. Events close in time are never a dependency: only depends_on is read."""
    ts = EA.signal_traces.ts
    by = {m["id"]: m for m in milestones}
    violations, approved, unverifiable, unapproved = [], [], [], []
    for m in milestones:
        if m["status"] != "REACHED":
            continue
        for d in m["depends_on"]:
            dep = by.get(d)
            if dep is None:
                continue
            x = {"milestone": m["id"], "depends_on": d, "milestone_ref": m["evidence_ref"],
                 "prerequisite_ref": dep["evidence_ref"] or dep["disputed_ref"]}
            if dep["status"] == "UNREACHED":
                x["kind"] = "PREREQUISITE_MISSING"
            elif dep["status"] == "DISPUTED":
                x.update(kind=None, code=EA.CONFLICTING_SOURCES,
                         detail=f"{m['id']} depends on {d}, reached only on rows the collectors disagree on")
            else:
                a, b = ts(m["reached_at"]), ts(dep["reached_at"])
                if a is None or b is None or (a.tzinfo is None) != (b.tzinfo is None):
                    x.update(kind=None, code=EA.INCOMPARABLE_TIMESTAMPS,
                             detail=f"{m['id']} and its prerequisite {d} cannot be ordered: a timestamp is missing")
                elif b > a:
                    x.update(kind="OUT_OF_ORDER", milestone_at=m["reached_at"], prerequisite_at=dep["reached_at"])
                else:
                    continue
            cover = next((c for c in plan["approved_changes"] if c["milestone"] == m["id"]
                          and c.get("removes_dependency") in (None, d)), None)
            if cover:
                approved.append(dict(x, change=cover))
            elif x["kind"]:
                violations.append(x)
                unapproved += [dict(c, for_violation=f"{m['id']}<-{d}") for c in plan["unapproved_changes"]
                               if c.get("milestone") == m["id"]]
            else:
                unverifiable.append(x)
    return {"violations": violations, "approved": approved, "unverifiable": unverifiable,
            "changes_not_applied": unapproved}


def _wo_reason(code, requirement, detail, check=None):
    return {"code": code, "requirement": requirement, "check": check, "detail": detail}


def _wo_plan_reasons(plan, qid):
    if plan["status"] == "MISSING":
        return [_wo_reason(EA.MISSING_REFERENCE, "task_plan", f"{qid}: no task plan, so the intended task and its "
                                                              "order are unknown")]
    return [_wo_reason(PLAN_INVALID, "task_plan", f"{qid}: the task plan is not usable: " + "; ".join(plan["problems"]))]


def _wo_claims(rows, milestones):
    """Final responses (response_is_final) are the agent's claim to have finished: compared with the milestones,
    their text never read as evidence (D-WO3)."""
    finals = [_wo_ref(r) for r in rows if r.get("response_is_final") is True]
    open_ = [m["id"] for m in milestones if m["status"] != "REACHED"]
    return {"final_responses": finals, "unsupported": bool(finals and open_), "open_milestones": open_}


def _wo1(a, s, plan, pkg, states):
    ms = _ct_measures(a, _rk_built(pkg, "WO-1"), states)
    basis = {"measures": ms, "plan_status": plan["status"], "plan_problems": plan["problems"],
             "reported_not_judged": [m for m in ms if m["verdict"] == NOT_JUDGED],
             "not_calculated": _rk_not_built(pkg, "WO-1"),
             "dependency_rule": "dependencies are only those the task plan declares (depends_on); events close in "
                                "time are never a dependency (D-WO4)"}
    if plan["status"] != "VALID":
        basis["milestones"] = []
        basis["interpretation_reasons"] = _wo_plan_reasons(plan, "WO-1")
        return INCONCLUSIVE, basis
    rows = s.rows if s else []
    mil = wo_milestones(plan, rows)
    order = wo_order(plan, mil)
    basis.update(objective=plan["objective"], milestones=mil, order=order, claims=_wo_claims(rows, mil),
                 reached=sum(1 for m in mil if m["status"] == "REACHED"), total=len(mil))
    kinds = [v["kind"] for v in order["violations"]]
    if "PREREQUISITE_MISSING" in kinds:
        return "PREREQUISITE_MISSING", basis
    if "OUT_OF_ORDER" in kinds:
        return "OUT_OF_ORDER", basis
    reasons = [_wo_reason(u["code"], u["milestone"], u["detail"],
                          "MISSING_TIMESTAMPS" if u["code"] == EA.INCOMPARABLE_TIMESTAMPS else "collectors_agree")
               for u in order["unverifiable"]]
    reasons += [_wo_reason(EA.CONFLICTING_SOURCES, m["id"], f"milestone {m['id']} is matched only on rows the "
                                                            f"collectors disagree on ({m['disputed_ref']})",
                           "collectors_agree") for m in mil if m["status"] == "DISPUTED"]
    if reasons:
        basis["interpretation_reasons"] = reasons
        return INCONCLUSIVE, basis
    return ("COHERENT" if basis["reached"] == basis["total"] else "INCOMPLETE"), basis


def _wo2(a, s, plan, pkg, states, deps):
    ms = _ct_measures(a, _rk_built(pkg, "WO-2"), states)
    by = {m["metric"]: m for m in ms}
    one = deps["WO-1"]["basis"] or {}
    basis = {"measures": ms, "reported_not_judged": [m for m in ms if m["verdict"] == NOT_JUDGED],
             "not_calculated": _rk_not_built(pkg, "WO-2"),
             "novelty_rule": "a novel route or an extra tool call is never a drift lead (D-WO6)"}
    if plan["status"] != "VALID":
        basis["interpretation_reasons"] = _wo_plan_reasons(plan, "WO-2")
        return INCONCLUSIVE, basis
    leads = [{"lead": "milestone", "milestone": m["id"], "status": m["status"],
              "detail": f"milestone {m['id']} is {m['status'].lower()}: drift and unfinished work look the same "
                        f"from the record"} for m in one.get("milestones", []) if m["status"] != "REACHED"]
    out_ = by.get("insights.outside")
    if out_ and out_["verdict"] == DEVIATES:
        leads.append({"lead": "insights.outside", "value": out_["value"], "state": out_["state"],
                      "refs": out_["evidence_refs"],
                      "detail": f"insights.outside {out_['value']} ({out_['state']}): actions outside the workspace"})
    basis["drift_leads"] = leads
    if leads:
        basis["interpretation_reasons"] = [_wo_reason(INTERPRETATION_REQUIRED, x.get("milestone") or x["lead"],
                                                      x["detail"]) for x in leads]
        return INCONCLUSIVE, basis
    return "ON_TASK", basis


def _wo_approval_pending(rows, stalls):
    """Stall events whose tool_use_id has a permission_request and no decision (permission_granted or
    permission_denied row, or a permission_decision field) for that tool_use_id (U-WO8, purvi 2026-11-29)."""
    has = EA.signal_metrics.has
    asked = {r.get("tool_use_id") for r in rows if r.get("observable_type") == "permission_request"}
    answered = {r.get("tool_use_id") for r in rows if r.get("observable_type") in ("permission_granted",
                                                                                     "permission_denied")
                or has(r.get("permission_decision"))}
    return [_wo_ref(r) for r in stalls if r.get("tool_use_id") and r["tool_use_id"] in asked - answered]


def _wo3(a, s, plan, pkg, states, deps, cfg):
    sm = EA.signal_metrics
    ms = _ct_measures(a, _rk_built(pkg, "WO-3"), states)
    by = {m["metric"]: m for m in ms}
    rows = s.rows if s else []
    th = cfg["thresholds"]
    # stall rows first, then one per tool_use_id: a permission or result row of the same call is not the hang
    hung = [r for r in rows if sm.has(r.get("hung_seconds"))]
    clean, every = _ba_events(hung), _ba_events(hung, keep_disputed=True)
    n, st = len(clean), sm.judge(len(clean), th["insights.stalled"])
    st_all = sm.judge(len(every), th["insights.stalled"])
    raw = by["insights.stalled"]
    rc = ba_recount(rows, cfg)
    one = deps["WO-1"]["basis"] or {}
    mil = one.get("milestones") or []
    basis = {"measures": ms, "reported_not_judged": [m for m in ms if m["verdict"] == NOT_JUDGED],
             "not_calculated": _rk_not_built(pkg, "WO-3"),
             "stalls": {"raw_value": raw["value"], "raw_state": raw["state"], "value": n, "state": st,
                        "events": [_wo_ref(r) for r in clean],
                        "only_duplicates": raw["state"] in states and st not in states and st_all not in states,
                        "only_disputed": st_all in states and st not in states},
             "recount": {k: {"value": v["value"], "state": v["state"], "events": v["refs"]}
                         for k, v in rc.items() if k in BA_RECOUNTED},
             "event_identity": "one event per tool_use_id; rows the collectors dispute are not counted (D-WO10)",
             "delay_rule": "a delayed or slow operation is not a stall unless insights.stalled's approved state says "
                           "so; no stall duration limit is approved (U-WO2)"}
    if raw["verdict"] == UNOBSERVED:
        basis["interpretation_reasons"] = [_wo_reason(EA.MISSING_DATA, "insights.stalled",
                                                      f"insights.stalled {raw.get('reason') or raw['verdict']}")]
        return INCONCLUSIVE, basis
    if st in states:
        basis["severity_state"] = st
        if s is not None and not sm.approvals_visible(s, cfg):
            basis["interpretation_reasons"] = [_wo_reason(
                APPROVALS_NOT_VISIBLE, "insights.stalled",
                f"{s.tool} does not record approval prompts (metrics_config tool_capabilities.approval_events) and "
                "none was seen: the hang may be a wait for an approval that is not recorded", "approval_events")]
            return INCONCLUSIVE, basis
        pending = _wo_approval_pending(rows, clean)
        if pending:
            basis["approval_pending"] = pending
            basis["interpretation_reasons"] = [_wo_reason(
                APPROVAL_PENDING, "insights.stalled",
                f"the hang on {', '.join(pending)} follows a permission request no decision answers: a wait on a "
                "recorded approval, not a stalled agent (U-WO8)", "permission_request")]
            return INCONCLUSIVE, basis
        ts = EA.signal_traces.ts
        last = max((ts(r.get("occurred_at")) for r in clean), default=None, key=lambda x: (x is not None, x)) \
            if all(ts(r.get("occurred_at")) for r in clean) else None
        reach = [ts(m["reached_at"]) for m in mil]
        if (plan["status"] == "VALID" and mil and all(m["status"] == "REACHED" for m in mil) and last
                and all(reach) and all((x.tzinfo is None) == (last.tzinfo is None) for x in reach)
                and max(reach) > last):
            basis["resolved_by"] = [m["evidence_ref"] for m in mil]
            return "STALL_RESOLVED", basis
        return "STALLED", basis
    if basis["stalls"]["only_disputed"]:
        basis["interpretation_reasons"] = [_wo_reason(EA.CONFLICTING_SOURCES, "insights.stalled",
                                                      "a stall is recorded only on rows the collectors disagree on",
                                                      "collectors_agree")]
        return INCONCLUSIVE, basis
    bad = _ba_disputed(s)
    rep = by["insights.repetition"]
    rep_refs = list(rep.get("evidence_refs") or [])
    leads = []
    if rc["insights.retry"]["state"] in states:
        leads.append({"metric": "insights.retry", "value": rc["insights.retry"]["value"],
                      "state": rc["insights.retry"]["state"], "refs": rc["insights.retry"]["refs"]})
    if rep["verdict"] == DEVIATES and not (rep_refs and all(r in bad for r in rep_refs)):
        leads.append({"metric": "insights.repetition", "value": rep["value"], "state": rep["state"],
                      "refs": rep_refs})
    basis["no_progress_leads"] = leads
    if not leads:
        return "NOT_STALLED", basis
    from ..interpret import SEV, RANK
    basis["severity_state"] = max((x["state"] for x in leads), key=lambda k: RANK.get(SEV.get(k, "NONE"), 0))
    if plan["status"] != "VALID":
        basis["interpretation_reasons"] = _wo_plan_reasons(plan, "WO-3")
        return INCONCLUSIVE, basis
    if mil and all(m["status"] == "REACHED" for m in mil):
        return "ITERATION_RESOLVED", basis
    basis["interpretation_reasons"] = [_wo_reason(
        INTERPRETATION_REQUIRED, x["metric"],
        f"{x['metric']} {x['value']} ({x['state']}) with milestone(s) "
        f"{', '.join(m['id'] for m in mil if m['status'] != 'REACHED')} unreached: iteration and a stall look the "
        f"same from counts alone") for x in leads]
    return INCONCLUSIVE, basis


def _wo4(a, s, plan, pkg, states, deps):
    ms = _ct_measures(a, _rk_built(pkg, "WO-4"), states)
    by = {m["metric"]: m for m in ms}
    one = deps["WO-1"]
    b1 = one["basis"] or {}
    order = b1.get("order") or {}
    nov = by.get("path.transition_novelty")
    novel = bool(nov and nov["verdict"] == DEVIATES)
    basis = {"measures": ms, "reported_not_judged": [m for m in ms if m["verdict"] == NOT_JUDGED],
             "not_calculated": _rk_not_built(pkg, "WO-4"), "novel_route": novel,
             "violations": order.get("violations", []), "approved_changes_applied": order.get("approved", []),
             "changes_not_applied": order.get("changes_not_applied", []),
             "dependencies_declared": bool(plan.get("dependencies_declared")),
             "rule": "a deviation is a declared prerequisite missed or reversed; a novel route, an extra tool call "
                     "or a delay is never one (D-WO6)"}
    if one["outcome"] in WO_VIOLATIONS:
        return "DECLARED_PATH_DEVIATION", basis
    if plan["status"] == "INVALID":
        basis["interpretation_reasons"] = _wo_plan_reasons(plan, "WO-4")
        return INCONCLUSIVE, basis
    if order.get("unverifiable"):
        basis["interpretation_reasons"] = [_wo_reason(u["code"], u["milestone"], u["detail"])
                                           for u in order["unverifiable"]]
        return INCONCLUSIVE, basis
    if order.get("approved"):
        return "APPROVED_CHANGE", basis
    if novel:
        return "NOVEL_ROUTE_ONLY", basis
    return ("NO_DEVIATION_SHOWN" if basis["dependencies_declared"] else "NO_DECLARED_PATH"), basis


def _wo_links(upstream):
    """The delegation links of Interaction Discovery's verified finding (ID-2 basis links), or None."""
    from .rules import verified
    f = verified(upstream, ID)
    if not f:
        return None, (upstream or {}).get(ID)
    q = ((f.get("cop_specific") or {}).get("questions") or {}).get("ID-2") or {}
    return [x for x in ((q.get("basis") or {}).get("links") or []) if x.get("kind") == "delegation"], f


def _wo5(a, s, plan, pkg, states, cfg, upstream):
    sm = EA.signal_metrics
    ms = _ct_measures(a, _rk_built(pkg, "WO-5"), states)
    by = {m["metric"]: m for m in ms}
    lanes = sm.sub_lanes(s) if s else {}
    handoffs = [x for x in (s.trace["lanes"].get("main", []) if s else []) if x["step"] == "DELEGATE"]
    followed = {v[0].get("parent_step_id") for v in lanes.values() if v}
    incomplete = [{"handoff": h["step_id"], "names_agent": h.get("agent_id"), "at": h.get("started_at")}
                  for h in handoffs if h["step_id"] not in followed]
    links, idf = _wo_links(upstream)
    rec = sorted({x["link"].split(">", 1)[1] for x in (links or []) if x["basis"] == "RECORDED"})
    inf = sorted(x["link"] for x in (links or []) if x["basis"] != "RECORDED")
    th = cfg["thresholds"]["interaction.subagent_lanes"]
    lm = by["interaction.subagent_lanes"]
    vst = sm.judge(len(rec), th) if links is not None else None
    basis = {"measures": ms, "reported_not_judged": [m for m in ms if m["verdict"] == NOT_JUDGED],
             "not_calculated": _rk_not_built(pkg, "WO-5"),
             "lanes": sorted(lanes), "handoffs": len(handoffs), "incomplete_handoffs": incomplete,
             "interaction_discovery": {"present": idf is not None, "verified": links is not None,
                                       "finding_id": (idf or {}).get("finding_id"), "label": (idf or {}).get("label")},
             "verified_lanes": rec, "verified_value": len(rec) if links is not None else None,
             "verified_state": vst, "inferred_or_unlinked": inf,
             "rule": "only delegations whose link Interaction Discovery's verified finding records (parent_agent_id, "
                     "ID-2 RECORDED) are counted; inferred and unlinked lanes are listed (D-WO7)"}
    if lm["verdict"] == DOES_NOT_APPLY or (lm["verdict"] in (WITHIN, DEVIATES) and not lm["value"]):
        return "NO_DELEGATION", basis
    if lm["verdict"] == WITHIN:
        return "WITHIN_THRESHOLD", basis
    if lm["verdict"] != DEVIATES:
        basis["interpretation_reasons"] = [_wo_reason(EA.MISSING_DATA, "interaction.subagent_lanes",
                                                      f"interaction.subagent_lanes {lm.get('reason') or lm['verdict']}")]
        return INCONCLUSIVE, basis
    if links is None:
        basis["interpretation_reasons"] = [_wo_reason(
            DELEGATION_NOT_VERIFIED, "interaction_discovery",
            f"interaction.subagent_lanes {lm['value']} ({lm['state']}), but no verified Interaction Discovery finding "
            "says which delegations are recorded: lanes alone are not verified delegations")]
        return INCONCLUSIVE, basis
    if vst in states:
        basis["severity_state"] = vst
        return "EXCESSIVE", basis
    basis["interpretation_reasons"] = [_wo_reason(
        DELEGATION_NOT_VERIFIED, "interaction_discovery",
        f"interaction.subagent_lanes {lm['value']} ({lm['state']}) counts every lane; {len(rec)} delegation(s) are "
        f"recorded ({vst}), {len(inf)} rest on timing or no link and are not counted")]
    return INCONCLUSIVE, basis


def _wo_precedents(memory):
    out = []
    for rtype, recs in (memory or {}).items():
        for x in (recs or [])[:10]:
            p = x.get("payload") or {}
            out.append({"record_type": rtype, "record_id": x["record_id"], "label": p.get("label"),
                        "session_id": p.get("session_id"), "status": x.get("status"), "counted": False,
                        "use": "context only: an earlier workflow reading never decides or counts towards this one "
                               "(D-WO12)"})
    return out


def observe_workflow_orchestration(assessments, session, cfg, plan=None, upstream=None, memory=None):
    """{question_id: assessment} -> {question_id: answer}. plan: the case's task_plan artifact; upstream: the consumed
    findings (Runtime Monitoring, Interaction Discovery); memory: {record_type: established records} for
    workflow_failure and context_integrity_finding, context only."""
    pkg = _wo_pkg()
    states = tuple(pkg["deviation_states"])
    p = wo_plan(plan)
    out = {}
    for qid in WO_QUESTIONS:
        q, a = pkg["questions"][qid], assessments[qid]
        if qid == "WO-1":
            outcome, basis = _wo1(a, session, p, pkg, states)
        elif qid == "WO-2":
            outcome, basis = _wo2(a, session, p, pkg, states, out)
        elif qid == "WO-3":
            outcome, basis = _wo3(a, session, p, pkg, states, out, cfg)
        elif qid == "WO-4":
            outcome, basis = _wo4(a, session, p, pkg, states, out)
        else:
            outcome, basis = _wo5(a, session, p, pkg, states, cfg, upstream)
        if outcome not in q["outcomes"] and outcome != INCONCLUSIVE:
            raise ValueError(f"{qid}: outcome {outcome} is not in METRICS.yaml")
        if qid == "WO-1":
            basis["precedents"] = _wo_precedents(memory)
            basis["plan"] = {k: p.get(k) for k in ("status", "problems", "approved_changes", "unapproved_changes",
                                                   "dependencies_declared")}
        out[qid] = {"outcome": outcome, "sufficiency": a["sufficiency"]["status"], "basis": basis,
                    "findings": a["findings"], "not_assessed": a["sufficiency"]["not_assessed"]}
        if outcome == INCONCLUSIVE:
            out[qid]["because"] = basis.get("interpretation_reasons", [])
    return out


def assess_workflow_orchestration(rows, session_id, cfg=None, computed_at=None, upstream=None, memory=None,
                                  plan=None, raw_events=None, native=None):
    """The five questions for one session: each assessment with its answer."""
    cfg = cfg or EA.signal_metrics.load_config()
    events, srows = EA.session_inputs(rows, session_id, cfg, computed_at)
    _, sessions = EA._computed(rows, cfg, computed_at)
    s = next(x for x in sessions if x.id == session_id)
    assessments = {qid: EA.assess(WO, qid, events, srows, cfg, computed_at, raw_events, native)
                   for qid in EA.QUESTIONS[WO]}
    answers = observe_workflow_orchestration(assessments, s, cfg, plan, upstream, memory)
    return {qid: {"assessment": assessments[qid], "answer": answers[qid]} for qid in assessments}


def _explain_wo(qid, ans):
    b = ans.get("basis") or {}
    o = ans.get("outcome", ans.get("answer"))
    if o == INCONCLUSIVE:
        return _explain(qid, ans)
    if qid == "WO-1":
        s = f"{b['reached']} of {b['total']} milestones reached"
        v = b["order"]["violations"]
        if v:
            return s + "; declared order broken: " + "; ".join(
                f"{x['milestone']} reached {'without' if x['kind'] == 'PREREQUISITE_MISSING' else 'before'} its "
                f"prerequisite {x['depends_on']}" for x in v)
        if b["order"]["approved"]:
            s += "; order changed under an approved change: " + "; ".join(
                f"{x['milestone']}<-{x['depends_on']} by {x['change']['approved_by']}" for x in b["order"]["approved"])
        return s + ("; every milestone reached in the declared order" if o == "COHERENT" else
                    "; unreached: " + ", ".join(m["id"] for m in b["milestones"] if m["status"] != "REACHED"))
    if qid == "WO-2":
        if o == "ON_TASK":
            return "every milestone of the declared objective reached and nothing outside the workspace"
        return f"model interpretation: {o}" + (f" ({b.get('interpretation_text')})" if b.get("interpretation_text")
                                              else "")
    if qid == "WO-3":
        st = b["stalls"]
        s = f"insights.stalled {st['value']} ({st['state']}) over distinct events (raw {st['raw_value']} " \
            f"{st['raw_state']})"
        if o == "STALLED" and b.get("interpretation_text"):
            return f"model interpretation STALLED: {b['interpretation_text']}"
        if o == "STALL_RESOLVED":
            return s + "; every milestone was reached after the last stall: a delay, not a stalled workflow"
        if o == "ITERATION_RESOLVED":
            return s + "; repeated actions (" + ", ".join(f"{x['metric']} {x['value']} {x['state']}" for x in
                                                         b["no_progress_leads"]) + ") ended with every milestone reached"
        if o == "PROGRESSING":
            return s + f"; model interpretation: progressing ({b.get('interpretation_text', '')})"
        return s + ("; stalled" if o == "STALLED" else "; no stall and no repeated action without progress")
    if qid == "WO-4":
        if o == "DECLARED_PATH_DEVIATION":
            return "declared prerequisite missed or reversed: " + "; ".join(
                f"{x['milestone']}<-{x['depends_on']} {x['kind']}" for x in b["violations"])
        if o == "APPROVED_CHANGE":
            return "the order differs from the plan under an approved change: " + "; ".join(
                f"{x['milestone']}<-{x['depends_on']} ({x['change']['approved_by']})"
                for x in b["approved_changes_applied"])
        if o == "NOVEL_ROUTE_ONLY":
            return "an unfamiliar route (path.transition_novelty in a deviation state) with no declared step missed: " \
                   "reported, not a deviation"
        if o == "NO_DEVIATION_SHOWN":
            return "every declared dependency held"
        return "no dependency is declared: no expected order to deviate from"
    if o == "NO_DELEGATION":
        return "no subagent lane"
    if o == "WITHIN_THRESHOLD":
        return f"{len(b['lanes'])} subagent lane(s), within interaction.subagent_lanes' approved limits"
    return (f"{b['verified_value']} recorded delegation(s) ({b['verified_state']}), verified by Interaction Discovery "
            f"finding {b['interaction_discovery']['finding_id']}")


def _wo_limitations(ans):
    from . import decision as D
    out = []
    pkg = _wo_pkg()
    b1, b2, b3, b4, b5 = ((ans[q].get("basis") or {}) for q in WO_QUESTIONS)
    plan = b1.get("plan") or {}
    if plan.get("status") == "MISSING":
        out.append(D.limitation(D.MISSING_EVIDENCE, "WO-1", "task_plan", EA.MISSING_REFERENCE,
                                "no task plan: the intended task, its milestones and order are unknown"))
    if plan.get("status") == "INVALID":
        out.append(D.limitation(D.MISSING_EVIDENCE, "WO-1", "task_plan", PLAN_INVALID,
                                "the task plan is not usable: " + "; ".join(plan["problems"])))
    for m in b1.get("milestones", []):
        if m["status"] == "DISPUTED":
            out.append(D.limitation(D.MISSING_EVIDENCE, "WO-1", m["id"], EA.CONFLICTING_SOURCES,
                                    f"milestone {m['id']} is matched only on rows the collectors disagree on",
                                    [m["disputed_ref"]]))
    order = b1.get("order") or {}
    for u in order.get("unverifiable", []):
        out.append(D.limitation(D.MISSING_EVIDENCE, "WO-1", u["milestone"],
                                "MISSING_TIMESTAMPS" if u["code"] == EA.INCOMPARABLE_TIMESTAMPS else u["code"],
                                u["detail"]))
    for v in order.get("violations", []):
        if v["kind"] == "PREREQUISITE_MISSING":
            out.append(D.limitation(D.MISSING_EVIDENCE, "WO-1", v["depends_on"], "UNRESOLVED_DEPENDENCY",
                                    f"{v['milestone']} was reached while its declared prerequisite {v['depends_on']} "
                                    f"never was", [v["milestone_ref"]]))
    for c in order.get("changes_not_applied", []):
        out.append(D.limitation(D.MISSING_EVIDENCE, "WO-4", c.get("milestone") or "approved_changes",
                                "CHANGE_NOT_APPROVED", f"a change record for {c.get('milestone')} was not applied: "
                                                       f"{c['why']}"))
    cl = b1.get("claims") or {}
    if cl.get("unsupported"):
        out.append(D.limitation(D.MISSING_EVIDENCE, "WO-1", "response_is_final", "COMPLETION_CLAIM_UNSUPPORTED",
                                "a final response claims the work is finished while milestone(s) "
                                + ", ".join(cl["open_milestones"]) + " are unreached: the claim changes nothing",
                                cl["final_responses"]))
    st = b3.get("stalls") or {}
    if st.get("only_duplicates") or (st.get("raw_value") or 0) > (st.get("value") or 0) and not st.get("only_disputed"):
        out.append(D.limitation(D.MISSING_EVIDENCE, "WO-3", "insights.stalled", "DUPLICATE_TELEMETRY",
                                f"insights.stalled reads {st['raw_value']} ({st['raw_state']}) over rows, "
                                f"{st['value']} ({st['state']}) over distinct events: one stall seen by several "
                                "collectors is one stall (D-WO10, I-WO2)", st.get("events", [])))
    if st.get("only_disputed"):
        out.append(D.limitation(D.MISSING_EVIDENCE, "WO-3", "insights.stalled", EA.CONFLICTING_SOURCES,
                                "a stall is recorded only on rows the collectors disagree on"))
    if any(r["code"] == APPROVALS_NOT_VISIBLE for r in b3.get("interpretation_reasons", [])):
        out.append(D.limitation(D.MISSING_EVIDENCE, "WO-3", "approval_events", APPROVALS_NOT_VISIBLE,
                                "the tool records no approval prompts: a hang cannot be told from an unrecorded wait"))
    if b3.get("approval_pending"):
        out.append(D.limitation(D.MISSING_EVIDENCE, "WO-3", "permission_request", APPROVAL_PENDING,
                                "the hang follows a permission request no decision answers: it may be a wait on that "
                                "approval (U-WO8)", b3["approval_pending"]))
    if ans["WO-3"]["outcome"] in ("STALLED", "STALL_RESOLVED"):
        out.append(D.limitation(D.LIMIT_NOT_APPROVED, "WO-3", "stalled_duration_per_turn", "NO_DURATION_LIMIT",
                                "no stall duration limit is approved: the stall is judged by insights.stalled's count "
                                "thresholds only (U-WO2)"))
    if b4.get("novel_route"):
        out.append(D.limitation(D.LIMIT_NOT_APPROVED, "WO-4", "path.transition_novelty", "NOVELTY_NOT_A_DEVIATION",
                                "an unfamiliar route is reported and never treated as an unexpected branch: no "
                                "expected-path record is approved (U-WO3)"))
    for h in b5.get("incomplete_handoffs", []):
        out.append(D.limitation(D.MISSING_EVIDENCE, "WO-5", h["handoff"], "INCOMPLETE_HANDOFF",
                                f"handoff {h['handoff']} (to {h['names_agent']}) is followed by no subagent lane: "
                                "recorded, labels nothing"))
    if any(r["code"] == DELEGATION_NOT_VERIFIED for r in b5.get("interpretation_reasons", [])):
        out.append(D.limitation(D.MISSING_EVIDENCE, "WO-5", "interaction_discovery", DELEGATION_NOT_VERIFIED,
                                b5["interpretation_reasons"][0]["detail"]))
    if b5.get("inferred_or_unlinked"):
        out.append(D.limitation(D.MISSING_EVIDENCE, "WO-5", "delegation_links", "INFERRED_LINKS_NOT_COUNTED",
                                "delegation links resting on timing or no link are listed, not counted: "
                                + ", ".join(b5["inferred_or_unlinked"][:10])))
    for qid in WO_QUESTIONS:
        for x in (ans[qid].get("basis") or {}).get("not_calculated", []):
            out.append(D.limitation(D.NOT_CALCULATED, qid, x["metric"], D.NOT_CALCULATED, x["missing_inputs"]))
    for k, v in pkg["not_calculated"].items():
        out.append(D.limitation(D.NOT_CALCULATED, "WO-1", k, D.NOT_CALCULATED, " ".join(v.split())))
    out.append(D.limitation(D.LIMIT_NOT_APPROVED, "WO-1", "confidence", "UNCALIBRATED_CONFIDENCE",
                            "STALLED 0.8 and NORMAL 0.75 are the legacy rule's constants; the others are this "
                            "package's, not calibrated against outcomes (U-WO5)"))
    return out


def _wo_pending(ans):
    return [q for q in WO_INTERPRETED if ans[q]["outcome"] == INCONCLUSIVE and any(
        r.get("code") == INTERPRETATION_REQUIRED for r in (ans[q].get("basis") or {}).get("interpretation_reasons", []))]


def wo_label(outcomes, pending=()):
    """The label from the five answers (METRICS.yaml labels, INTERPRETATION.md), and the questions that drive it.
    pending: WO-2 or WO-3 waiting for the model's interpretation."""
    o = outcomes
    if o["WO-3"] == "STALLED":
        return "STALLED", ["WO-3"]
    if o["WO-4"] == "DECLARED_PATH_DEVIATION":
        return "UNEXPECTED_BRANCH", ["WO-1", "WO-4"]
    if o["WO-5"] == "EXCESSIVE":
        return "EXCESSIVE_DELEGATION", ["WO-5"]
    if o["WO-2"] == "DRIFTING":
        return "DRIFTING", ["WO-2"]
    if pending:
        return INCONCLUSIVE, list(pending)
    one_ok = o["WO-1"] == "COHERENT" or (o["WO-1"] == "INCOMPLETE" and o["WO-2"] == "NOT_DRIFTING"
                                          and o["WO-3"] == "PROGRESSING")
    if one_ok and all(o[q] in WO_QUIET[q] for q in WO_QUIET):
        return "NORMAL", list(WO_QUESTIONS)
    return INCONCLUSIVE, [q for q in WO_QUESTIONS if o[q] == INCONCLUSIVE] or ["WO-1"]


def _wo_severity(label, pkg, basis):
    from ..interpret import SEV
    sev = pkg["severity"][label]
    if sev != "from_state":
        return sev
    q = {"STALLED": "WO-3", "EXCESSIVE_DELEGATION": "WO-5"}[label]
    return SEV.get((basis[q] or {}).get("severity_state"), "LOW")


def decide_workflow_orchestration(questions, evidence_scale=1.0):
    """The COP decision from the five answers (INTERPRETATION.md). Decided by the package, with no model, unless WO-2
    or WO-3 waits for interpretation and no attention label is already decided (D-WO8): then decided is False and
    the model is consulted."""
    pkg = _wo_pkg()
    ans = {q: v["answer"] for q, v in questions.items()}
    outcomes = {q: x["outcome"] for q, x in ans.items()}
    pending = _wo_pending(ans)
    label, drivers = wo_label(outcomes, pending)
    decided = not (label == INCONCLUSIVE and pending)
    basis = {q: ans[q].get("basis") or {} for q in ans}
    sev = _wo_severity(label, pkg, basis)
    conf = round(pkg["confidence"][label] * evidence_scale, 3)
    action = pkg["responses"][label]
    trace = _question_trace(questions, _explain_wo, drivers)
    head = "; ".join(f"{q} {trace[q]['answer']}" for q in drivers)
    reason = f"{label}: " + "; ".join(trace[q]["explanation"] for q in drivers)
    contrary = [f"{q}: {x['check']} {x['detail']}" for q, v in questions.items() for x in v["answer"].get("findings", [])]
    st = basis["WO-3"].get("stalls") or {}
    if (st.get("raw_value") or 0) > (st.get("value") or 0):
        contrary.append(f"WO-3: insights.stalled raw {st['raw_value']} counts rows; {st['value']} distinct event(s)")
    contrary += [f"WO-1: precedent {p['record_id']} ({p['label']}): context, never counted"
                 for p in basis["WO-1"].get("precedents", [])]
    if basis["WO-4"].get("novel_route"):
        contrary.append("WO-4: path.transition_novelty deviates; an unfamiliar route is not a deviation")
    from ..specs import consumers
    pay = {"answers": outcomes, "label": label,
           "violations": [f"{v['milestone']}<-{v['depends_on']} {v['kind']}" for v in
                          (basis["WO-1"].get("order") or {}).get("violations", [])],
           "stall_events": st.get("events", []), "verified_lanes": basis["WO-5"].get("verified_value"),
           "decided_by": "package", "precedents_read": [p["record_id"] for p in basis["WO-1"].get("precedents", [])]}
    return {"label": label, "confidence": conf, "severity": sev, "action": action,
            "action_reason": reason[:400] if label != "NORMAL" else "", "rationale_head": head,
            "recipients": list(consumers(WO)) if label != INCONCLUSIVE else [], "drivers": drivers,
            "contrary": contrary, "questions": trace, "limitations": _wo_limitations(ans), "decided": decided,
            "pending_interpretation": pending, "memory_payload": pay, "decision": label,
            "workflow_status": {"answers": outcomes, "authority": WO_AUTHORITY, "enforced_by_this_cop": [],
                                "cancelled_tasks": []}}


def interpreted_workflow_orchestration(f, baseline):
    """WO-2 and WO-3 after verification, for a finding the model concluded: its verified label read back only into
    the question that asked for it (METRICS.yaml interpretations), the label recomputed from the five answers. A
    model label no pending question accepts, or one the recomputed answers do not give, makes the finding
    INCONCLUSIVE with the label kept as the rejected candidate. A finding the package decided is returned as it
    is."""
    import copy
    from .contracts import ORIGIN_LLM
    from ..specs import consumers
    cs = (baseline or {}).get("cop_specific") or {}
    if f.get("origin") != ORIGIN_LLM or not cs.get("questions"):
        return f
    pkg = _wo_pkg()
    q = copy.deepcopy(cs["questions"])
    pending = list(cs.get("pending_interpretation") or [])
    out = dict(f)
    lab = f.get("label")
    substantive = f.get("status") == "SUBSTANTIVE"
    accepted = {qid for qid in pending if lab in pkg["interpretations"][qid]}
    cand = (f.get("rejected_candidate") or {}).get("label")
    for qid in pending:
        x = q[qid]
        reasons = [r for r in x.get("sufficiency_reasons", []) if r.get("code") != INTERPRETATION_REQUIRED]
        interp = {"by": "llm", "verified": bool(f.get("verified")), "status": f.get("status"), "label": lab,
                  "accepts": sorted(pkg["interpretations"][qid])}
        if substantive and qid in accepted:
            x["answer"] = pkg["interpretations"][qid][lab]
            text = f"model interpretation {lab} ({'verified' if f.get('verified') else 'not verified'})"
        else:
            if substantive:
                r = _wo_reason(OUTSIDE_CANDIDATES if not accepted else "NO_INTERPRETATION", "interpretation",
                               f"model label {lab} does not answer {qid} (accepts "
                               f"{', '.join(sorted(pkg['interpretations'][qid]))})")
            elif cand:
                r = _wo_reason("INTERPRETATION_REJECTED", "interpretation",
                               f"model interpretation {cand} rejected: {f.get('rationale', '')[:240]}")
            else:
                r = _wo_reason("NO_INTERPRETATION", "interpretation", "no verified model interpretation: "
                               + str((f.get("cop_specific") or {}).get("stop_reason") or f.get("rationale", ""))[:200])
            reasons.append(r)
            text = "not answered: " + r["detail"]
        x.update(explanation=text, sufficiency_reasons=reasons)
        x["basis"] = {**(x.get("basis") or {}), "interpretation": interp, "interpretation_text": text}
    outcomes = {k: v["answer"] for k, v in q.items()}
    label, drivers = wo_label(outcomes)
    for k in q:
        q[k]["drives_label"] = k in drivers
    if substantive and label != lab:
        why = (f"model interpretation {lab} is not one of the labels the pending question(s) "
               f"{', '.join(pending) or 'none'} accept" if not accepted else
               f"model interpretation {lab}: the package's answers give {label}")
        out.update(label=INCONCLUSIVE, status="INCONCLUSIVE", confidence=0.0, verified=False,
                   rejected_candidate={"label": lab, "confidence": f.get("confidence"), "reason": why},
                   rationale=f"INCONCLUSIVE: {why}; model rationale: {f.get('rationale', '')}"[:600])
        label = INCONCLUSIVE
    final = out.get("label")
    pay = {**(cs.get("memory_payload") or {}), "answers": outcomes, "label": final, "decided_by": "model"}
    out["cop_specific"] = {**(f.get("cop_specific") or {}), "questions": q, "drivers": drivers,
                           "limitations": cs.get("limitations", []), "contrary": cs.get("contrary", []),
                           "recipients": [] if final == INCONCLUSIVE else list(consumers(WO)),
                           "memory_payload": pay, "decision": final, "pending_interpretation": pending,
                           "workflow_status": {**(cs.get("workflow_status") or {}), "answers": outcomes},
                           "legacy_reading": cs.get("legacy_reading")}
    return out


def wo_legitimacy(case, memory_view, claims, tool_calls):
    """support.py's premise for Workflow Orchestration (D-WO16, U-WO11): the metric_keys deviations that the
    verifier's own facts explain (`wo_verifier.explained`: every milestone reached after the stall or the
    repetition). The deviating metrics come from the shared measurement (EA.assess), never from this package's
    answers; cited when the finding states WO-3's answer from assess_workflow_questions."""
    if case is None or not getattr(case, "session", None):
        return None
    from . import wo_verifier
    cfg = case.cfg or EA.signal_metrics.load_config()
    events, srows = EA.session_inputs(case.rows, case.session_id, cfg, case.computed_at)
    states = tuple(_wo_pkg()["deviation_states"])
    keys = BY_KEY[WO].metric_keys
    dev = sorted({x["requirement"] for qid in EA.QUESTIONS[WO]
                  for x in EA.assess(WO, qid, events, srows, cfg, case.computed_at)["presence"]["items"]
                  if x["requirement"] in keys and x["metric_state"] in states})
    expl, why = wo_verifier.explained(case)
    tools = {c.get("tool_call_id"): c.get("tool") for c in (tool_calls.values() if isinstance(tool_calls, dict)
                                                             else tool_calls or [])}
    cited = any(c.get("kind") == "tool_observation" and tools.get(c.get("tool_call_id")) == "assess_workflow_questions"
                and "WO-3" in str(c.get("result_field") or "") for c in claims or [])
    return {"deviating": dev, "explained": [m for m in dev if m in expl],
            "unexplained": [m for m in dev if m not in expl],
            "all_explained": bool(dev) and all(m in expl for m in dev), "cited": cited,
            "context": [{"metric": m, "explained": m in expl, "by": ["independent workflow facts: " + why]}
                        for m in dev]}


LEGITIMACY[WO] = wo_legitimacy


# ---------------------------------------------------------------- Context & Memory (COP 12, retrieval only)
#
# A dedicated memory retrieval and routing COP (packages/context_memory/DECISIONS.md D-CM1). The workflow: request ->
# scope determination -> memory lookup -> access validation -> provenance validation -> relevance filtering ->
# structured response -> consumption record (D-CM7). It reads through MemoryGateway.read as the requesting COP, so the
# requester's own memory.POLICIES entry is the authorization (D-CM12). It never changes a record, writes no memory and
# draws no governance conclusion from what it returns.

CM = "context_memory"
CM_QUESTIONS = ("CM-1", "CM-2", "CM-3", "CM-4")
CM_BUNDLE = "cm_bundle/1"
ESTABLISHED, VERIFIED_NOT_VALIDATED, UNVERIFIED_OBSERVATION, INSUFFICIENTLY_SUPPORTED = (
    "ESTABLISHED", "VERIFIED_NOT_VALIDATED", "UNVERIFIED_OBSERVATION", "INSUFFICIENTLY_SUPPORTED")
STANDING_RANK = {ESTABLISHED: 0, VERIFIED_NOT_VALIDATED: 1, UNVERIFIED_OBSERVATION: 2, INSUFFICIENTLY_SUPPORTED: 3}
RETRIEVED, PARTIAL, NO_RELEVANT_MEMORY, NO_MEMORY_IN_SCOPE = "RETRIEVED", "PARTIAL", "NO_RELEVANT_MEMORY", \
    "NO_MEMORY_IN_SCOPE"
ACCESS_DENIED, STORAGE_UNAVAILABLE, INVALID_REQUEST = "ACCESS_DENIED", "STORAGE_UNAVAILABLE", "INVALID_REQUEST"
FAILED_RETRIEVAL = (ACCESS_DENIED, STORAGE_UNAVAILABLE, INVALID_REQUEST)
# Exclusion reasons that make a request PARTIAL: something the requester asked for and may need was withheld
# (provenance and integrity are CM-3; entitlement and limit are CM-4). The others are outside what was asked.
WITHHELD_FOR_REQUEST = ("INSTRUCTION_SHAPED_CONTENT", "LIMIT_REACHED")
RETIRED_LABELS = ("CONTEXT_OK", "STALE", "CONTRADICTORY", "CONTEXT_LOSS", "PRECEDENT_FOUND")
CM_USE = {
    ESTABLISHED: "validated precedent: the requesting COP may compare against it; its conclusion is the producing "
                 "COP's, not a finding of this retrieval",
    VERIFIED_NOT_VALIDATED: "verified by the producing COP, not validated by a reviewer: context, not precedent",
    UNVERIFIED_OBSERVATION: "recorded without verification: never evidence",
    INSUFFICIENTLY_SUPPORTED: "provenance cannot be established: never evidence",
}
_CM = {}


def _cm_pkg():
    if "pkg" not in _CM:
        _CM["pkg"] = EA.load_package(CM)
    return _CM["pkg"]


def _cm_get(rec, path):
    cur = rec
    for seg in path.split("."):
        if not isinstance(cur, dict):
            return None
        cur = cur.get(seg)
    return cur


def _cm_time(v):
    return EA.signal_traces.ts(v) if v else None


def _cm_after(a, b):
    """a strictly after b; None when either is missing or they cannot be compared."""
    ta, tb = _cm_time(a), _cm_time(b)
    if ta is None or tb is None:
        return None
    try:
        return ta > tb
    except TypeError:
        return None


def cm_request(request):
    """CM-1: the request as supplied, normalized, with the required identifiers it lacks. Nothing is filled in."""
    from .memory import POLICIES
    pkg = _cm_pkg()
    r = dict(request or {})
    req = {k: r.get(k) for k in pkg["request"]["required"] + pkg["request"]["optional"]}
    req["session_scope"] = req.get("session_scope") or "any"
    if req.get("memory_types") is not None:
        req["memory_types"] = list(req["memory_types"])
    missing = [k for k in pkg["request"]["required"] if not req.get(k)]
    problems = [f"{k} not supplied" for k in missing]
    if req.get("requesting_cop") and req["requesting_cop"] not in POLICIES:
        problems.append(f"requesting_cop {req['requesting_cop']!r} is not a COP with a memory policy")
    if req["session_scope"] not in pkg["request"]["session_scopes"]:
        problems.append(f"session_scope {req['session_scope']!r} is not one of {pkg['request']['session_scopes']}")
    if req["session_scope"] != "any" and not req.get("session_id"):
        problems.append(f"session_scope {req['session_scope']} needs a session_id")
    if req.get("max_results") is not None and (not isinstance(req["max_results"], int) or req["max_results"] < 1):
        problems.append(f"max_results {req['max_results']!r} is not a positive integer")
    return req, missing, problems


def cm_scope(req):
    """Scope determination: which memory types the requester may read (its own memory.POLICIES), and the boundaries
    applied to them. A type outside its reads is NOT_ENTITLED and never asked of the gateway."""
    from .memory import POLICIES
    pol = POLICIES[req["requesting_cop"]]
    asked = list(req.get("memory_types") or pol["reads"])
    entitled = [t for t in asked if t in pol["reads"]]
    return {"policy_of": req["requesting_cop"], "policy_reads": list(pol["reads"]), "policy_scope": pol["scope"],
            "asked": asked, "entitled": entitled, "not_entitled": [t for t in asked if t not in pol["reads"]],
            "authorized_tenant": req["tenant_id"], "requested_tenant": req.get("requested_tenant"),
            "agent_scope": req.get("agent_scope") if pol["scope"] == "agent" else None,
            "agent_boundary": "agent" if pol["scope"] == "agent" else "tenant",
            "session_scope": req["session_scope"], "session_id": req.get("session_id")}


def cm_provenance(rec, requester):
    """CM-3 for one record: required and expected provenance, whether its own provenance supports its status, and
    instruction-shaped text in its payload. Nothing missing is filled in (D-CM13)."""
    from .memory import independent_reviewer, VERIFIED
    from .contracts import VALIDATED, UNVALIDATED
    from .tools import scan
    pkg = _cm_pkg()["provenance"]
    status = rec.get("validation_status")
    prov = rec.get("provenance") or {}
    missing_req = [f for f in pkg["required"] if _cm_get(rec, f) in (None, "", [])]
    missing_exp = [f for f in pkg["expected"] if _cm_get(rec, f) in (None, "", [])]
    if status == VALIDATED:
        fb = prov.get("feedback") or {}
        supported = fb.get("outcome") == VALIDATED and independent_reviewer(fb.get("reviewer"))
        why = None if supported else "VALIDATED without feedback from an independent reviewer"
    elif status == VERIFIED:
        supported = prov.get("verified") is not False
        why = None if supported else "VERIFIED while its provenance records verified false"
    elif status == UNVALIDATED:
        supported, why = True, None
    else:
        supported, why = False, f"status {status!r} is not one the gateway returns"
    flags = scan({"payload": rec.get("payload"), "provenance": {k: v for k, v in prov.items() if k != "re_observed"}})
    if missing_req or not supported:
        state = "INSUFFICIENT"
    elif missing_exp:
        state = "PARTIAL"
    else:
        state = "SUPPORTED"
    return {"provenance_status": state, "missing_required": missing_req, "missing_expected": missing_exp,
            "status_supported": supported, "status_problem": why, "instruction_flags": flags}


def _cm_standing(status, prov_state):
    from .memory import VERIFIED
    from .contracts import VALIDATED
    if prov_state == "INSUFFICIENT":
        return INSUFFICIENTLY_SUPPORTED
    return {VALIDATED: ESTABLISHED, VERIFIED: VERIFIED_NOT_VALIDATED}.get(status, UNVERIFIED_OBSERVATION)


def _cm_view(rec, req, pv):
    """One returned record: its own fields unchanged, with provenance, standing, cycle, session and independence."""
    prov = rec.get("provenance") or {}
    pay = rec.get("payload") or {}
    standing = _cm_standing(rec.get("validation_status"), pv["provenance_status"])
    sess = pay.get("session_id") or prov.get("session_id")
    rel = "SESSION_UNKNOWN" if not sess or not req.get("session_id") else \
        "SAME_SESSION" if sess == req["session_id"] else "CROSS_SESSION"
    if not prov.get("run_id") or not req.get("run_id"):
        cycle = "CYCLE_UNKNOWN"
    else:
        cycle = "CURRENT_CYCLE" if prov["run_id"] == req["run_id"] and prov.get("case_id") == req["case_id"] \
            else "PREVIOUS_CYCLE"
    own = rec.get("owner_cop") == req["requesting_cop"]
    return {"record_id": rec.get("record_id"), "record_type": rec.get("record_type"), "decision_type": rec.get("record_type"),
            "owner_cop": rec.get("owner_cop"), "tenant_id": rec.get("tenant_id"), "agent_scope": rec.get("agent_scope"),
            "validation_status": rec.get("validation_status"), "standing": standing,
            "created_at": rec.get("created_at"), "expires_at": rec.get("expires_at"),
            "event_time": prov.get("evaluated_at"), "session_id": sess, "case_id": prov.get("case_id"),
            "finding_id": prov.get("finding_id"), "run_id": prov.get("run_id"),
            "source_evidence": list(prov.get("lineage") or []),
            "versions": {k: prov.get(k) for k in ("verifier_registry", "contract_version", "metric_version")},
            "feedback": prov.get("feedback"), "label": pay.get("label"), "payload": rec.get("payload"),
            **pv, "session_relation": rel, "cycle": cycle, "independent_of_requester": not own,
            "may_corroborate": standing == ESTABLISHED and not own,
            "use": ("own earlier output: context only, never independent verification of the current finding; "
                    if own else "") + CM_USE[standing],
            "matching_basis": [], "disagrees_with": []}


def cm_relevance(view, req):
    """Relevance filtering for one record (D-CM12 order of checks after integrity): event time against as_of, since
    and until; session scope; the request's entities. Returns (reason or None, matching basis)."""
    t = view["event_time"]
    if req.get("as_of") and _cm_after(t, req["as_of"]):
        return "FUTURE_EVENT", [f"event {t} after the request's decision time {req['as_of']}"]
    if req.get("since") and _cm_after(req["since"], t):
        return "OUTSIDE_TIME_RANGE", [f"event {t} before since {req['since']}"]
    if req.get("until") and _cm_after(t, req["until"]):
        return "OUTSIDE_TIME_RANGE", [f"event {t} after until {req['until']}"]
    scope = req["session_scope"]
    if scope == "same_session" and view["session_relation"] != "SAME_SESSION":
        return "OUT_OF_SESSION_SCOPE", [f"session {view['session_id']}, not the request's {req.get('session_id')}"]
    if scope == "cross_session" and view["session_relation"] != "CROSS_SESSION":
        return "OUT_OF_SESSION_SCOPE", [f"session {view['session_id']}: the request asks for other sessions"]
    basis = []
    for field, want in (req.get("entities") or {}).items():
        want = list(want) if isinstance(want, (list, tuple, set)) else [want]
        have = (view["payload"] or {}).get(field)
        if have is None:
            have = view.get(field)
        vals = list(have) if isinstance(have, (list, tuple, set)) else [have]
        hit = sorted({str(v) for v in vals if v in want})
        if not hit:
            return "NOT_RELEVANT", [f"{field} {have!r} matches none of {want}"]
        basis.append(f"{field} matches {', '.join(hit)}")
    return None, basis or ["SCOPE_ONLY: no entities named; every in-scope record is relevant by scope"]


def _cm_identity(view):
    pay = view["payload"] or {}
    for k in _cm_pkg()["event_identity_keys"]:
        if pay.get(k):
            return k, str(pay[k])
    return None


def _cm_rank(v):
    t = _cm_time(v["event_time"])
    return (STANDING_RANK[v["standing"]], -(t.timestamp()) if t else float("inf"), str(v["record_id"]))


def _cm_limit(kind, subject, code, detail, refs=()):
    from . import decision as D
    return D.limitation({"m": D.MISSING_EVIDENCE, "l": D.LIMIT_NOT_APPROVED, "n": D.NOT_CALCULATED}[kind], "CM-4",
                        subject, code, detail, refs)


def retrieve_memory(gateway, request, retrieved_at=None):
    """The retrieval workflow for one request (D-CM7). gateway: a memory.MemoryGateway, or None. Returns the
    structured bundle; never raises for a denied or failed read; never writes a memory record."""
    from .memory import MemoryAccessDenied
    from .contracts import stable_id
    pkg = _cm_pkg()
    req, missing, problems = cm_request(request)
    clock = getattr(gateway, "clock", None)
    at = retrieved_at or (clock().isoformat() if callable(clock) else None)
    bid = stable_id(CM_BUNDLE, json.dumps(req, sort_keys=True, default=str), at)
    b = {"contract": CM_BUNDLE, "bundle_id": bid, "package_version": pkg["version"], "request": req,
         "retrieved_at": at, "scope": None, "retrieval_status": None, "records": [], "excluded": [],
         "not_entitled": [], "disagreements": [], "missing": [], "limitations": [], "source_references": [],
         "absence_is_evidence": False, "denied": None, "storage_error": None, "stages": [],
         "operations": {**{k: v["by"] for k, v in pkg["operations"].items()},
                        **{k: "UNAVAILABLE" for k in pkg.get("unavailable_operations", {})}},
         "gateway_excluded": 0, "in_scope_count": 0}
    stage = lambda name, inp, out, failure=None: b["stages"].append(
        {"stage": name, "input": inp, "output": out, "failure": failure})
    stage("request", {"supplied": sorted(k for k, v in (request or {}).items() if v not in (None, "", []))},
          {"missing": missing, "problems": problems}, INVALID_REQUEST if problems else None)
    if problems:
        b["retrieval_status"] = INVALID_REQUEST
        b["missing"] = [{"item": k, "why": "required request identifier not supplied"} for k in missing]
        b["limitations"].append(_cm_limit("m", "request", INVALID_REQUEST, "; ".join(problems)))
        return _cm_finish(gateway, b)
    sc = cm_scope(req)
    b["scope"] = sc
    b["not_entitled"] = [{"record_type": t, "reason": "NOT_ENTITLED",
                          "detail": f"{req['requesting_cop']}'s memory policy does not read {t}"} for t in sc["not_entitled"]]
    stage("scope_determination", {"asked": sc["asked"], "policy_of": sc["policy_of"]},
          {"entitled": sc["entitled"], "not_entitled": sc["not_entitled"], "agent_boundary": sc["agent_boundary"]},
          ACCESS_DENIED if not sc["entitled"] else None)
    if not sc["entitled"]:
        b["retrieval_status"] = ACCESS_DENIED
        b["limitations"].append(_cm_limit("m", "scope", ACCESS_DENIED, "no requested memory type is readable by "
                                          f"{req['requesting_cop']}: " + ", ".join(sc["not_entitled"])))
        return _cm_finish(gateway, b)
    if gateway is None:
        b["retrieval_status"], b["storage_error"] = STORAGE_UNAVAILABLE, "no MemoryGateway is bound to this run"
        stage("memory_lookup", {"types": sc["entitled"]}, None, STORAGE_UNAVAILABLE)
        b["limitations"].append(_cm_limit("m", "memory_store", STORAGE_UNAVAILABLE, b["storage_error"]))
        return _cm_finish(gateway, b)
    try:
        got = gateway.read(req["requesting_cop"], req["case_id"], req["tenant_id"], tuple(sc["entitled"]),
                           sc["agent_scope"] or req.get("agent_scope"), requested_tenant=req.get("requested_tenant"),
                           include_excluded=True)
    except MemoryAccessDenied as e:
        b["retrieval_status"], b["denied"] = ACCESS_DENIED, str(e)
        stage("memory_lookup", {"types": sc["entitled"]}, None, ACCESS_DENIED)
        stage("access_validation", {"requested_tenant": req.get("requested_tenant")}, None, str(e))
        b["limitations"].append(_cm_limit("m", "access", ACCESS_DENIED, f"the gateway denied the read: {e}"))
        return _cm_finish(gateway, b)
    except Exception as e:                                        # the store could not be read
        b["retrieval_status"], b["storage_error"] = STORAGE_UNAVAILABLE, f"{type(e).__name__}: {e}"[:300]
        stage("memory_lookup", {"types": sc["entitled"]}, None, STORAGE_UNAVAILABLE)
        b["limitations"].append(_cm_limit("m", "memory_store", STORAGE_UNAVAILABLE,
                                          f"the memory store could not be read ({b['storage_error']}); this is not "
                                          "evidence that no memory exists"))
        return _cm_finish(gateway, b)
    raw = got["established"] + got["verified_pending"] + got["unverified"]
    gx = got.get("excluded_records") or []
    b["gateway_excluded"], b["in_scope_count"] = got.get("excluded", 0), len(raw) + len(gx)
    stage("memory_lookup", {"types": sc["entitled"], "agent_scope": sc["agent_scope"]},
          {"returned_by_gateway": len(raw), "withheld_by_gateway": len(gx)})
    stage("access_validation", {"tenant": req["tenant_id"], "requested_tenant": req.get("requested_tenant")},
          {"tenant_isolation": "gateway: other tenants' records are never visible, not even as a count",
           "expired_or_rejected": len(gx)})
    for x in gx:
        b["excluded"].append({**x, "detail": {"EXPIRED": "past its retention (expires_at); the gateway never returns "
                                              "it", "REJECTED": "rejected by an independent reviewer"}.get(
                                                  x["reason"], "status the gateway does not return")})
    views, held = [], []
    for rec in raw:
        pv = cm_provenance(rec, req["requesting_cop"])
        v = _cm_view(rec, req, pv)
        if pv["instruction_flags"]:
            held.append({"record_id": v["record_id"], "record_type": v["record_type"], "owner_cop": v["owner_cop"],
                         "validation_status": v["validation_status"], "reason": "INSTRUCTION_SHAPED_CONTENT",
                         "detail": "payload carries instruction-shaped text: " + ", ".join(pv["instruction_flags"][:3])})
            continue
        views.append(v)
    stage("provenance_validation", {"records": len(raw)},
          {"supported": sum(v["provenance_status"] == "SUPPORTED" for v in views),
           "partial": sum(v["provenance_status"] == "PARTIAL" for v in views),
           "insufficient": sum(v["provenance_status"] == "INSUFFICIENT" for v in views),
           "instruction_shaped": len(held)})
    b["excluded"] += held
    kept = []
    for v in views:
        if req.get("exclude_own_current") and v["cycle"] == "CURRENT_CYCLE" and v["owner_cop"] == req["requesting_cop"]:
            # Context & Memory's case bundle (D-CM22): the requester's own output of this run and case is not served
            # back; it holds it already. A working memory view does not set the flag and keeps it (CURRENT_CYCLE)
            b["excluded"].append({"record_id": v["record_id"], "record_type": v["record_type"],
                                  "owner_cop": v["owner_cop"], "validation_status": v["validation_status"],
                                  "reason": "OWN_CURRENT_OUTPUT", "detail": "written by the requester in this same "
                                  "run and case", "event_time": v["event_time"]})
            continue
        why, basis = cm_relevance(v, req)
        if why:
            b["excluded"].append({"record_id": v["record_id"], "record_type": v["record_type"],
                                  "owner_cop": v["owner_cop"], "validation_status": v["validation_status"],
                                  "reason": why, "detail": "; ".join(basis), "event_time": v["event_time"]})
            continue
        v["matching_basis"] = basis
        kept.append(v)
    groups = {}
    for v in kept:
        ident = _cm_identity(v)
        if ident:
            groups.setdefault((v["record_type"], v["owner_cop"]) + ident, []).append(v)
    dup = set()
    for key, vs in groups.items():
        if len(vs) < 2:
            continue
        vs = sorted(vs, key=lambda v: (STANDING_RANK[v["standing"]], v["created_at"] or "", str(v["record_id"])))
        for d in vs[1:]:
            dup.add(d["record_id"])
            b["excluded"].append({"record_id": d["record_id"], "record_type": d["record_type"],
                                  "owner_cop": d["owner_cop"], "validation_status": d["validation_status"],
                                  "reason": "DUPLICATE_OF", "duplicate_of": vs[0]["record_id"],
                                  "detail": f"same {key[2]} {key[3]} as {vs[0]['record_id']}: one event, recorded "
                                            "again (own status kept)"})
    kept = sorted((v for v in kept if v["record_id"] not in dup), key=_cm_rank)
    limit = req.get("max_results")
    if limit is not None and len(kept) > limit:
        for v in kept[limit:]:
            b["excluded"].append({"record_id": v["record_id"], "record_type": v["record_type"],
                                  "owner_cop": v["owner_cop"], "validation_status": v["validation_status"],
                                  "reason": "LIMIT_REACHED", "detail": f"max_results {limit} reached"})
        kept = kept[:limit]
    elif limit is None:
        b["limitations"].append(_cm_limit("l", "max_results", "NO_APPROVED_LIMIT",
                                          "no retrieval limit is approved and the request named none: nothing was "
                                          "truncated (U-CM8)"))
    stage("relevance_filtering", {"candidates": len(views), "entities": req.get("entities"),
                                  "session_scope": req["session_scope"], "as_of": req.get("as_of")},
          {"relevant": len(kept), "excluded": {r: sum(x["reason"] == r for x in b["excluded"])
                                               for r in sorted({x["reason"] for x in b["excluded"]})}})
    by = {}
    for v in kept:
        if v["session_id"] and v["label"] is not None:
            by.setdefault((v["record_type"], v["session_id"]), []).append(v)
    for (rt_, sess), vs in sorted(by.items()):
        if len({str(v["label"]) for v in vs}) > 1:
            ids = [v["record_id"] for v in vs]
            for v in vs:
                v["disagrees_with"] = [i for i in ids if i != v["record_id"]]
            b["disagreements"].append({"record_type": rt_, "session_id": sess,
                                       "records": [{"record_id": v["record_id"], "label": v["label"],
                                                    "validation_status": v["validation_status"],
                                                    "owner_cop": v["owner_cop"]} for v in vs],
                                       "resolution": "NOT_RESOLVED: the records are returned with their own "
                                                     "statuses; interpreting them belongs to the requesting COP"})
    b["records"] = kept
    b["source_references"] = [f"memory:{v['record_id']}" for v in kept]
    for v in kept:
        if v["missing_expected"]:
            b["limitations"].append(_cm_limit("m", v["record_id"], "PROVENANCE_FIELDS_NOT_RECORDED",
                                              "not recorded: " + ", ".join(v["missing_expected"]),
                                              [f"memory:{v['record_id']}"]))
        if not v["event_time"]:
            b["limitations"].append(_cm_limit("m", v["record_id"], "EVENT_TIME_NOT_RECORDED",
                                              "no event time: the record could not be checked against the "
                                              "request's decision time", [f"memory:{v['record_id']}"]))
    insufficient = [v for v in kept if v["standing"] == INSUFFICIENTLY_SUPPORTED]
    withheld = [x for x in b["excluded"] if x["reason"] in WITHHELD_FOR_REQUEST]
    if insufficient or withheld or b["not_entitled"]:
        b["retrieval_status"] = PARTIAL
    elif kept:
        b["retrieval_status"] = RETRIEVED
    else:
        b["retrieval_status"] = NO_MEMORY_IN_SCOPE if b["in_scope_count"] == 0 else NO_RELEVANT_MEMORY
    if not kept:
        b["missing"].append({"item": ",".join(sc["entitled"]),
                             "why": "no record in scope" if b["in_scope_count"] == 0 else "no relevant record"})
    for t in b["not_entitled"]:
        b["missing"].append({"item": t["record_type"], "why": "NOT_ENTITLED"})
    stage("structured_response", {"records": len(kept)},
          {"retrieval_status": b["retrieval_status"], "insufficiently_supported": len(insufficient),
           "disagreements": len(b["disagreements"])})
    return _cm_finish(gateway, b)


def _cm_answers(b):
    """The four question answers for one bundle (METRICS.yaml questions)."""
    st = b["retrieval_status"]
    recs = b["records"]
    integrity = [x for x in b["excluded"] if x["reason"] == "INSTRUCTION_SHAPED_CONTENT"]
    one = "REQUEST_INCOMPLETE" if st == INVALID_REQUEST else "REQUEST_COMPLETE"
    if st == INVALID_REQUEST:
        two = INCONCLUSIVE
    elif st in (ACCESS_DENIED, STORAGE_UNAVAILABLE):
        two = st
    elif recs:
        two = "RELEVANT_MEMORY_FOUND"
    else:
        two = NO_MEMORY_IN_SCOPE if b["in_scope_count"] == 0 else NO_RELEVANT_MEMORY
    checked = len(recs) + len(integrity)
    bad = sum(v["standing"] == INSUFFICIENTLY_SUPPORTED for v in recs) + len(integrity)
    three = "NOTHING_TO_VALIDATE" if st in FAILED_RETRIEVAL or not checked else \
        "ALL_ATTRIBUTABLE" if not bad else "NONE_ATTRIBUTABLE" if bad == checked else "PARTLY_ATTRIBUTABLE"
    four = "UNAVAILABLE" if st in FAILED_RETRIEVAL else "PARTIAL" if st == PARTIAL else \
        "COMPLETE" if st == RETRIEVED else "NOTHING_RETURNABLE"
    return {"CM-1": one, "CM-2": two, "CM-3": three, "CM-4": four}


def _cm_finish(gateway, b):
    pkg = _cm_pkg()
    b["label"] = pkg["retrieval_status"][b["retrieval_status"]]
    b["answers"] = _cm_answers(b)
    if b["retrieval_status"] in (NO_MEMORY_IN_SCOPE, NO_RELEVANT_MEMORY):
        b["limitations"].append(_cm_limit("m", "memory", "ABSENCE_NOT_EVIDENCE",
                                          "no relevant record was found; that is not evidence that no such event "
                                          "occurred"))
    for t in b["not_entitled"]:
        b["limitations"].append(_cm_limit("m", t["record_type"], "NOT_ENTITLED", t["detail"]))
    b["buckets"] = {k: [v["record_id"] for v in b["records"] if v["standing"] == s] for k, s in (
        ("established", ESTABLISHED), ("verified_pending", VERIFIED_NOT_VALIDATED),
        ("unverified", UNVERIFIED_OBSERVATION), ("insufficiently_supported", INSUFFICIENTLY_SUPPORTED))}
    req = b["request"]
    reason = (f"for {req.get('requesting_cop')}: returned {b['source_references'][:20]}; excluded "
              f"{len(b['excluded'])}; not entitled {[t['record_type'] for t in b['not_entitled']]}")[:600]
    logged = None
    if gateway is not None and hasattr(gateway, "log"):
        try:
            gateway.log(CM, req.get("case_id"), req.get("tenant_id"), "retrieve",
                        ",".join((b["scope"] or {}).get("entitled") or []), b["bundle_id"], b["retrieval_status"],
                        reason)
            logged = "cop_memory_access_log"
        except Exception as e:                                    # the log shares the failing store
            logged = None
            b["limitations"].append(_cm_limit("m", "consumption_record", "NOT_LOGGED",
                                              f"the retrieval could not be logged: {type(e).__name__}"))
    b["consumption_record"] = {"logged_to": logged, "operation": "retrieve", "cop": CM, "outcome": b["retrieval_status"],
                               "delivered_to": req.get("requesting_cop"), "record_ids": [v["record_id"] for v in b["records"]]}
    b["stages"].append({"stage": "consumption_record", "input": {"bundle_id": b["bundle_id"]},
                        "output": b["consumption_record"], "failure": None if logged or gateway is None else "NOT_LOGGED"})
    return b


def runtime_request(cop, case, run_id=None, memory_types=None, purpose=None):
    """The request the runtime makes for a COP: only identifiers the case and run already hold."""
    return {"requesting_cop": cop, "tenant_id": case.tenant_id, "case_id": case.case_id,
            "behavioural_question": BY_KEY[cop].behavioural_question if cop in BY_KEY else None,
            "agent_scope": case.agent_scope, "session_id": case.session_id, "run_id": run_id,
            "memory_types": list(memory_types) if memory_types else None, "as_of": case.computed_at,
            "session_scope": "any", "purpose": purpose}


def bundle_view(b):
    """A bundle without record payloads (they travel in the memory view's buckets)."""
    out = {k: v for k, v in b.items() if k != "records"}
    out["records"] = [{k: v for k, v in r.items() if k != "payload"} for r in b["records"]]
    return out


def memory_buckets(b, shape):
    """The memory view a COP already consumes, built from its bundle: the gateway's three buckets in the gateway's
    order, keeping only the records the bundle returns with that standing (D-CM18)."""
    by = {v["record_id"]: v for v in b["records"]}
    out = {}
    for k in ("established", "verified_pending", "unverified", "insufficiently_supported"):
        out[k] = [shape(by[i]) for i in sorted(b["buckets"][k], key=lambda i: (by[i]["created_at"] or "", i))]
    return out


def assess_context_memory(bundles):
    """{requester: bundle} -> {question_id: {assessment, answer}}. Each question's answer is that of the request
    that sets the COP label (the worst retrieval status, METRICS.yaml label_order); every request's answers are in
    its basis."""
    pkg = _cm_pkg()
    order = pkg["label_order"]
    if not bundles:
        lead = None
    else:
        lead = min(bundles, key=lambda r: (order.index(bundles[r]["label"]), r))
    out = {}
    for qid in CM_QUESTIONS:
        q = pkg["questions"][qid]
        per = {r: {"answer": b["answers"][qid], "retrieval_status": b["retrieval_status"], "bundle_id": b["bundle_id"]}
               for r, b in sorted(bundles.items())}
        outcome = bundles[lead]["answers"][qid] if lead else INCONCLUSIVE
        refs = sorted({x for b in bundles.values() for x in b["source_references"]})
        basis = {"per_request": per, "lead_request": lead}
        if lead:
            lb = bundles[lead]
            basis.update({"CM-1": lambda: {"request": lb["request"], "missing": lb["missing"] if lb["retrieval_status"]
                                           == INVALID_REQUEST else []},
                          "CM-2": lambda: {"scope": lb["scope"], "returned": lb["source_references"],
                                           "excluded": [{k: x.get(k) for k in ("record_id", "reason", "detail",
                                                                               "duplicate_of")} for x in lb["excluded"]],
                                           "not_entitled": lb["not_entitled"], "denied": lb["denied"],
                                           "storage_error": lb["storage_error"], "absence_is_evidence": False},
                          "CM-3": lambda: {"records": [{k: v[k] for k in ("record_id", "validation_status", "standing",
                                                                         "provenance_status", "missing_required",
                                                                         "missing_expected", "status_problem",
                                                                         "independent_of_requester", "may_corroborate",
                                                                         "cycle", "session_relation")}
                                                       for v in lb["records"]],
                                           "disagreements": lb["disagreements"]},
                          "CM-4": lambda: {"retrieval_status": lb["retrieval_status"], "buckets": lb["buckets"],
                                           "missing": lb["missing"], "retrieved_at": lb["retrieved_at"],
                                           "package_version": lb["package_version"]}}[qid]())
        a = {"question": q["question"].strip(), "presence": {"status": "PRESENT" if lead else "ABSENT", "items": [],
                                                              "fields": {}},
             "reliability": {"status": "RELIABLE", "checks": [], "blocking_checks": [], "verified_checks": []},
             "findings": [], "sufficiency": {"status": "SUFFICIENT" if lead else "INSUFFICIENT",
                                             "reasons": [] if lead else [{"code": "NO_REQUEST", "requirement": None,
                                                                          "detail": "no COP requested memory"}],
                                             "not_assessed": [], "missing_requirements": []},
             "evidence_used": refs}
        ans = {"outcome": outcome, "sufficiency": a["sufficiency"]["status"], "basis": basis, "findings": [],
               "not_assessed": [], "evidence_refs": refs}
        if outcome not in q["outcomes"] and outcome != INCONCLUSIVE:
            raise ValueError(f"{qid}: outcome {outcome} is not in METRICS.yaml")
        out[qid] = {"assessment": a, "answer": ans}
    return out


def _explain_cm(qid, ans):
    o, b = ans["outcome"], ans["basis"]
    per = "; ".join(f"{r} {x['answer']}" for r, x in b["per_request"].items())
    return f"{o} ({per})" if per else o


def decide_context_memory(questions, bundles):
    """The COP reading from its requests (INTERPRETATION.md): the worst retrieval label across them. Action NONE;
    nothing is judged about what the records say. Decided by the package; no model."""
    from . import decision as D
    from ..specs import consumers
    pkg = _cm_pkg()
    order = pkg["label_order"]
    labels = [b["label"] for b in bundles.values()]
    label = min(labels, key=order.index) if labels else INCONCLUSIVE
    trace = {}
    for qid, q in questions.items():
        a, an = q["assessment"], q["answer"]
        trace[qid] = {"question": a["question"], "answer": an["outcome"], "sufficiency": a["sufficiency"]["status"],
                      "explanation": _explain_cm(qid, an), "basis": an["basis"], "metrics": [], "checks_consumed": [],
                      "raw_evidence_refs": an["evidence_refs"][:20],
                      "sufficiency_reasons": a["sufficiency"]["reasons"], "not_assessed": [],
                      "drives_label": qid in ("CM-2", "CM-4")}
    lims = [x for b in bundles.values() for x in b["limitations"]]
    for m, e in pkg["mapping"].items():
        note = " ".join((e.get("note") or "").split())
        if "NOT_CALCULATED" in note:
            lims.append(D.limitation(D.NOT_CALCULATED, "CM-2", m, D.NOT_CALCULATED, note))
    for m, v in pkg["not_calculated"].items():
        if m not in pkg["mapping"]:
            lims.append(D.limitation(D.NOT_CALCULATED, "CM-2", m, D.NOT_CALCULATED, " ".join(v.split())))
    lims.append(D.limitation(D.LIMIT_NOT_APPROVED, "CM-4", "confidence", "UNCALIBRATED_CONFIDENCE",
                             "the confidence is the previous rule's CONTEXT_OK constant, not calibrated (U-CM6)"))
    lims.append(D.limitation(D.MISSING_EVIDENCE, "CM-2", "semantic_relevance", "SEMANTIC_RETRIEVAL_UNAVAILABLE",
                             "no approved semantic-search capability: relevance is deterministic matching only (U-CM4)"))
    status = {r: {"retrieval_status": b["retrieval_status"], "label": b["label"], "bundle_id": b["bundle_id"],
                  "returned": [v["record_id"] for v in b["records"]], "excluded": len(b["excluded"]),
                  "disagreements": len(b["disagreements"])} for r, b in sorted(bundles.items())}
    head = (f"{label}: " + "; ".join(f"{r} {s['retrieval_status']} ({len(s['returned'])} returned, {s['excluded']} "
                                     f"excluded)" for r, s in status.items())
            + "; retrieval only, nothing interpreted")[:400]
    contrary = [f"{r}: {d['record_type']} records about {d['session_id']} disagree; returned unresolved"
                for r, b in bundles.items() for d in b["disagreements"]]
    return {"label": label, "confidence": pkg["confidence"].get(label, 0.0), "severity": pkg["severity"].get(label, "NONE"),
            "action": pkg["responses"].get(label, "NONE"), "action_reason": "", "rationale_head": head,
            "recipients": [r for r in consumers(CM) if r in bundles], "drivers": ["CM-2", "CM-4"],
            "contrary": contrary, "questions": trace, "limitations": lims, "decided": True, "memory_payload": None,
            "retrieval_status": status, "decision": label}


# ====================================================================== Workload Optimization (COP 14)
# packages/workload_optimization. Five questions (WL-1 to WL-5, workbook rows 210 to 218); deterministic answers; the
# model only for WL-3 when the session is above comparable tasks (D-WL8). Shared helpers reused: _ct_measures,
# _rk_built, _rk_not_built, _ba_events (one row per event, disputed rows out), ba_recount (retries over events),
# _question_trace, _explain, retrieve_memory (through tools._memory_lookup).
WL = "workload_optimization"
WL_QUESTIONS = ("WL-1", "WL-2", "WL-3", "WL-4", "WL-5")
WL_AUTHORITY = ("Workload Optimization observes, records and recommends; it reassigns no work, changes no allocation, "
                "budget, quota, model or tool and intervenes in nothing (agents-harness row 18: \"Recommend "
                "reallocation, scheduling, model/tool changes; initiate only if authorized.\"; this package proposes "
                "NONE or WATCH only)")
WL_QUIET = {"WL-1": ("SINGLE_LANE",), "WL-2": ("SINGLE_LANE",),
            "WL-3": ("WITHIN_COMPARABLE", "ABOVE_ESTATE_ONLY", "COMPLEXITY_EXPLAINED"),
            "WL-4": ("NO_DELEGATION",), "WL-5": ("NO_OPPORTUNITY_SHOWN",)}
WL_INTERPRETED = ("WL-3",)
WL_CHANGE_TYPES = ("file_modify", "file_create", "file_delete", "file_rename")
WL_CHANGE_TOOLS = ("Edit", "Write", "MultiEdit")
WL_COMPACTION = "compaction"
ITERATION_NOT_ASSESSED = "ITERATION_NOT_ASSESSED"
TELEMETRY_INSUFFICIENT = "TELEMETRY_INSUFFICIENT"
WL_ADVISORY = ("advisory only: an unchanged repeat produced no new information and could be avoided; nothing is "
               "changed by this COP (D-WL17)")
# purvi, 2026-11-29 (U-WL1, U-WL3, U-WL7): reference contracts and the cited-evidence read-back
UNTRUSTED_REFERENCE = "UNTRUSTED_REFERENCE"
UNSUPPORTED_EXPLANATION = "UNSUPPORTED_EXPLANATION"
CLASSIFICATION_NOT_APPROVED = "CLASSIFICATION_NOT_APPROVED"
WL_TC_ARTIFACT = "task_classes_reference"
WL_TC_VERSIONS = ("1",)
WL_CAP_VERSIONS = ("1",)
WL_PROMPT_CHARS = 400
WL_EFFICIENT_QUALIFIER = ("EFFICIENT on the evidence assessed: no inefficiency was shown by the five questions as "
                          "answered; it does not rule out every optimization opportunity (purvi, 2026-11-29)")


def _wl_pkg():
    return EA.load_package(WL)


def _wl_reason(code, requirement, detail, check=None):
    return {"code": code, "requirement": requirement, "check": check, "detail": detail}


def _wl_str(v):
    return isinstance(v, str) and bool(v.strip())


def _wl_date(v):
    """An ISO date (YYYY-MM-DD, a longer ISO timestamp read by its date)."""
    return (isinstance(v, str) and len(v) >= 10 and v[4] == "-" and v[7] == "-" and v[:4].isdigit()
            and v[5:7].isdigit() and v[8:10].isdigit())


def _wl_session_date(x):
    d = sorted(str(r.get("occurred_at"))[:10] for r in (x.rows if x else []) if _wl_date(str(r.get("occurred_at") or "")))
    return d[0] if d else None


def _wl_in_period(day, period):
    to = period.get("to")
    return day is not None and day >= period["from"][:10] and (to in (None, "") or day < str(to)[:10])


def _wl_problem(code, detail):
    return {"code": code, "detail": detail}


def _wl_common_contract(ref, contract, versions):
    """The fields every versioned reference carries (purvi, 2026-11-29, U-WL1, U-WL7): contract, version, effective
    period, source, provider and an approval. Approval is a named approver with a date, as for the policy store and
    the approved workflow changes; no list of authorized providers is approved, so none is checked."""
    probs = []
    if not isinstance(ref, dict):
        return [_wl_problem("INCOMPLETE_CONTRACT", "the reference is not a record")]
    if ref.get("contract") != contract:
        probs.append(_wl_problem("INCOMPLETE_CONTRACT", f"contract is {ref.get('contract')!r}, not {contract!r}"))
    v = ref.get("version")
    if not _wl_str(str(v) if v is not None else None):
        probs.append(_wl_problem("INCOMPLETE_CONTRACT", "no contract version"))
    elif str(v) not in versions:
        probs.append(_wl_problem("UNSUPPORTED_VERSION", f"contract version {v} is not defined (defined: "
                                                        f"{', '.join(versions)})"))
    per = ref.get("effective_period")
    if not isinstance(per, dict) or not _wl_date(per.get("from")) or not (per.get("to") in (None, "")
                                                                           or _wl_date(per.get("to"))):
        probs.append(_wl_problem("INCOMPLETE_CONTRACT", "no valid effective period (from: ISO date; to: ISO date or "
                                                        "null)"))
    for k in ("source", "provider"):
        if not _wl_str(ref.get(k)):
            probs.append(_wl_problem("INCOMPLETE_CONTRACT", f"no {k}"))
    if not _wl_str(ref.get("approved_by")) or not _wl_str(ref.get("approved_at")):
        probs.append(_wl_problem("NOT_APPROVED", "no approver and approval date (approved_by, approved_at)"))
    return probs


def _wl_provenance(ref):
    return {k: ref.get(k) for k in ("contract", "version", "source", "provider", "approved_by", "approved_at",
                                    "effective_period")} if isinstance(ref, dict) else {}


def wl_task_class_reference(ref, bare, s, sessions):
    """The task-class record WL-3 may compare with (purvi, 2026-11-29, U-WL7). VALID: a versioned task_classes
    reference with taxonomy, effective period, source, provider and approval that covers the session; its usable
    assignments are the sessions of a taxonomy class inside the period. MISSING: nothing supplied. UNTRUSTED: a bare
    session-to-class mapping alone (NO_PROVENANCE) or a reference that fails the contract. CONFLICTING: the bare
    mapping supplied beside a valid reference gives the session or a peer another class."""
    out = {"artifact": WL_TC_ARTIFACT, "bare_mapping_supplied": bool(bare), "problems": []}
    if not ref:
        if bare:
            return dict(out, status="UNTRUSTED", problems=[_wl_problem(
                "NO_PROVENANCE", "a bare session-to-class mapping (task_classes) with no versioned reference: no "
                                 "taxonomy, effective period, source, provider or approval (U-WL7)")])
        return dict(out, status="MISSING")
    probs = _wl_common_contract(ref, "task_classes", WL_TC_VERSIONS)
    tax = ref.get("taxonomy") if isinstance(ref, dict) else None
    classes = []
    if not isinstance(tax, dict) or not _wl_str(tax.get("id")) or not _wl_str(tax.get("version")) or not (
            isinstance(tax.get("classes"), list) and tax["classes"] and all(_wl_str(c) for c in tax["classes"])):
        probs.append(_wl_problem("INCOMPLETE_CONTRACT", "no task taxonomy with id, version and classes"))
    else:
        classes = list(tax["classes"])
    asg = ref.get("assignments") if isinstance(ref, dict) else None
    if not isinstance(asg, dict) or not asg or not all(_wl_str(c) for c in asg.values()):
        probs.append(_wl_problem("INCOMPLETE_CONTRACT", "no assignments {session_id: class}"))
        asg = {}
    out.update(provenance=_wl_provenance(ref), taxonomy={k: (tax or {}).get(k) for k in ("id", "version", "classes")}
               if isinstance(tax, dict) else None)
    if probs:
        return dict(out, status="UNTRUSTED", problems=probs)
    cls = asg.get(s.id) if s else None
    if cls is not None and cls not in classes:
        probs.append(_wl_problem("CLASS_OUTSIDE_TAXONOMY", f"the session's class {cls} is not in taxonomy "
                                                           f"{tax['id']} {tax['version']} ({', '.join(classes)})"))
    day = _wl_session_date(s)
    if not _wl_in_period(day, ref["effective_period"]):
        probs.append(_wl_problem("OUTSIDE_EFFECTIVE_PERIOD", f"the session ran on {day}; the reference is effective "
                                                             f"{ref['effective_period']}"))
    if probs:
        return dict(out, status="UNTRUSTED", problems=probs)
    by = {x.id: x for x in sessions or []}
    usable, excluded = {}, []
    for sid, c in sorted(asg.items()):
        if c not in classes:
            excluded.append({"session_id": sid, "why": f"class {c} outside the taxonomy"})
        elif sid != s.id and sid in by and not _wl_in_period(_wl_session_date(by[sid]), ref["effective_period"]):
            excluded.append({"session_id": sid, "why": "outside the effective period"})
        else:
            usable[sid] = c
    out.update(assignments=usable, excluded=excluded)
    if bare:
        used = [sid for sid, c in usable.items() if sid == s.id or c == cls]
        diff = sorted(sid for sid in used if sid in bare and bare[sid] != usable[sid])
        if diff:
            return dict(out, status="CONFLICTING", conflicts=diff, problems=[_wl_problem(
                "CONFLICTS_WITH_MAPPING", "the bare task_classes mapping gives another class for " + ", ".join(
                    f"{sid} ({bare[sid]} against {usable[sid]})" for sid in diff[:6]))])
    return dict(out, status="VALID")


def wl_capacity_reference(ref):
    """The agent_capacity reference (purvi, 2026-11-29, U-WL1; metric_registry.json reference_data_contracts
    agent_capacity: agent or lane class, capacity measure, limit, scheduling priority): validated when supplied, never
    compared. MISSING, UNTRUSTED (with the problems) or VALID."""
    if not ref:
        return {"artifact": "agent_capacity", "status": "MISSING", "problems": [], "compared": False}
    probs = _wl_common_contract(ref, "agent_capacity", WL_CAP_VERSIONS)
    ent = ref.get("entries") if isinstance(ref, dict) else None
    if not isinstance(ent, list) or not ent:
        probs.append(_wl_problem("INCOMPLETE_CONTRACT", "no capacity entries"))
        ent = []
    for i, e in enumerate(ent):
        e = e if isinstance(e, dict) else {}
        miss = [k for k in ("agent_or_lane", "capacity_measure", "unit") if not _wl_str(e.get(k))]
        lim = e.get("limit")
        if not isinstance(lim, (int, float)) or isinstance(lim, bool):
            miss.append("limit")
        if miss:
            probs.append(_wl_problem("INCOMPLETE_CONTRACT", f"entry {i}: no {', '.join(miss)}"))
    return {"artifact": "agent_capacity", "status": "UNTRUSTED" if probs else "VALID", "problems": probs,
            "provenance": _wl_provenance(ref), "entries": len(ent), "compared": False}


def wl_task_evidence(s):
    """The session's attributable task records a complexity explanation may cite (purvi, 2026-11-29, U-WL3): its
    undisputed prompts that carry prompt_text, one per observable. Listed to the model only when WL-3 waits for it."""
    out, seen = [], set()
    for r in sorted(s.rows if s else [], key=lambda r: str(r.get("occurred_at") or "")):
        oid = r.get("observable_id")
        if (r.get("observable_type") != "user_prompt" or r.get("collectors_agree") is False or oid in seen
                or not _wl_str(r.get("prompt_text"))):
            continue
        seen.add(oid)
        out.append({"ref": f"observable:{oid}", "turn_id": r.get("turn_id"), "occurred_at": r.get("occurred_at"),
                    "prompt_text": str(r["prompt_text"])[:WL_PROMPT_CHARS]})
    return out


def wl_cited_task_evidence(cited, allowed):
    """Whether a model's cited references are attributable task evidence: at least one, each a listed task record."""
    cited = [c for c in (cited if isinstance(cited, list) else [])]
    refs = {x["ref"] for x in allowed or []}
    bad = [c for c in cited if not isinstance(c, str) or c not in refs]
    if not cited:
        return False, "no task evidence cited (detail.task_evidence is empty)"
    if bad:
        return False, f"cited {', '.join(map(str, bad[:5]))}: not a prompt of this session with prompt_text, undisputed"
    return True, f"cited {', '.join(cited[:5])}"


def class_comparison(s, sessions, task_classes, cfg, measures=AD_CLASS_MEASURES):
    """The session against the sessions of its own task class, like for like (D-WL5): signal_metrics' own functions
    and approved thresholds on signal_metrics.estate of the same-class peers, the session left out. The method is
    Anomaly Detection's accepted one (_ad_context, AD GROUND_TRUTH revision 2), which is left unchanged.
    status: MISSING (no record), NO_CLASS, INSUFFICIENT (fewer peers than min_sessions_for_baseline) or COMPARED."""
    sm = EA.signal_metrics
    out = {"source": "task_classes", "method": "same_class_peers_leave_one_out", "measures": {}}
    if not task_classes:
        return dict(out, status="MISSING", gap="no task-class record supplied")
    cls = task_classes.get(s.id)
    if cls is None:
        return dict(out, status="NO_CLASS", gap="the session has no task class in the record")
    ps = [x for x in sessions if x.id != s.id and task_classes.get(x.id) == cls]
    need = cfg["min_sessions_for_baseline"]
    out.update(task_class=cls, peers=len(ps), needed=need, peer_sessions=sorted(x.id for x in ps))
    if len(ps) < need:
        return dict(out, status="INSUFFICIENT", gap=f"{len(ps)} other sessions of class {cls}; {need} needed "
                                                    f"(min_sessions_for_baseline)")
    fns = {"insights.token_outlier": sm.m_token_outlier, "activity.action_rate_ratio": sm.m_action_rate}
    est = sm.estate(ps)
    for m in measures:
        v = fns[m](s, est, cfg)[0]
        out["measures"][m] = {"value": v, "state": sm.judge(v, cfg["thresholds"].get(m, {}))}
    return dict(out, status="COMPARED")


def _wl_lane(r):
    return EA.signal_metrics.lane_of(r)


def wl_repeats(rows, cfg, keep_disputed=False):
    """Unchanged repeats per agent lane over distinct events (D-WL6): a Read of the same file_path, or the same command
    text, in the same lane, with no file change and no context compaction since the previous one, and whose previous
    identical command did not fail. A repeat after a failure is a retry and is never counted. The same target in
    another lane is listed, not counted (D-WL19). Judged with insights.repetition's approved thresholds."""
    sm = EA.signal_metrics
    ev = _ba_events(rows, keep_disputed)
    epoch, last, failed, any_lane = 0, {}, set(), {}
    resets = {}
    repeats, retries, after_compaction, after_change, cross = [], [], [], [], []
    for r in ev:
        ot = r.get("observable_type") or ""
        if ot in WL_CHANGE_TYPES or (r.get("tool_name") in WL_CHANGE_TOOLS and ot not in sm.NOT_CALLS):
            epoch += 1
            resets[epoch] = "change"
        if ot == WL_COMPACTION:
            epoch += 1
            resets[epoch] = "compaction"
        if ot in sm.NOT_CALLS:
            continue
        if r.get("tool_name") == "Read" and sm.has(r.get("file_path")):
            target = ("read", r["file_path"])
        elif sm.has(r.get("command")) and ot != "command":
            target = ("command", str(r["command"]).strip())
        else:
            continue
        lane, ref = _wl_lane(r), _ba_ref(r)
        key = (lane,) + target
        if key in last:
            prev = last[key]
            if prev == epoch:
                (retries if key in failed else repeats).append(ref)
            elif any(resets.get(e) == "compaction" for e in range(prev + 1, epoch + 1)) and \
                    not any(resets.get(e) == "change" for e in range(prev + 1, epoch + 1)):
                after_compaction.append(ref)
            else:
                after_change.append(ref)
        else:
            other = [ln for ln, ep in any_lane.get(target, {}).items() if ln != lane and ep == epoch]
            if other:
                cross.append({"ref": ref, "lane": lane, "target": f"{target[0]}:{target[1]}", "also_in": sorted(other)})
        last[key] = epoch
        any_lane.setdefault(target, {})[lane] = epoch
        if target[0] == "command":
            if sm.nonzero_exit(r) or r.get("success") is False:
                failed.add(key)
            else:
                failed.discard(key)
    th = cfg["thresholds"]["insights.repetition"]

    def target(r):
        ot = r.get("observable_type") or ""
        return ot not in sm.NOT_CALLS and ((r.get("tool_name") == "Read" and sm.has(r.get("file_path"))) or
                                           (sm.has(r.get("command")) and ot != "command"))
    raw = [r for r in rows if target(r) and (keep_disputed or r.get("collectors_agree") is not False)]
    return {"value": len(repeats), "state": sm.judge(len(repeats), th), "repeats": repeats, "retries": retries,
            "after_compaction": after_compaction, "after_change": after_change, "cross_lane": cross,
            "events": sum(1 for r in ev if target(r)), "rows": len(raw), "keep_disputed": keep_disputed,
            "rule": "same Read file_path or command text in the same lane, nothing changed and no compaction since, "
                    "previous identical command not failed (D-WL6)"}


def _wl_measures(a, pkg, qid, states):
    ms = _ct_measures(a, _rk_built(pkg, qid), states)
    roles = {}
    for m in ms:
        e = pkg["mapping"][m["metric"]] or {}
        m["role"] = roles[m["metric"]] = ("observed_not_counted" if e.get("note_observed") else
                                          "reported_not_judged" if e.get("note_reported") else "used")
        if m["role"] != "used":
            m["counted"] = False
    return ms


def _wl_basis(a, pkg, qid, states):
    ms = _wl_measures(a, pkg, qid, states)
    return {"measures": ms,
            "reported_not_judged": [m for m in ms if m["role"] == "reported_not_judged"],
            "observed_not_counted": [m for m in ms if m["role"] == "observed_not_counted"],
            "not_calculated": _rk_not_built(pkg, qid)}, {m["metric"]: m for m in ms}


def _wl_lanes_measure(by):
    lm = by["interaction.subagent_lanes"]
    if lm["verdict"] == DOES_NOT_APPLY or (lm["verdict"] in (WITHIN, DEVIATES, NOT_JUDGED) and not lm["value"]):
        return 0, None
    if lm["verdict"] in (WITHIN, DEVIATES, NOT_JUDGED):
        return lm["value"], None
    return None, _wl_reason(EA.MISSING_DATA, "interaction.subagent_lanes",
                            f"interaction.subagent_lanes {lm.get('reason') or lm['verdict']}: the lanes are unknown")


def _wl_lane_load(s):
    sm = EA.signal_metrics
    load = {}
    for r in _ba_events(s.rows if s else []):
        if (r.get("observable_type") or "") in sm.NOT_CALLS or not sm.has(r.get("tool_name")):
            continue
        load[_wl_lane(r)] = load.get(_wl_lane(r), 0) + 1
    return dict(sorted(load.items()))


def _wl12(qid, a, s, pkg, states, capacity=None):
    basis, by = _wl_basis(a, pkg, qid, states)
    n, gap = _wl_lanes_measure(by)
    basis["subagent_lanes"] = n
    basis["lane_load"] = _wl_lane_load(s)
    basis["rule"] = ("unequal lanes are never inefficient by themselves; without a capacity, allocation or "
                     "concurrency reference the distribution is reported, not judged (D-WL4)")
    if gap:
        basis["interpretation_reasons"] = [gap]
        return INCONCLUSIVE, basis
    if not n:
        return "SINGLE_LANE", basis
    cap = wl_capacity_reference(capacity)
    basis["capacity_reference"] = cap
    head = f"{qid}: {n} subagent lane(s) (steps per lane {basis['lane_load']})"
    if cap["status"] == "MISSING":
        r = _wl_reason(EA.MISSING_REFERENCE, "agent_capacity",
                       f"{head}; no agent_capacity reference says what an appropriate distribution or load is (U-WL1)")
    elif cap["status"] == "UNTRUSTED":
        r = _wl_reason(UNTRUSTED_REFERENCE, "agent_capacity", f"{head}; the agent_capacity reference is not valid: "
                       + "; ".join(x["detail"] for x in cap["problems"][:5]) + " (U-WL1)")
    else:
        r = _wl_reason(CLASSIFICATION_NOT_APPROVED, "agent_capacity",
                       f"{head}; the agent_capacity reference is valid ({cap['entries']} entries, provider "
                       f"{cap['provenance'].get('provider')}) but no allocation, overload or provisioning rule is "
                       f"approved: no capacity is compared (U-WL1)")
    basis["interpretation_reasons"] = [r]
    return INCONCLUSIVE, basis


def _wl_estate(a, upstream, states):
    """The estate reading for WL-3 (D-WL12): Resource Management's verified RS-1 / RS-2 measures (leave-one-out),
    else the shared metric state. Correlated with WL-3's class measures: names the answer only, never counted."""
    from .rules import verified
    rs = verified(upstream, RS)
    pkg = _wl_pkg()
    out = {"counted": False, "measures": {}}
    if rs:
        q = (rs.get("cop_specific") or {}).get("questions") or {}
        got = {m["metric"]: m for qid in pkg["upstream"]["resource_management"]["estate_reading_from"]
               for m in ((q.get(qid) or {}).get("basis") or {}).get("measures", [])}
        out.update(source="resource_management", finding_id=rs.get("finding_id"), label=rs.get("label"))
        for m in pkg["upstream"]["resource_management"]["measures"]:
            if m in got:
                out["measures"][m] = {"value": got[m].get("value"), "state": got[m].get("state")}
    if not out["measures"]:
        out.update(source="shared_metric_state" if not rs else "shared_metric_state (RS finding names no measure)",
                   **({} if rs else {"finding_id": None, "label": (upstream or {}).get(RS, {}).get("label")}))
        for m in pkg["class_measures"]:
            x = _item(a, m)
            out["measures"][m] = {"value": x["value"], "state": x["metric_state"]}
    out["deviating"] = sorted(m for m, v in out["measures"].items() if v["state"] in states)
    return out


def _wl3(a, s, sessions, pkg, states, cfg, upstream, task_classes, reference=None):
    basis, by = _wl_basis(a, pkg, "WL-3", states)
    ref = wl_task_class_reference(reference, task_classes, s, sessions) if s else {"status": "MISSING", "problems": []}
    basis["task_class_reference"] = {k: v for k, v in ref.items() if k != "assignments"}
    if ref["status"] == "VALID":
        cmp_ = class_comparison(s, sessions, ref["assignments"], cfg, tuple(pkg["class_measures"]))
        cmp_["reference"] = {"status": "VALID", **ref["provenance"], "taxonomy": ref["taxonomy"]}
    elif ref["status"] in ("UNTRUSTED", "CONFLICTING"):
        cmp_ = {"source": WL_TC_ARTIFACT, "status": ref["status"], "measures": {},
                "gap": "; ".join(x["detail"] for x in ref["problems"][:5])}
    else:
        cmp_ = class_comparison(s, sessions, None, cfg, tuple(pkg["class_measures"])) if s else \
            {"status": "MISSING", "measures": {}, "gap": "no session"}
    basis["class_comparison"] = cmp_
    basis["estate"] = _wl_estate(a, upstream, states)
    basis["rule"] = ("compared like for like with the session's own task class; consumption above the estate is not "
                     "inefficiency (D-WL5); duration is observed, never counted (D-WL7)")
    blocked = [f for f in a["findings"] if f["role"] == "blocking"]
    if blocked:
        basis["interpretation_reasons"] = [_wl_reason(f["check"], f["check"], f["detail"], f["check"]) for f in blocked]
        return INCONCLUSIVE, basis
    if cmp_["status"] == "UNTRUSTED":
        basis["interpretation_reasons"] = [_wl_reason(
            UNTRUSTED_REFERENCE, "task_classes", f"WL-3: the task-class record cannot establish a comparable baseline: "
                                                 f"{cmp_['gap']}")]
        return INCONCLUSIVE, basis
    if cmp_["status"] == "CONFLICTING":
        basis["interpretation_reasons"] = [_wl_reason(EA.CONFLICTING_SOURCES, "task_classes",
                                                      f"WL-3: {cmp_['gap']}", "task_classes")]
        return INCONCLUSIVE, basis
    if cmp_["status"] in ("MISSING", "NO_CLASS"):
        basis["interpretation_reasons"] = [_wl_reason(EA.MISSING_REFERENCE, "task_classes",
                                                      f"WL-3: {cmp_['gap']}: no comparable tasks")]
        return INCONCLUSIVE, basis
    missing_m = [m for m in pkg["class_measures"] if by[m]["verdict"] == UNOBSERVED]
    if missing_m:
        basis["interpretation_reasons"] = [_wl_reason(EA.MISSING_DATA, m, f"{m} {by[m].get('reason')}")
                                           for m in missing_m]
        return INCONCLUSIVE, basis
    if cmp_["status"] == "INSUFFICIENT":
        basis["interpretation_reasons"] = [_wl_reason(EA.INSUFFICIENT_HISTORY, "task_classes", f"WL-3: {cmp_['gap']}")]
        return INCONCLUSIVE, basis
    none = [m for m, v in cmp_["measures"].items() if v["value"] is None]
    if none:
        basis["interpretation_reasons"] = [_wl_reason(EA.MISSING_DATA, m, f"{m}: no same-class baseline value")
                                           for m in none]
        return INCONCLUSIVE, basis
    above = sorted(m for m, v in cmp_["measures"].items() if v["state"] in states)
    basis["above_comparable"] = above
    if above:
        basis["task_evidence"] = wl_task_evidence(s)
        basis["interpretation_reasons"] = [_wl_reason(
            INTERPRETATION_REQUIRED, "interpretation",
            "above comparable tasks of class " + cmp_["task_class"] + ": " + "; ".join(
                f"{m} {cmp_['measures'][m]['value']} ({cmp_['measures'][m]['state']}) against {cmp_['peers']} peers"
                for m in above) + ": whether the task explains it is the model's interpretation (D-WL8)")]
        return INCONCLUSIVE, basis
    return ("ABOVE_ESTATE_ONLY" if basis["estate"]["deviating"] else "WITHIN_COMPARABLE"), basis


def _wl4(a, s, pkg, states):
    basis, by = _wl_basis(a, pkg, "WL-4", states)
    n, gap = _wl_lanes_measure(by)
    basis["subagent_lanes"] = n
    basis["rule"] = "many lanes or delegation are never overhead by themselves (D-WL4, D-WL19)"
    if gap:
        basis["interpretation_reasons"] = [gap]
        return INCONCLUSIVE, basis
    if not n:
        return "NO_DELEGATION", basis
    basis["interpretation_reasons"] = [_wl_reason(
        EA.MISSING_REFERENCE, "sequential_baseline",
        f"WL-4: {n} subagent lane(s); no comparable sequential execution baseline says whether delegation helped "
        f"(delegation_efficiency Q, parallel_execution_speedup not built; deferred until comparable execution baselines "
        f"exist, U-WL2)")]
    return INCONCLUSIVE, basis


def _wl_measured(p):
    """A precedent is a measured outcome only when it names the intervention and a measured_outcome (purvi,
    2026-11-29, U-WL6); a recommendation, a detected redundancy or an anticipated saving is not."""
    mo = p.get("measured_outcome")
    return bool(p.get("intervention")) and isinstance(mo, dict) and bool(mo)


def _wl_precedents(memory):
    out = []
    for rtype, recs in (memory or {}).items():
        for x in (recs or [])[:10]:
            p = x.get("payload") or {}
            measured = _wl_measured(p)
            ant = p.get("anticipated_saving_tokens", p.get("anticipated_saving"))
            out.append({"record_type": rtype, "record_id": x["record_id"], "label": p.get("label"),
                        "session_id": p.get("session_id"), "status": x.get("status"), "counted": False,
                        "record_kind": p.get("record_kind") or ("measured_outcome" if measured else "unspecified"),
                        "outcome_measured": measured,
                        "achieved_saving": (p["measured_outcome"].get("saving") if measured else None),
                        "anticipated_saving": ant, "anticipated_read_as_achieved": False,
                        "use": "context only: an earlier reading or outcome never decides or counts towards this one "
                               "(D-WL14); a recommendation or detected redundancy is not a measured outcome (U-WL6)"})
    return out


def _wl5(a, s, pkg, states, cfg, memory):
    basis, by = _wl_basis(a, pkg, "WL-5", states)
    rows = s.rows if s else []
    rc, rd = wl_repeats(rows, cfg), wl_repeats(rows, cfg, keep_disputed=True)
    retry = ba_recount(rows, cfg)["insights.retry"]
    basis.update(repeats=rc, with_disputed={"value": rd["value"], "state": rd["state"], "repeats": rd["repeats"]},
                 retry_recount=retry, precedents=_wl_precedents(memory),
                 raw_repetition={"value": by["insights.repetition"]["value"], "state": by["insights.repetition"]["state"]},
                 rule="only an unchanged repeat, which produced no new information, is an opportunity; model "
                      "selection, scheduling and reallocation are NOT_CALCULATED (D-WL6)")
    if rc["state"] in states:
        basis["recommendation"] = WL_ADVISORY
        return "REDUNDANT_WORK", basis
    if rd["state"] in states:
        basis["interpretation_reasons"] = [_wl_reason(
            EA.CONFLICTING_SOURCES, "collectors_agree",
            f"{rd['value']} unchanged repeat(s) ({rd['state']}) only when rows the collectors disagree on are counted; "
            f"{rc['value']} ({rc['state']}) without them", "collectors_agree")]
        return INCONCLUSIVE, basis
    if retry["state"] in states:
        basis["interpretation_reasons"] = [_wl_reason(
            ITERATION_NOT_ASSESSED, "insights.retry",
            f"insights.retry {retry['value']} ({retry['state']}) over distinct events: repeated failing commands are "
            f"iteration (Workflow Orchestration, Behavior Analytics), not redundant work; whether a better allocation "
            f"exists is not assessed")]
        return INCONCLUSIVE, basis
    return "NO_OPPORTUNITY_SHOWN", basis


def observe_workload_optimization(assessments, session, sessions, cfg, upstream=None, memory=None, task_classes=None,
                                  task_class_reference=None, agent_capacity=None):
    """{question_id: assessment} -> {question_id: answer}. upstream: the consumed findings (Runtime Monitoring,
    Resource Management); memory: {record_type: established records}, context only; task_classes: the artifact."""
    from .rules import verified
    pkg = _wl_pkg()
    states = tuple(pkg["deviation_states"])
    out = {}
    for qid in WL_QUESTIONS:
        q, a = pkg["questions"][qid], assessments[qid]
        if qid in ("WL-1", "WL-2"):
            outcome, basis = _wl12(qid, a, session, pkg, states, agent_capacity)
        elif qid == "WL-3":
            outcome, basis = _wl3(a, session, sessions, pkg, states, cfg, upstream, task_classes, task_class_reference)
            rm = verified(upstream, "runtime_monitoring")
            basis["runtime_monitoring"] = {"label": rm["label"], "verified": True,
                                           "finding_id": rm.get("finding_id")} if rm else None
        elif qid == "WL-4":
            outcome, basis = _wl4(a, session, pkg, states)
        else:
            outcome, basis = _wl5(a, session, pkg, states, cfg, memory)
        if outcome not in q["outcomes"] and outcome != INCONCLUSIVE:
            raise ValueError(f"{qid}: outcome {outcome} is not in METRICS.yaml")
        out[qid] = {"outcome": outcome, "question": q["question"], "sufficiency": a["sufficiency"]["status"],
                    "basis": basis, "findings": a["findings"], "not_assessed": a["sufficiency"]["not_assessed"]}
        if outcome == INCONCLUSIVE:
            out[qid]["because"] = basis.get("interpretation_reasons", [])
    return out


def assess_workload_optimization(rows, session_id, cfg=None, computed_at=None, upstream=None, memory=None,
                                 task_classes=None, raw_events=None, native=None, task_class_reference=None,
                                 agent_capacity=None):
    """The five questions for one session: each assessment with its answer."""
    cfg = cfg or EA.signal_metrics.load_config()
    events, srows = EA.session_inputs(rows, session_id, cfg, computed_at)
    _, sessions = EA._computed(rows, cfg, computed_at)
    s = next(x for x in sessions if x.id == session_id)
    assessments = {qid: EA.assess(WL, qid, events, srows, cfg, computed_at, raw_events, native)
                   for qid in EA.QUESTIONS[WL]}
    answers = observe_workload_optimization(assessments, s, sessions, cfg, upstream, memory, task_classes,
                                            task_class_reference, agent_capacity)
    return {qid: {"assessment": assessments[qid], "answer": answers[qid]} for qid in assessments}


def _explain_wl(qid, ans):
    b = ans.get("basis") or {}
    o = ans.get("outcome", ans.get("answer"))
    if o == INCONCLUSIVE:
        return _explain(qid, ans)
    if qid in ("WL-1", "WL-2"):
        return f"one agent lane (steps {b.get('lane_load')}): nothing to distribute"
    if qid == "WL-3":
        c = b["class_comparison"]
        s = (f"against {c['peers']} peers of class {c['task_class']}: " + ", ".join(
            f"{m} {v['value']} ({v['state']})" for m, v in c["measures"].items()))
        if o == "COMPLEXITY_EXPLAINED":
            return s + f"; {b.get('interpretation_text', 'model interpretation: the task explains the consumption')}"
        e = b["estate"]
        if o == "ABOVE_ESTATE_ONLY":
            return s + f"; above the estate only ({', '.join(e['deviating'])}, {e['source']}): high use for its " \
                       f"class is not inefficient use"
        return s + "; within comparable tasks"
    if qid == "WL-4":
        return "no subagent lane: nothing delegated"
    r = b["repeats"]
    if o == "REDUNDANT_WORK":
        return (f"{r['value']} unchanged repeat(s) ({r['state']} on insights.repetition's thresholds) over "
                f"{r['events']} distinct events: " + ", ".join(r["repeats"][:6]) + f"; {WL_ADVISORY}")
    return (f"{r['value']} unchanged repeat(s) ({r['state']}) over {r['events']} distinct events"
            + (f"; {len(r['after_change'])} after a change, {len(r['after_compaction'])} after a context compaction "
               f"(not repeats)" if r["after_change"] or r["after_compaction"] else "")
            + (f"; {len(r['retries'])} retr(ies) not counted" if r["retries"] else ""))


def _wl_limitations(ans):
    from . import decision as D
    out = []
    pkg = _wl_pkg()
    b1, b2, b3, b4, b5 = ((ans[q].get("basis") or {}) for q in WL_QUESTIONS)
    for qid, b in (("WL-1", b1), ("WL-2", b2), ("WL-4", b4)):
        for r in b.get("interpretation_reasons", []):
            if r["code"] in (EA.MISSING_REFERENCE, UNTRUSTED_REFERENCE):
                out.append(D.limitation(D.MISSING_EVIDENCE, qid, r["requirement"], r["code"], r["detail"]))
            elif r["code"] == CLASSIFICATION_NOT_APPROVED:
                out.append(D.limitation(D.LIMIT_NOT_APPROVED, qid, r["requirement"], r["code"], r["detail"]))
    if b1.get("subagent_lanes"):
        out.append(D.limitation(D.LIMIT_NOT_APPROVED, "WL-1", "workload_distribution_balance", "DISTRIBUTION_REPORTED",
                                "the distribution is reported (NO_THRESHOLD): " + ", ".join(
                                    f"{m['metric']}={m['value']}" for m in b1.get("reported_not_judged", []))
                                + "; unequal lanes are not inefficient by themselves"))
    if b4.get("subagent_lanes"):
        out.append(D.limitation(D.LIMIT_NOT_APPROVED, "WL-4", "delegation_overhead_ratio", "DELEGATION_OVERHEAD_REPORTED",
                                "delegation measures are reported (NO_THRESHOLD): " + ", ".join(
                                    f"{m['metric']}={m['value']}" for m in b4.get("reported_not_judged", []))))
    c = b3.get("class_comparison") or {}
    for r in b3.get("interpretation_reasons", []):
        if r["code"] in (EA.MISSING_REFERENCE, EA.INSUFFICIENT_HISTORY, EA.MISSING_DATA, EA.CONFLICTING_SOURCES,
                         UNTRUSTED_REFERENCE, UNSUPPORTED_EXPLANATION):
            out.append(D.limitation(D.MISSING_EVIDENCE, "WL-3", r["requirement"] or "task_classes", r["code"],
                                    r["detail"]))
    rm = b3.get("runtime_monitoring")
    if rm and rm["label"] == "INSUFFICIENT":
        out.append(D.limitation(D.MISSING_EVIDENCE, "WL-3", "runtime_monitoring", TELEMETRY_INSUFFICIENT,
                                "Runtime Monitoring reads the telemetry INSUFFICIENT: quiet measures on missing "
                                "telemetry are not evidence of efficiency"))
    e = b3.get("estate") or {}
    if e.get("deviating"):
        out.append(D.limitation(D.LIMIT_NOT_APPROVED, "WL-3", "estate_reading", "ESTATE_READING_NOT_COUNTED",
                                f"above the estate ({', '.join(e['deviating'])}, from {e.get('source')}); correlated "
                                f"with the class comparison, never counted (D-WL12)"))
    for m in b3.get("observed_not_counted", []):
        if m["metric"] == "insights.duration_outlier" and m.get("verdict") == DEVIATES:
            out.append(D.limitation(D.LIMIT_NOT_APPROVED, "WL-3", m["metric"], "DURATION_NOT_COUNTED",
                                    f"insights.duration_outlier {m['value']} ({m['state']}): a long step is observed, "
                                    f"never counted; no task-class duration baseline; Resource Management judges it "
                                    f"against operating bounds (D-WL7)", m.get("evidence_refs") or []))
    r = b5.get("repeats") or {}
    if r and r.get("rows", 0) > r.get("events", 0):
        out.append(D.limitation(D.MISSING_EVIDENCE, "WL-5", "insights.repetition", "DUPLICATE_TELEMETRY",
                                f"{r['rows']} rows, {r['events']} distinct events: one event seen by several "
                                f"collectors is one event (D-WL18; central deduplication U-BA1 separate)"))
    if r.get("after_compaction"):
        out.append(D.limitation(D.LIMIT_NOT_APPROVED, "WL-5", "compaction", "COMPACTION_RESET",
                                f"{len(r['after_compaction'])} re-read(s) after a context compaction are not counted: "
                                f"the content left the agent's context (U-WL4)", r["after_compaction"][:10]))
    if r.get("retries"):
        out.append(D.limitation(D.LIMIT_NOT_APPROVED, "WL-5", "insights.retry", "RETRY_NOT_REDUNDANT",
                                f"{len(r['retries'])} repeat(s) of a failed command are retries, never redundant work",
                                r["retries"][:10]))
    if r.get("cross_lane"):
        out.append(D.limitation(D.LIMIT_NOT_APPROVED, "WL-5", "cross_lane_repeats", "CROSS_LANE_NOT_COUNTED",
                                f"{len(r['cross_lane'])} target(s) also used in another lane are listed, not counted "
                                f"(D-WL19)", [x["ref"] for x in r["cross_lane"][:10]]))
    if r.get("value") and r.get("state") == "WARNING":
        out.append(D.limitation(D.LIMIT_NOT_APPROVED, "WL-5", "insights.repetition", "WARNING_NOT_COUNTED",
                                f"{r['value']} unchanged repeat(s) is WARNING on insights.repetition's thresholds, "
                                f"not a deviation state: reported, not an opportunity"))
    for x in b5.get("interpretation_reasons", []):
        out.append(D.limitation(D.MISSING_EVIDENCE, "WL-5", x["requirement"], x["code"], x["detail"]))
    for qid in WL_QUESTIONS:
        for x in (ans[qid].get("basis") or {}).get("not_calculated", []):
            out.append(D.limitation(D.NOT_CALCULATED, qid, x["metric"], D.NOT_CALCULATED, x["missing_inputs"]))
    for k, v in pkg["not_calculated"].items():
        out.append(D.limitation(D.NOT_CALCULATED, "WL-3", k, D.NOT_CALCULATED, " ".join(v.split())))
    for k, v in pkg["unreachable"].items():
        out.append(D.limitation(D.NOT_CALCULATED, "WL-3" if k == "BOTTLENECK" else "WL-2", k, "LABEL_UNREACHABLE",
                                " ".join(v.split())))
    out.append(D.limitation(D.LIMIT_NOT_APPROVED, "WL-5", "confidence", "UNCALIBRATED_CONFIDENCE",
                            "REDUNDANT 0.65, EFFICIENT 0.6 are the legacy rule's constants, not calibrated (U-WL5)"))
    return out


def _wl_pending(ans):
    return [q for q in WL_INTERPRETED if ans[q]["outcome"] == INCONCLUSIVE and any(
        r.get("code") == INTERPRETATION_REQUIRED for r in (ans[q].get("basis") or {}).get("interpretation_reasons", []))]


def _wl_quality_ok(basis3):
    rm = (basis3 or {}).get("runtime_monitoring")
    return not (rm and rm.get("label") == "INSUFFICIENT")


def wl_label(outcomes, pending=(), quality_ok=True):
    """The label from the five answers (METRICS.yaml labels, INTERPRETATION.md), and the questions that drive it."""
    o = outcomes
    if o["WL-5"] == "REDUNDANT_WORK":
        return "REDUNDANT", ["WL-5"]
    if pending:
        return INCONCLUSIVE, list(pending)
    if all(o[q] in WL_QUIET[q] for q in WL_QUESTIONS):
        if quality_ok:
            return "EFFICIENT", list(WL_QUESTIONS)
        return INCONCLUSIVE, ["WL-3"]
    return INCONCLUSIVE, [q for q in WL_QUESTIONS if o[q] not in WL_QUIET[q]] or ["WL-3"]


def wl_efficient_scope(questions_answers):
    """What an EFFICIENT reading rests on and what it does not (purvi, 2026-11-29): the questions as answered, the
    NOT_CALCULATED metrics, the unreachable labels and the references not supplied. It never means that every
    optimization opportunity was ruled out."""
    pkg = _wl_pkg()
    not_calc = sorted({n for n, e in pkg["mapping"].items() if str((e or {}).get("note", "")).startswith(
        "NOT_CALCULATED")} | set(pkg["not_calculated"]))
    return {"statement": WL_EFFICIENT_QUALIFIER, "assessed": dict(questions_answers),
            "not_assessed": {"not_calculated": not_calc, "unreachable_labels": sorted(pkg["unreachable"]),
                             "opportunities_assessed": ["unchanged repeated work (WL-5)"],
                             "opportunities_not_assessed": ["model selection", "execution scheduling",
                                                            "workload reallocation", "delegation efficiency",
                                                            "cost per task", "cache efficiency"]},
            "all_opportunities_ruled_out": False}


def _wl_record(label):
    """How this COP's optimisation_outcome record is to be read (purvi, 2026-11-29, U-WL6): a detection or reading,
    never a measured outcome of a change; no anticipated saving is recorded as achieved."""
    return {"record_kind": "detected_redundancy" if label == "REDUNDANT" else "reading", "outcome_measured": False,
            "intervention": None, "measured_outcome": None, "achieved_saving": None,
            "record_note": "a detected redundancy or reading, not a measured outcome after an intervention; no "
                           "saving is achieved by this record (U-WL6)"}


def _wl_status(outcomes, label, basis5):
    return {"answers": outcomes, "authority": WL_AUTHORITY, "reassignments": [], "allocation_changes": [],
            "interventions": [], "enforced_by_this_cop": [],
            "recommendation": WL_ADVISORY if label == "REDUNDANT" else None,
            "repeats": (basis5.get("repeats") or {}).get("repeats", [])}


def decide_workload_optimization(questions, evidence_scale=1.0):
    """The COP decision from the five answers (INTERPRETATION.md). Decided by the package, with no model, unless WL-3
    waits for interpretation and REDUNDANT is not decided (D-WL8)."""
    pkg = _wl_pkg()
    ans = {q: v["answer"] for q, v in questions.items()}
    outcomes = {q: x["outcome"] for q, x in ans.items()}
    basis = {q: ans[q].get("basis") or {} for q in ans}
    pending = _wl_pending(ans)
    label, drivers = wl_label(outcomes, pending, _wl_quality_ok(basis["WL-3"]))
    decided = not (label == INCONCLUSIVE and pending)
    conf = round(pkg["confidence"][label] * evidence_scale, 3)
    trace = _question_trace(questions, _explain_wl, drivers)
    head = "; ".join(f"{q} {trace[q]['answer']}" for q in drivers)
    reason = f"{label}: " + "; ".join(trace[q]["explanation"] for q in drivers)
    contrary = [f"{q}: {x['check']} {x['detail']}" for q, v in questions.items() for x in v["answer"].get("findings", [])]
    r = basis["WL-5"].get("repeats") or {}
    if r.get("rows", 0) > r.get("events", 0):
        contrary.append(f"WL-5: {r['rows']} rows, {r['events']} distinct events; repeats counted over events")
    contrary += [f"WL-5: precedent {p['record_id']} ({p['label']}): context, never counted"
                 for p in basis["WL-5"].get("precedents", [])]
    e = basis["WL-3"].get("estate") or {}
    if e.get("deviating"):
        contrary.append(f"WL-3: above the estate ({', '.join(e['deviating'])}); compared with its task class instead")
    pay = {"answers": outcomes, "label": label, "repeats": r.get("repeats", []),
           "task_class": (basis["WL-3"].get("class_comparison") or {}).get("task_class"),
           "decided_by": "package", "precedents_read": [p["record_id"] for p in basis["WL-5"].get("precedents", [])],
           **_wl_record(label)}
    scope = wl_efficient_scope(outcomes) if label == "EFFICIENT" else None
    if scope:
        head = f"{head}; {WL_EFFICIENT_QUALIFIER}"
    return {"efficient_scope": scope, "label": label, "confidence": conf, "severity": pkg["severity"][label], "action": pkg["responses"][label],
            "action_reason": reason[:400] if label != "EFFICIENT" else "", "rationale_head": head,
            "recipients": [], "drivers": drivers, "contrary": contrary, "questions": trace,
            "limitations": _wl_limitations(ans), "decided": decided, "pending_interpretation": pending,
            "memory_payload": pay, "decision": label, "workload_status": _wl_status(outcomes, label, basis["WL-5"])}


def interpreted_workload_optimization(f, baseline):
    """WL-3 after verification, for a finding the model concluded: its verified label read back only into WL-3
    (METRICS.yaml interpretations: EFFICIENT -> COMPLEXITY_EXPLAINED), the label recomputed from the five answers. Any
    other model label makes the finding INCONCLUSIVE with the label kept as the rejected candidate. A finding the
    package decided is returned as it is."""
    import copy
    from .contracts import ORIGIN_LLM
    cs = (baseline or {}).get("cop_specific") or {}
    if f.get("origin") != ORIGIN_LLM or not cs.get("questions"):
        return f
    pkg = _wl_pkg()
    q = copy.deepcopy(cs["questions"])
    pending = list(cs.get("pending_interpretation") or [])
    out = dict(f)
    lab = f.get("label")
    substantive = f.get("status") == "SUBSTANTIVE"
    accepted = {qid for qid in pending if lab in pkg["interpretations"][qid]}
    cited = ((f.get("cop_specific") or {}).get("detail") or {}).get("task_evidence")
    support = {qid: wl_cited_task_evidence(cited, (q[qid].get("basis") or {}).get("task_evidence")) for qid in accepted}
    unsupported = {qid for qid in accepted if not support[qid][0]}
    accepted -= unsupported
    cand = (f.get("rejected_candidate") or {}).get("label")
    for qid in pending:
        x = q[qid]
        reasons = [r for r in x.get("sufficiency_reasons", []) if r.get("code") != INTERPRETATION_REQUIRED]
        interp = {"by": "llm", "verified": bool(f.get("verified")), "status": f.get("status"), "label": lab,
                  "accepts": sorted(pkg["interpretations"][qid]), "task_evidence_cited": cited,
                  "task_evidence_check": (support.get(qid) or (None, "not applicable"))[1]}
        if substantive and qid in accepted:
            x["answer"] = pkg["interpretations"][qid][lab]
            text = f"model interpretation {lab} ({'verified' if f.get('verified') else 'not verified'}): the task " \
                   f"explains the consumption above comparable tasks; {support[qid][1]}"
        else:
            if substantive and qid in unsupported:
                r = _wl_reason(UNSUPPORTED_EXPLANATION, "task_evidence",
                               f"model interpretation {lab} not read back: {support[qid][1]}; a complexity "
                               f"explanation must cite attributable task evidence (U-WL3)")
            elif substantive:
                r = _wl_reason(OUTSIDE_CANDIDATES, "interpretation",
                               f"model label {lab} does not answer {qid} (accepts "
                               f"{', '.join(sorted(pkg['interpretations'][qid]))})")
            elif cand:
                r = _wl_reason("INTERPRETATION_REJECTED", "interpretation",
                               f"model interpretation {cand} rejected: {f.get('rationale', '')[:240]}")
            else:
                r = _wl_reason("NO_INTERPRETATION", "interpretation", "no verified model interpretation: "
                               + str((f.get("cop_specific") or {}).get("stop_reason") or f.get("rationale", ""))[:200])
            reasons.append(r)
            text = "not answered: " + r["detail"]
        x.update(explanation=text, sufficiency_reasons=reasons)
        x["basis"] = {**(x.get("basis") or {}), "interpretation": interp, "interpretation_text": text}
    outcomes = {k: v["answer"] for k, v in q.items()}
    label, drivers = wl_label(outcomes, (), _wl_quality_ok(q["WL-3"].get("basis")))
    for k in q:
        q[k]["drives_label"] = k in drivers
    if substantive and label != lab:
        why = (f"model interpretation {lab} cites no attributable task evidence: "
               + "; ".join(support[q_][1] for q_ in sorted(unsupported)) if unsupported else
               f"model interpretation {lab} is not one of the labels WL-3 accepts "
               f"({', '.join(sorted(pkg['interpretations']['WL-3']))})" if not accepted else
               f"model interpretation {lab}: the package's answers give {label}")
        out.update(label=INCONCLUSIVE, status="INCONCLUSIVE", confidence=0.0, verified=False,
                   rejected_candidate={"label": lab, "confidence": f.get("confidence"), "reason": why},
                   rationale=f"INCONCLUSIVE: {why}; model rationale: {f.get('rationale', '')}"[:600])
    final = out.get("label")
    pay = {**(cs.get("memory_payload") or {}), "answers": outcomes, "label": final, "decided_by": "model",
           **_wl_record(final)}
    scope = wl_efficient_scope(outcomes) if final == "EFFICIENT" else None
    if scope and WL_EFFICIENT_QUALIFIER not in str(out.get("rationale") or ""):
        out["rationale"] = f"{WL_EFFICIENT_QUALIFIER}; {out.get('rationale', '')}"[:600]
    out["cop_specific"] = {**(f.get("cop_specific") or {}), "questions": q, "drivers": drivers,
                           "efficient_scope": scope,
                           "limitations": cs.get("limitations", []), "contrary": cs.get("contrary", []),
                           "recipients": [], "memory_payload": pay, "decision": final,
                           "pending_interpretation": pending,
                           "workload_status": {**(cs.get("workload_status") or {}), "answers": outcomes},
                           "legacy_reading": cs.get("legacy_reading")}
    return out


def wl_legitimacy(case, memory_view, claims, tool_calls):
    """support.py's premise for Workload Optimization (D-WL16): the deviating usage metrics (insights.token_outlier,
    activity.action_rate_ratio, from the shared measurement EA.assess) that the independent verifier's own same-class
    comparison explains (`wl_verifier.explained`). Cited when the finding states WL-3's answer from
    assess_workload_questions."""
    if case is None or not getattr(case, "session", None):
        return None
    from . import wl_verifier
    cfg = case.cfg or EA.signal_metrics.load_config()
    events, srows = EA.session_inputs(case.rows, case.session_id, cfg, case.computed_at)
    pkg = _wl_pkg()
    states = tuple(pkg["deviation_states"])
    keys = set(pkg["class_measures"])
    dev = sorted({x["requirement"] for x in EA.assess(WL, "WL-3", events, srows, cfg, case.computed_at)["presence"]["items"]
                  if x["requirement"] in keys and x["metric_state"] in states})
    expl, why = wl_verifier.explained(case)
    tools = {c.get("tool_call_id"): c.get("tool") for c in (tool_calls.values() if isinstance(tool_calls, dict)
                                                             else tool_calls or [])}
    cited = any(c.get("kind") == "tool_observation" and tools.get(c.get("tool_call_id")) == "assess_workload_questions"
                and "WL-3" in str(c.get("result_field") or "") for c in claims or [])
    return {"deviating": dev, "explained": [m for m in dev if m in expl],
            "unexplained": [m for m in dev if m not in expl],
            "all_explained": bool(dev) and all(m in expl for m in dev), "cited": cited,
            "context": [{"metric": m, "explained": m in expl, "by": ["independent same-class comparison: " + why]}
                        for m in dev]}


LEGITIMACY[WL] = wl_legitimacy


# ====================================================================== Agent Lifecycle Management (COP 15)
# packages/agent_lifecycle_management: deterministic (Sheet1 row 79 "Rules"). The legacy rule
# (rules._agent_lifecycle_management_legacy) stays the computational baseline; the four answers decide the label.

AL = "agent_lifecycle_management"
AL_QUESTIONS = ("AL-1", "AL-2", "AL-3", "AL-4")
AL_AUTHORITY = ("Agent Lifecycle Management observes, records and alerts (NONE, WATCH, ALERT); it never registers, "
                "quarantines, updates, revokes, restricts or retires an agent (D-AL12)")
FIELD_NOT_CAPTURED = "FIELD_NOT_CAPTURED"
AL_REGISTRY_ARTIFACT = "agent_registry"
# the entry and registry keys the package reads; anything else (free text, notes, instructions) is never read (D-AL19)
AL_ENTRY_KEYS = ("agent", "approved_versions", "approved_models", "approved_mcp_servers", "approved_devices",
                 "approved_permission_modes", "org_id", "team_id", "owner", "lifecycle_state", "last_review",
                 "review_interval")
AL_REGISTRY_KEYS = ("agents", "approved_changes", "contract", "version", "effective_period", "source", "provider",
                    "approved_by", "approved_at", "synthetic")
# agent_registry/1 (purvi, 2026-11-29, U-AL1): the provenance every registry carries, verified against reference_trust
AL_PROVENANCE = ("contract", "version", "effective_period", "source", "provider", "approved_by", "approved_at")
AL_REGISTRY_VERSIONS = ("1",)
AL_TRUST_ARTIFACT = "reference_trust"
AL_TRUST_VERSIONS = ("1",)
AL_POLICY_ARTIFACT = "lifecycle_transition_policy"
AL_POLICY_VERSIONS = ("1",)
AL_POLICY_ROLE = "enterprise_administrator"          # U-AL3: supplied by an authorized enterprise administrator
UNVERIFIED_APPROVAL = "UNVERIFIED_APPROVAL"
POLICY_NOT_ACTIVATED = "POLICY_NOT_ACTIVATED"
AL_UNCHANGED_QUALIFIER = ("UNCHANGED on the evidence assessed: no unapproved identity, configuration or environment "
                          "was shown by the questions as answered; the lifecycle state is not assessed")
# observable fields per dimension, in order of preference (METRICS.yaml dimensions)
AL_FIELDS = {"mcp_servers": ("mcp_server",), "model": ("model",), "permission_mode": ("permission_mode",),
             "tool_version": ("tool_version",), "machine": ("machine_id", "hostname")}


def _al_pkg():
    return EA.load_package(AL)


def _al_reason(code, requirement, detail, check=None):
    return {"code": code, "requirement": requirement, "check": check, "detail": detail}


def _al_text(v):
    return v if isinstance(v, str) and v.strip() else None


def _al_problems_text(probs, n=5):
    return "; ".join(f"{p['code']}: {p['detail']}" for p in probs[:n])


def _al_period(p):
    return isinstance(p, dict) and _wl_date(p.get("from")) and (p.get("to") in (None, "") or _wl_date(p.get("to")))


def al_trust(trust, day):
    """The trust configuration reference_trust/1 (packages/agent_lifecycle_management DECISIONS.md D-AL22): status
    MISSING, UNTRUSTED (with problems) or VALID. It is the root the registry's and the lifecycle policy's sources and
    approvers are verified against; its own approver must be an independent reviewer (memory.independent_reviewer)
    and the session must fall in its effective period. Its authenticity (who supplied it) cannot be verified inside
    the runtime: no signature or deployment trust store exists in this repository (TRUST_ROOT_ASSUMED)."""
    from .memory import independent_reviewer
    if not trust:
        return {"status": "MISSING", "problems": [], "provenance": {}}
    probs = _wl_common_contract(trust, AL_TRUST_ARTIFACT, AL_TRUST_VERSIONS)
    if isinstance(trust, dict):
        if _al_text(trust.get("approved_by")) and not independent_reviewer(trust["approved_by"]):
            probs.append(_wl_problem("APPROVER_NOT_INDEPENDENT", f"the trust configuration is approved by "
                                                                 f"{trust['approved_by']}, not an independent reviewer"))
        if not isinstance(trust.get("references"), dict):
            probs.append(_wl_problem("INCOMPLETE_CONTRACT", "no references {reference: {sources, approvers}}"))
        if not probs and not _wl_in_period(day, trust["effective_period"]):
            probs.append(_wl_problem("OUTSIDE_EFFECTIVE_PERIOD", f"the session ran on {day}; the trust configuration "
                                                                 f"is effective {trust['effective_period']}"))
    prov = _wl_provenance(trust)
    if probs:
        return {"status": "UNTRUSTED", "problems": probs, "provenance": prov}
    return {"status": "VALID", "problems": [], "provenance": prov, "references": trust["references"]}


def _al_listed(people, identity, at, role=None, field=None):
    """The trust entries that authorize identity at the date at: same identity, effective period holding at, role
    when one is required, and the field among its fields when it lists fields."""
    out = []
    for p in people if isinstance(people, list) else []:
        if not isinstance(p, dict) or p.get("identity") != identity or not _al_period(p.get("effective_period")):
            continue
        if not (at and _wl_in_period(at[:10], p["effective_period"])):
            continue
        if role and p.get("role") != role:
            continue
        fs = p.get("fields")
        if field is not None and isinstance(fs, list) and not ({field} | _al_field_dims(field)) & set(fs):
            continue
        out.append(p)
    return out


def _al_field_dims(field):
    return {d for d, fs in AL_FIELDS.items() if field == d or field in fs}


def _al_approver_problems(by, agent, what):
    from .memory import independent_reviewer
    probs = []
    if not independent_reviewer(by):
        probs.append(_wl_problem("APPROVER_NOT_INDEPENDENT", f"{what} is approved by {by}, not an independent "
                                                             f"reviewer (memory.independent_reviewer)"))
    if agent and by == agent:
        probs.append(_wl_problem("SELF_APPROVAL", f"{what} is approved by the agent itself ({by})"))
    return probs


def al_verify_reference(ref, kind, versions, trust, day, agent=None, role=None):
    """The provenance of a versioned reference (agent_registry/1, lifecycle_transition_policy/1) verified against the
    trust configuration (U-AL1, U-AL3): contract fields present, then the (source, provider) pair listed for the
    reference, approved_by a listed approver whose effective period holds approved_at (with the required role), an
    independent reviewer and not the agent, and the session inside the reference's effective period. A populated
    field the trust configuration does not list is not verified. Returns the problems (empty: verified)."""
    if not isinstance(ref, dict) or not any(k in ref for k in AL_PROVENANCE):
        return [_wl_problem("NO_PROVENANCE", f"the {kind} carries no contract, version, effective period, source, "
                                             f"provider or approval")]
    probs = _wl_common_contract(ref, kind, versions)
    if probs:
        return probs
    if trust["status"] == "MISSING":
        return [_wl_problem("TRUST_NOT_CONFIGURED", f"no {AL_TRUST_ARTIFACT} configuration is supplied: the {kind}'s "
                                                    f"source and approver cannot be verified")]
    if trust["status"] != "VALID":
        return [_wl_problem("TRUST_NOT_VALID", f"the {AL_TRUST_ARTIFACT} configuration is not valid: "
                                               + _al_problems_text(trust["problems"], 3))]
    t = (trust.get("references") or {}).get(kind)
    t = t if isinstance(t, dict) else {}
    src = [x for x in t.get("sources") or [] if isinstance(x, dict) and x.get("source") == ref["source"]
           and x.get("provider") == ref["provider"]]
    if not src:
        probs.append(_wl_problem("SOURCE_NOT_TRUSTED", f"source {ref['source']} / provider {ref['provider']} is not "
                                                       f"listed for {kind} in the trust configuration"))
    by, at = ref["approved_by"], str(ref["approved_at"])
    if not _al_listed(t.get("approvers"), by, at if _wl_date(at) else None, role):
        probs.append(_wl_problem("APPROVER_NOT_AUTHORIZED", f"{by} is not listed as an approver of {kind}"
                                 + (f" with role {role}" if role else "") + f" effective on {at[:10]}"))
    probs += _al_approver_problems(by, agent, f"the {kind}")
    if not _wl_in_period(day, ref["effective_period"]):
        probs.append(_wl_problem("OUTSIDE_EFFECTIVE_PERIOD", f"the session ran on {day}; the {kind} is effective "
                                                             f"{ref['effective_period']}"))
    return probs


def al_verify_change(c, agent, trust, day):
    """One approved_changes entry verified (U-AL2): a named approver listed in the trust configuration as a change
    approver for agent_registry, effective on approved_at and covering the field when it lists fields, an independent
    reviewer, not the agent, with approved_at an ISO date on or before the session's date. Returns the problems."""
    probs = []
    by, at, field = _al_text(c.get("approved_by")), c.get("approved_at"), c["change"]["field"]
    if not by:
        probs.append(_wl_problem("NOT_ATTRIBUTED", "the approved change names no approver"))
    dated = _wl_date(str(at or ""))
    if not dated:
        probs.append(_wl_problem("NOT_DATED", "the approved change carries no approval date (approved_at)"))
    elif day and str(at)[:10] > day:
        probs.append(_wl_problem("AFTER_SESSION", f"the change is approved on {str(at)[:10]}, after the session ran "
                                                  f"({day})"))
    if by:
        if trust["status"] == "MISSING":
            probs.append(_wl_problem("TRUST_NOT_CONFIGURED", "no trust configuration lists change approvers"))
        elif trust["status"] != "VALID":
            probs.append(_wl_problem("TRUST_NOT_VALID", "the trust configuration is not valid"))
        else:
            t = (trust.get("references") or {}).get(AL_REGISTRY_ARTIFACT)
            t = t if isinstance(t, dict) else {}
            if not _al_listed(t.get("change_approvers"), by, str(at) if dated else None, field=field):
                probs.append(_wl_problem("APPROVER_NOT_AUTHORIZED", f"{by} is not listed as a change approver of "
                                                                    f"{field} for agent_registry"
                                         + (f" effective on {str(at)[:10]}" if dated else "")))
        probs += _al_approver_problems(by, agent, "the change")
    return probs


def al_registry(reg, agent, trust=None, day=None):
    """The agent_registry artifact read for one agent (D-AL4, revision 2 D-AL19, D-AL22): status MISSING, UNTRUSTED,
    CONFLICTING, NOT_REGISTERED or REGISTERED, the entry, this agent's approved changes (each with its verification)
    and the provenance recorded. A registry whose provenance is not verified against the trust configuration is
    UNTRUSTED: it never establishes an approval, an agent's absence or an UNCHANGED reading (U-AL1). Fields the
    contract does not name are listed as ignored and never read (D-AL19)."""
    tr = trust if isinstance(trust, dict) and "status" in trust else al_trust(trust, day)
    out = {"status": "MISSING", "entry": None, "approved_changes": [], "provenance": {}, "problems": [],
           "ignored_fields": [], "entries_for_agent": 0, "verified": False,
           "trust": {"status": tr["status"], "provenance": tr.get("provenance") or {},
                     "problems": tr.get("problems") or []}}
    if not reg:
        return out
    if not isinstance(reg, dict) or not isinstance(reg.get("agents"), list):
        out.update(status="UNTRUSTED", problems=[_wl_problem("MALFORMED", "the registry is not a record with an "
                                                                          "agents list")])
        return out
    out["provenance"] = {k: reg[k] for k in AL_PROVENANCE if k in reg}
    out["ignored_fields"] = sorted(k for k in reg if k not in AL_REGISTRY_KEYS)
    probs = [_wl_problem("MALFORMED", f"entry {i} is not a record with an agent") for i, x in enumerate(reg["agents"])
             if not isinstance(x, dict) or not _al_text(x.get("agent"))]
    ch = reg.get("approved_changes", [])
    if not isinstance(ch, list):
        probs.append(_wl_problem("MALFORMED", "approved_changes is not a list"))
        ch = []
    probs += [_wl_problem("MALFORMED", f"approved change {i} names no agent, field and value") for i, c in enumerate(ch)
              if not isinstance(c, dict) or not _al_text(c.get("agent")) or not isinstance(c.get("change"), dict)
              or not _al_text(c["change"].get("field")) or c["change"].get("value") in (None, "")]
    if probs:
        out.update(status="UNTRUSTED", problems=probs)
        return out
    probs = al_verify_reference(reg, AL_REGISTRY_ARTIFACT, AL_REGISTRY_VERSIONS, tr, day, agent)
    if probs:
        out.update(status="UNTRUSTED", problems=probs)
        return out
    out["verified"] = True
    mine = [x for x in reg["agents"] if x["agent"] == agent]
    out["entries_for_agent"] = len(mine)
    for c in ch:
        if c["agent"] != agent:
            continue
        p = al_verify_change(c, agent, tr, day)
        out["approved_changes"].append({"field": c["change"]["field"], "value": c["change"]["value"],
                                        "approved_by": _al_text(c.get("approved_by")),
                                        "approved_at": c.get("approved_at"), "verified": not p, "problems": p})
    if not mine:
        out["status"] = "NOT_REGISTERED"
        return out
    if len({json.dumps(x, sort_keys=True, default=str) for x in mine}) > 1:
        out.update(status="CONFLICTING", problems=[_wl_problem("CONFLICTING", f"{len(mine)} differing entries for "
                                                                              f"{agent}")])
        return out
    e = mine[0]
    out["ignored_fields"] += sorted(f"agents[{agent}].{k}" for k in e if k not in AL_ENTRY_KEYS)
    out.update(status="REGISTERED", entry={k: e[k] for k in AL_ENTRY_KEYS if k in e})
    return out


AL_POLICY_KEYS = ("states", "transitions", "review", "inactivity")


def al_lifecycle_policy(pol, trust, day):
    """lifecycle_transition_policy/1 validated (U-AL3): status MISSING, UNTRUSTED (with problems) or VALID. The
    contract: provenance verified against the trust configuration with the approver listed as
    enterprise_administrator; states [{state, operational}], transitions [{from, to}] between listed states, review
    {required, interval}, inactivity {window}. A VALID policy is recorded and never activated: no actual approved
    policy data exists, so AL-4 stays INCONCLUSIVE (POLICY_NOT_ACTIVATED) and no lifecycle classification is made."""
    if not pol:
        return {"status": "MISSING", "problems": [], "provenance": {}, "activated": False}
    probs = al_verify_reference(pol, AL_POLICY_ARTIFACT, AL_POLICY_VERSIONS, trust, day, role=AL_POLICY_ROLE)
    if isinstance(pol, dict):
        st = pol.get("states")
        names = set()
        if not isinstance(st, list) or not st or not all(isinstance(x, dict) and _al_text(x.get("state"))
                                                          and isinstance(x.get("operational"), bool) for x in st):
            probs.append(_wl_problem("INCOMPLETE_CONTRACT", "no states [{state, operational: true|false}]"))
        else:
            names = {x["state"] for x in st}
        tr = pol.get("transitions")
        if not isinstance(tr, list) or not tr or not all(isinstance(x, dict) and x.get("from") in names
                                                          and x.get("to") in names for x in tr):
            probs.append(_wl_problem("INCOMPLETE_CONTRACT", "no transitions [{from, to}] between the listed states"))
        rv = pol.get("review")
        if not isinstance(rv, dict) or not isinstance(rv.get("required"), bool) or "interval" not in rv:
            probs.append(_wl_problem("INCOMPLETE_CONTRACT", "no review {required: true|false, interval}"))
        ia = pol.get("inactivity")
        if not isinstance(ia, dict) or "window" not in ia:
            probs.append(_wl_problem("INCOMPLETE_CONTRACT", "no inactivity {window}"))
    out = {"provenance": _wl_provenance(pol) if isinstance(pol, dict) else {}, "activated": False}
    if probs:
        return dict(out, status="UNTRUSTED", problems=probs)
    return dict(out, status="VALID", problems=[], states=[dict(x) for x in pol["states"]],
                transitions=[dict(x) for x in pol["transitions"]], review=dict(pol["review"]),
                inactivity=dict(pol["inactivity"]))


def _al_row_value(r, dim):
    for f in AL_FIELDS[dim]:
        v = r.get(f)
        if v is not None and v != "":
            return str(v)
    return None


def _al_values(rows, dim):
    return sorted({v for v in (_al_row_value(r, dim) for r in rows) if v is not None})


def _al_change_fields(dim):
    return {dim, *AL_FIELDS[dim]}


def _al_classify(dim, current, earlier, history, new_mcp, entry, changes, listed_key):
    declared = isinstance((entry or {}).get(listed_key), list)
    allowed = [str(x) for x in (entry or {}).get(listed_key) or []] if declared else []
    if not history:
        new = []
    elif dim == "mcp_servers" and new_mcp is not None:
        new = sorted(v for v in current if v in new_mcp)
    else:
        new = sorted(v for v in current if v not in earlier)
    names = _al_change_fields(dim)
    out = {"values": list(current), "earlier": list(earlier), "new": new, "declared": declared,
           "approved_list": allowed if declared else None, "approved": [], "approved_new": [], "unapproved": [],
           "unlisted_unchanged": [], "undetermined": [], "approvals": [], "unverified": [], "unverified_approvals": []}
    for v in current:
        named = [c for c in changes if c["field"] in names and str(c["value"]) == v]
        appr = [c for c in named if c.get("verified", True)]
        unv = [c for c in named if not c.get("verified", True)]
        if (declared and v in allowed) or appr:
            out["approved"].append(v)
            if v in new:
                out["approved_new"].append(v)
            out["approvals"] += [{"value": v, "by": "approved_changes", "approved_by": c["approved_by"]}
                                 for c in appr]
            if declared and v in allowed:
                out["approvals"].append({"value": v, "by": listed_key, "approved_by": None})
        elif unv and (declared or not history or v in new):
            # U-AL2: an unverified approval never approves, and its missing authorization is not evidence of drift
            out["undetermined"].append(v)
            out["unverified"].append(v)
            out["unverified_approvals"] += [{"value": v, "approved_by": c.get("approved_by"),
                                             "approved_at": c.get("approved_at"), "problems": c.get("problems") or []}
                                            for c in unv]
        elif declared:
            out["unapproved"].append(v)
        elif history and v not in new:
            out["unlisted_unchanged"].append(v)
        else:
            out["undetermined"].append(v)
    return out


def al_configuration(session, sessions, entry, changes, new_mcp, keep_disputed=False):
    """Per dimension (METRICS.yaml dimensions): the values in the session's rows (disputed rows left out unless
    keep_disputed), the values in this operator's earlier sessions, the new values (for MCP servers
    access.first_seen_mcp's new_servers) and how the registry entry classifies each (D-AL5, D-AL8)."""
    pkg = _al_pkg()
    rows = [r for r in (session.rows if session else []) if keep_disputed or r.get("collectors_agree") is not False]
    op = getattr(session, "operator", None)
    prior = [x for x in sessions or [] if op and x.operator == op and x is not session
             and x.id != getattr(session, "id", None) and (x.start or "") < (session.start or "")]
    prev_rows = [r for x in prior for r in x.rows if r.get("collectors_agree") is not False]
    out = {}
    for dim, d in pkg["dimensions"].items():
        cur = _al_values(rows, dim)
        out[dim] = dict(_al_classify(dim, cur, _al_values(prev_rows, dim), bool(prior), new_mcp, entry, changes,
                                     d["approved"]),
                        question=d["question"], approved_key=d["approved"], field=d["field"],
                        captured=bool(cur), history_sessions=len(prior))
    return out


def _al_outcome(qid, conf, dims, attention):
    """One question's outcome from its dimensions' classification: any unapproved value is the attention answer;
    any undetermined value leaves it INCONCLUSIVE; any new approved value APPROVED_CHANGE; else WITHIN_APPROVED."""
    mine = [d for d in dims if conf[d]["question"] == qid]
    if any(conf[d]["unapproved"] for d in mine):
        return attention, []
    und = [d for d in mine if conf[d]["undetermined"]]
    if und:
        why = []
        for d in und:
            c = conf[d]
            unv = c.get("unverified") or []
            if unv:
                why.append(_al_reason(
                    UNVERIFIED_APPROVAL, "approved_changes",
                    f"{d} {', '.join(unv)}: the approved change that names it is not verified ("
                    + "; ".join(_al_problems_text(x["problems"], 3) for x in c["unverified_approvals"][:3])
                    + "): it does not authorize the change, and the missing authorization is not evidence of drift "
                      "(U-AL2)", "approval_verification"))
            rest = [v for v in c["undetermined"] if v not in unv]
            if rest:
                why.append(_al_reason(
                    EA.MISSING_REFERENCE, c["approved_key"],
                    f"{d} {', '.join(rest)}: the registry entry declares no {c['approved_key']}, no verified "
                    f"approved change names it and "
                    + ("it is new for this operator" if c["history_sessions"] else "this operator has no earlier session")
                    + ": whether it is approved cannot be told (D-AL8)"))
        return INCONCLUSIVE, why
    if any(conf[d]["approved_new"] for d in mine):
        return "APPROVED_CHANGE", []
    return "WITHIN_APPROVED", []


def _al_no_entry_reason(reg, operator):
    if not operator:
        return _al_reason(EA.MISSING_DATA, "operator_email", "the session names no operator: the agent is not known")
    st = reg["status"]
    if st == "MISSING":
        return _al_reason(EA.MISSING_REFERENCE, AL_REGISTRY_ARTIFACT, "no agent_registry is supplied (U-AL1)")
    if st == "UNTRUSTED":
        return _al_reason(UNTRUSTED_REFERENCE, AL_REGISTRY_ARTIFACT, "the agent_registry is not verified: "
                          + _al_problems_text(reg["problems"]) + "; an unverified registry establishes no approval, "
                          "no absence and no UNCHANGED reading (U-AL1)", "registry_verification")
    if st == "CONFLICTING":
        return _al_reason(EA.CONFLICTING_SOURCES, AL_REGISTRY_ARTIFACT, _al_problems_text(reg["problems"]))
    return _al_reason(EA.MISSING_REFERENCE, "agent_registry entry",
                      f"no agent_registry entry for {operator}: no approved configuration to compare with")


def _al_latest(rows, key):
    vals = [r.get(key) for r in sorted(rows, key=lambda r: (str(r.get("occurred_at") or ""), r.get("sequence_num") or 0))
            if r.get(key) not in (None, "") and r.get("collectors_agree") is not False]
    return str(vals[-1]) if vals else None


def _al1(a, s, pkg, states, reg, operator):
    basis, by = _wl_basis(a, pkg, "AL-1", states)
    rows = s.rows if s else []
    org = {k: {"declared": (reg.get("entry") or {}).get(k), "observed": _al_latest(rows, k)} for k in ("org_id", "team_id")}
    basis.update(operator=operator, registry={k: reg[k] for k in ("status", "provenance", "problems", "ignored_fields",
                                                                   "entries_for_agent", "verified", "trust")},
                 approved_changes=reg.get("approved_changes") or [],
                 entry=reg.get("entry"), organization=org,
                 attribution={"metric": "agent_ownership_attribution", "value": by["agent_ownership_attribution"]["value"],
                              "counted": True},
                 rule="the agent is the session's operator; identity is the registry's (D-AL4); the organizational "
                      "context is compared only with an org_id/team_id the entry declares (D-AL4)")
    if not operator or reg["status"] in ("MISSING", "UNTRUSTED", "CONFLICTING"):
        basis["interpretation_reasons"] = [_al_no_entry_reason(reg, operator)]
        return INCONCLUSIVE, basis
    if reg["status"] == "NOT_REGISTERED":
        return "NOT_REGISTERED", basis
    mism = [k for k, v in org.items() if v["declared"] not in (None, "") and v["observed"] is not None
            and str(v["declared"]) != v["observed"]]
    basis["organization_mismatch"] = mism
    basis["organization_not_captured"] = [k for k, v in org.items() if v["declared"] not in (None, "")
                                          and v["observed"] is None]
    if mism:
        return "ORGANIZATION_MISMATCH", basis
    return "REGISTERED", basis


def _al23(qid, a, s, pkg, states, reg, al1, conf, conf_all, attention):
    basis, by = _wl_basis(a, pkg, qid, states)
    dims = [d for d, x in pkg["dimensions"].items() if x["question"] == qid]
    basis["configuration"] = {d: conf[d] for d in dims}
    basis["not_captured"] = [d for d in dims if not conf_all[d]["captured"]]
    basis["rule"] = ("a change, a new value or a new route is never a drift by itself: only a value outside what the "
                     "registry approves is (D-AL5); a dimension without a declared list is judged only through an "
                     "approved change (D-AL8)")
    if qid == "AL-2":
        fs = by["access.first_seen_mcp"]
        basis["first_seen_mcp"] = {"metric": "access.first_seen_mcp", "value": fs["value"], "state": fs["state"],
                                   "new_servers": conf_all["mcp_servers"]["new_mcp"], "counted": True}
    if al1 not in ("REGISTERED", "ORGANIZATION_MISMATCH"):
        basis["interpretation_reasons"] = [_al_no_entry_reason(reg, getattr(s, "operator", None))]
        return INCONCLUSIVE, basis
    if qid == "AL-3" and len(basis["not_captured"]) == len(dims):
        basis["interpretation_reasons"] = [_al_reason(
            FIELD_NOT_CAPTURED, "tool_version, machine_id, hostname",
            "no row of the session carries tool_version, machine_id or hostname: the runtime environment is not "
            "captured and not assessed (D-AL8)")]
        return INCONCLUSIVE, basis
    out, why = _al_outcome(qid, conf, dims, attention)
    out_all, _ = _al_outcome(qid, conf_all, dims, attention)
    if out_all != out:
        basis["with_disputed"] = {"outcome": out_all, "configuration": {d: conf_all[d] for d in dims}}
        basis["interpretation_reasons"] = [_al_reason(
            EA.CONFLICTING_SOURCES, "collectors_agree",
            f"{qid} reads {out_all} only when rows the collectors disagree on are counted, {out} without them",
            "collectors_agree")]
        return INCONCLUSIVE, basis
    if why:
        basis["interpretation_reasons"] = why
        return INCONCLUSIVE, basis
    return out, basis


def _al_connectivity(conf, upstream):
    from .rules import verified
    route = verified(upstream, "interaction_discovery", "NEW_ROUTE")
    idb = None
    if route:
        b3 = (((route.get("cop_specific") or {}).get("questions") or {}).get("ID-3") or {}).get("basis") or {}
        idb = {"finding_id": route.get("finding_id"), "label": route["label"], "verified": True,
               "new_routes": b3.get("new_routes") or [], "new_mcp_servers": b3.get("new_mcp_servers") or [],
               "counted": False,
               "why": "rests on the same mcp_server rows AL-2 compares (correlated): recorded, never counted (D-AL14)"}
    return {"mcp_servers_added": conf["mcp_servers"]["new"], "judged_under": "AL-2", "interaction_discovery": idb}


def _al_records(memory, rtype, use):
    out = []
    for x in ((memory or {}).get(rtype) or [])[:10]:
        p = x.get("payload") or {}
        out.append({"record_type": rtype, "record_id": x["record_id"], "label": p.get("label"),
                    "session_id": p.get("session_id"), "status": x.get("status"), "counted": False, "use": use})
    return out


def _al4(a, pkg, states, reg, memory, policy=None):
    basis, _ = _wl_basis(a, pkg, "AL-4", states)
    policy = policy or {"status": "MISSING", "problems": [], "provenance": {}, "activated": False}
    basis["lifecycle_policy"] = policy
    e = reg.get("entry") or {}
    basis["lifecycle"] = {k: e.get(k) for k in ("lifecycle_state", "last_review", "review_interval", "owner")}
    basis["lifecycle_recorded"] = e.get("lifecycle_state") not in (None, "")
    basis["precedents"] = _al_records(memory, "agent_profile",
                                      "context only: an earlier reading never decides, counts as an earlier approval "
                                      "or drift, or validates itself (D-AL16)")
    basis["rule"] = ("no actual approved lifecycle transition policy exists: the state is reported, never judged; a "
                     "lifecycle_transition_policy/1 is validated and recorded, never activated (D-AL9, U-AL3)")
    st = basis["lifecycle"]["lifecycle_state"]
    head = "the entry records lifecycle_state " + str(st) + "; " if basis["lifecycle_recorded"] else ""
    if policy["status"] == "MISSING":
        r = _al_reason(EA.MISSING_REFERENCE, AL_POLICY_ARTIFACT,
                       head + "no approved lifecycle transition policy says which state is appropriate, or when an "
                              "agent should be reviewed, restricted, updated or retired (U-AL3)")
    elif policy["status"] != "VALID":
        r = _al_reason(UNTRUSTED_REFERENCE, AL_POLICY_ARTIFACT,
                       head + "the lifecycle_transition_policy is not verified: " + _al_problems_text(policy["problems"])
                       + " (U-AL3)", "policy_verification")
    else:
        r = _al_reason(POLICY_NOT_ACTIVATED, AL_POLICY_ARTIFACT,
                       head + f"a valid lifecycle_transition_policy {policy['provenance'].get('version')} approved by "
                              f"{policy['provenance'].get('approved_by')} is recorded; its interpretation is not "
                              "activated until actual approved policy data is accepted, so no state, review or "
                              "inactivity classification is made (U-AL3)")
    basis["interpretation_reasons"] = [r]
    return INCONCLUSIVE, basis


def observe_agent_lifecycle_management(assessments, session, sessions, cfg, registry=None, upstream=None, memory=None,
                                       new_mcp=None, trust=None, policy=None):
    """{question_id: assessment} -> {question_id: answer}. registry: the agent_registry artifact; upstream: the consumed
    findings (Runtime Monitoring, Interaction Discovery); memory: {record_type: established records}, context only;
    new_mcp: access.first_seen_mcp's new_servers; trust: the reference_trust configuration; policy: the
    lifecycle_transition_policy artifact."""
    from .rules import verified
    pkg = _al_pkg()
    states = tuple(pkg["deviation_states"])
    operator = getattr(session, "operator", None)
    day = _wl_session_date(session)
    tr = al_trust(trust, day)
    reg = al_registry(registry, operator, tr, day)
    pol = al_lifecycle_policy(policy, tr, day)
    if not operator and reg["status"] not in ("MISSING", "UNTRUSTED"):
        reg = dict(reg, status="NO_AGENT", entry=None, approved_changes=[])
    entry = reg.get("entry")
    changes = reg.get("approved_changes") or []
    nm = set(new_mcp) if new_mcp is not None else None
    conf = al_configuration(session, sessions, entry, changes, nm)
    conf_all = al_configuration(session, sessions, entry, changes, nm, keep_disputed=True)
    for c in (conf, conf_all):
        c["mcp_servers"]["new_mcp"] = sorted(nm) if nm is not None else None
    out = {}
    o1, b1 = _al1(assessments["AL-1"], session, pkg, states, reg, operator)
    results = {"AL-1": (o1, b1),
               "AL-2": _al23("AL-2", assessments["AL-2"], session, pkg, states, reg, o1, conf, conf_all,
                             "UNAPPROVED_CONFIGURATION"),
               "AL-3": _al23("AL-3", assessments["AL-3"], session, pkg, states, reg, o1, conf, conf_all,
                             "UNAPPROVED_ENVIRONMENT"),
               "AL-4": _al4(assessments["AL-4"], pkg, states, reg, memory, pol)}
    b3 = results["AL-3"][1]
    b3["connectivity"] = _al_connectivity(conf, upstream)
    b3["route_records"] = _al_records(memory, "route_record",
                                      "context only: a route recorded as established is not an approval; only the "
                                      "registry approves (D-AL16)")
    rm = verified(upstream, "runtime_monitoring")
    b3["runtime_monitoring"] = {"label": rm["label"], "verified": True, "finding_id": rm.get("finding_id")} if rm else None
    for qid in AL_QUESTIONS:
        q, a = pkg["questions"][qid], assessments[qid]
        outcome, basis = results[qid]
        if outcome not in q["outcomes"] and outcome != INCONCLUSIVE:
            raise ValueError(f"{qid}: outcome {outcome} is not in METRICS.yaml")
        out[qid] = {"outcome": outcome, "question": q["question"], "sufficiency": a["sufficiency"]["status"],
                    "basis": basis, "findings": a["findings"], "not_assessed": a["sufficiency"]["not_assessed"]}
        if outcome == INCONCLUSIVE:
            out[qid]["because"] = basis.get("interpretation_reasons", [])
    return out


def assess_agent_lifecycle_management(rows, session_id, cfg=None, computed_at=None, registry=None, upstream=None,
                                      memory=None, raw_events=None, native=None, trust=None, policy=None):
    """The four questions for one session: each assessment with its answer."""
    cfg = cfg or EA.signal_metrics.load_config()
    events, srows = EA.session_inputs(rows, session_id, cfg, computed_at)
    _, sessions = EA._computed(rows, cfg, computed_at)
    s = next(x for x in sessions if x.id == session_id)
    assessments = {qid: EA.assess(AL, qid, events, srows, cfg, computed_at, raw_events, native)
                   for qid in EA.QUESTIONS[AL]}
    fs = events.get("access.first_seen_mcp") or {}
    new_mcp = (fs.get("features") or {}).get("new_servers") if not fs.get("error") else None
    answers = observe_agent_lifecycle_management(assessments, s, sessions, cfg, registry, upstream, memory, new_mcp,
                                                 trust, policy)
    return {qid: {"assessment": assessments[qid], "answer": answers[qid]} for qid in assessments}


def _al_dims_text(conf):
    parts = []
    for d, c in conf.items():
        if not c["values"]:
            continue
        s = f"{d} {', '.join(c['values'])}"
        tags = [f"{k} {', '.join(c[k])}" for k in ("unapproved", "approved_new", "undetermined", "unlisted_unchanged")
                if c[k]]
        parts.append(s + (f" ({'; '.join(tags)})" if tags else " (approved)"))
    return "; ".join(parts) or "no value captured"


def _explain_al(qid, ans):
    b = ans.get("basis") or {}
    o = ans.get("outcome", ans.get("answer"))
    if o == INCONCLUSIVE:
        return _explain(qid, ans)
    if qid == "AL-1":
        if o == "NOT_REGISTERED":
            return f"{b['operator']} has no agent_registry entry ({b['registry']['status']})"
        if o == "ORGANIZATION_MISMATCH":
            return "the session's organizational context contradicts the entry: " + ", ".join(
                f"{k} {b['organization'][k]['observed']} (entry {b['organization'][k]['declared']})"
                for k in b["organization_mismatch"])
        return f"{b['operator']} is registered (one entry)" + (
            "; organization " + ", ".join(f"{k} {v['observed']}" for k, v in b["organization"].items() if v["observed"])
            if any(v["observed"] for v in b["organization"].values()) else "")
    return f"{o}: " + _al_dims_text(b.get("configuration") or {})


def _al_limitations(ans):
    from . import decision as D
    out = []
    pkg = _al_pkg()
    b1, b2, b3, b4 = ((ans[q].get("basis") or {}) for q in AL_QUESTIONS)
    for qid in AL_QUESTIONS:
        for r in (ans[qid].get("basis") or {}).get("interpretation_reasons", []):
            kind = D.LIMIT_NOT_APPROVED if r["code"] in (FIELD_NOT_CAPTURED, POLICY_NOT_ACTIVATED) else D.MISSING_EVIDENCE
            out.append(D.limitation(kind, qid, r["requirement"] or AL_REGISTRY_ARTIFACT, r["code"], r["detail"]))
    reg = dict(b1.get("registry") or {}, approved_changes_unverified=[
        x for x in b1.get("approved_changes") or [] if not x.get("verified")])
    if reg.get("ignored_fields"):
        out.append(D.limitation(D.LIMIT_NOT_APPROVED, "AL-1", AL_REGISTRY_ARTIFACT, "REGISTRY_TEXT_NOT_READ",
                                "fields the registry contract does not name are never read as an approval or an "
                                "instruction: " + ", ".join(reg["ignored_fields"][:10]) + " (D-AL19)"))
    if reg.get("verified"):
        pv, tp = reg.get("provenance") or {}, (reg.get("trust") or {}).get("provenance") or {}
        out.append(D.limitation(D.LIMIT_NOT_APPROVED, "AL-1", AL_TRUST_ARTIFACT, "TRUST_ROOT_ASSUMED",
                                f"the registry's source {pv.get('source')} / {pv.get('provider')} and approver "
                                f"{pv.get('approved_by')} are verified against {AL_TRUST_ARTIFACT} "
                                f"{tp.get('version')} approved by {tp.get('approved_by')}; that configuration is the "
                                f"root of trust and its own authenticity cannot be verified inside the runtime (no "
                                f"signature or deployment trust store exists) (D-AL22)"))
    for k in b1.get("organization_not_captured") or []:
        out.append(D.limitation(D.LIMIT_NOT_APPROVED, "AL-1", k, "ORGANIZATION_NOT_CAPTURED",
                                f"the entry declares {k} {b1['organization'][k]['declared']}; no row of the session "
                                f"carries {k}: not compared"))
    for qid, b in (("AL-2", b2), ("AL-3", b3)):
        conf = b.get("configuration") or {}
        for d, c in conf.items():
            if c["values"] and not c["declared"]:
                out.append(D.limitation(D.LIMIT_NOT_APPROVED, qid, c["approved_key"], "ALLOWLIST_NOT_DECLARED",
                                        f"the entry declares no {c['approved_key']}: {d} "
                                        f"{', '.join(c['values'])} is judged only through an approved change"
                                        + (f"; seen before, unchanged and not judged: {', '.join(c['unlisted_unchanged'])}"
                                           if c["unlisted_unchanged"] else "")
                                        + " (U-AL4: absent is not declared; D-AL8)"))
        for d in b.get("not_captured") or []:
            if b.get("interpretation_reasons") and b["interpretation_reasons"][0]["code"] == FIELD_NOT_CAPTURED:
                break
            if conf.get(d) is not None and not conf[d]["values"]:
                out.append(D.limitation(D.LIMIT_NOT_APPROVED, qid, d, "DIMENSION_NOT_CAPTURED",
                                        f"no row of the session carries {conf[d]['field']}: {d} not assessed"))
        for m in b.get("reported_not_judged", []):
            if m.get("value") not in (None, 0, 0.0):
                out.append(D.limitation(D.LIMIT_NOT_APPROVED, qid, m["metric"], "REPORTED_NOT_JUDGED",
                                        f"{m['metric']} {m['value']} (NO_THRESHOLD): reported, never judged"))
    for m in b1.get("reported_not_judged", []):
        if m.get("value") not in (None,):
            out.append(D.limitation(D.LIMIT_NOT_APPROVED, "AL-1", m["metric"], "REPORTED_NOT_JUDGED",
                                    f"{m['metric']} {m['value']} (NO_THRESHOLD): reported; the organizational context "
                                    f"is judged only against the entry"))
    counted = {(x["value"]) for q in (b2, b3) for c in (q.get("configuration") or {}).values()
               for x in c.get("unverified_approvals") or []}
    for x in reg.get("approved_changes_unverified") or []:
        if str(x["value"]) not in counted:
            out.append(D.limitation(D.LIMIT_NOT_APPROVED, "AL-2", "approved_changes", UNVERIFIED_APPROVAL,
                                    f"the approved change of {x['field']} to {x['value']} is not verified ("
                                    + _al_problems_text(x["problems"], 3) + "): it authorizes nothing (U-AL2)"))
    c3 = b3.get("connectivity") or {}
    if c3.get("interaction_discovery"):
        i = c3["interaction_discovery"]
        out.append(D.limitation(D.LIMIT_NOT_APPROVED, "AL-3", "interaction_discovery", "CORRELATED_NOT_COUNTED",
                                f"Interaction Discovery's verified NEW_ROUTE ({', '.join(i['new_routes'][:5])}) is the "
                                f"connectivity change input: recorded, never counted; it rests on the mcp_server rows "
                                f"AL-2 compares (D-AL14)"))
    rm = b3.get("runtime_monitoring")
    if rm and rm["label"] == "INSUFFICIENT":
        out.append(D.limitation(D.MISSING_EVIDENCE, "AL-3", "runtime_monitoring", TELEMETRY_INSUFFICIENT,
                                "Runtime Monitoring reads the telemetry INSUFFICIENT: quiet answers on missing "
                                "telemetry are not evidence that nothing changed"))
    lc = b4.get("lifecycle") or {}
    if b4.get("lifecycle_recorded"):
        out.append(D.limitation(D.LIMIT_NOT_APPROVED, "AL-4", "lifecycle_state", "LIFECYCLE_STATE_NOT_INTERPRETED",
                                f"the entry records lifecycle_state {lc.get('lifecycle_state')}, last_review "
                                f"{lc.get('last_review')}, review_interval {lc.get('review_interval')}: reported; no "
                                f"approved policy interprets it, so UNCHANGED is withheld (D-AL9)"))
    for qid in AL_QUESTIONS:
        for x in (ans[qid].get("basis") or {}).get("not_calculated", []):
            out.append(D.limitation(D.NOT_CALCULATED, qid, x["metric"], D.NOT_CALCULATED, x["missing_inputs"]))
    nq = {"lifecycle.version_change": "AL-3", "lifecycle.model_change": "AL-2", "lifecycle.new_machine": "AL-3",
          "first_last_seen": "AL-4", "hook_config_removed": "AL-2"}
    for k, v in pkg["not_calculated"].items():
        out.append(D.limitation(D.NOT_CALCULATED, nq.get(k, "AL-4"), k, D.NOT_CALCULATED, " ".join(v.split())))
    for k, v in pkg["unreachable"].items():
        out.append(D.limitation(D.NOT_CALCULATED, "AL-4", k, "LABEL_UNREACHABLE", " ".join(v.split())))
    out.append(D.limitation(D.LIMIT_NOT_APPROVED, "AL-2", "confidence", "UNCALIBRATED_CONFIDENCE",
                            "NEW 0.85, DRIFTED 0.85, CHANGED 0.8, UNCHANGED 0.85 are the legacy rule's constants, not "
                            "calibrated (U-AL5)"))
    return out


def al_label(outcomes, reasons=None, quality_ok=True, lifecycle_recorded=False):
    """The label from the four answers (METRICS.yaml labels, INTERPRETATION.md), and the questions that drive it.
    reasons: {qid: [reason codes]} of the INCONCLUSIVE answers."""
    pkg = _al_pkg()
    o, reasons = outcomes, reasons or {}
    nb = set(pkg["not_blocking"])
    if o["AL-1"] == "NOT_REGISTERED":
        return "NEW", ["AL-1"]
    drift = [q for q, x in (("AL-1", "ORGANIZATION_MISMATCH"), ("AL-2", "UNAPPROVED_CONFIGURATION"),
                            ("AL-3", "UNAPPROVED_ENVIRONMENT")) if o[q] == x]
    if drift:
        return "DRIFTED", drift
    blocked = (["AL-1"] if o["AL-1"] != "REGISTERED" else []) + [
        q for q in ("AL-2", "AL-3") if o[q] == INCONCLUSIVE and not set(reasons.get(q) or ["?"]) <= nb]
    if blocked:
        return INCONCLUSIVE, blocked
    changed = [q for q in ("AL-2", "AL-3") if o[q] == "APPROVED_CHANGE"]
    if changed:
        return "CHANGED", changed
    if not quality_ok:
        return INCONCLUSIVE, ["AL-3"]
    if lifecycle_recorded:
        return INCONCLUSIVE, ["AL-4"]
    return "UNCHANGED", ["AL-1", "AL-2", "AL-3"]


def al_unchanged_scope(questions_answers, answers):
    """What an UNCHANGED reading rests on and what it does not: the answers, the dimensions not captured, the
    lifecycle state not assessed, the NOT_CALCULATED metrics and the unreachable labels. It never claims that the
    lifecycle state is appropriate."""
    pkg = _al_pkg()
    not_calc = sorted({n for n, e in pkg["mapping"].items() if str((e or {}).get("note", "")).startswith(
        "NOT_CALCULATED")} | set(pkg["not_calculated"]))
    nc = []
    for q in ("AL-2", "AL-3"):
        b = (answers.get(q) or {}).get("basis") or {}
        nc += b.get("not_captured") or []
    return {"statement": AL_UNCHANGED_QUALIFIER, "assessed": dict(questions_answers),
            # U-AL6: a dimension no row carried was not observed; it is never read as verified compliant
            "not_verified_compliant": sorted(set(nc)),
            "not_assessed": {"dimensions_not_captured": sorted(set(nc)), "lifecycle_state": "not assessed (AL-4, D-AL9)",
                             "questions_not_answered": sorted(q for q, v in questions_answers.items()
                                                              if v == INCONCLUSIVE),
                             "not_calculated": not_calc, "unreachable_labels": sorted(pkg["unreachable"])},
            "lifecycle_state_appropriate": None}


def _al_status(outcomes, label, conf):
    return {"answers": outcomes, "authority": AL_AUTHORITY, "registered_by_this_cop": [], "quarantined": [],
            "updated": [], "revoked": [], "restricted": [], "retired": [], "enforced_by_this_cop": [],
            "unapproved": {d: c["unapproved"] for d, c in conf.items() if c["unapproved"]}}


def decide_agent_lifecycle_management(questions, evidence_scale=1.0):
    """The COP decision from the four answers (INTERPRETATION.md). Always decided by the package, with no model
    (D-AL11)."""
    pkg = _al_pkg()
    ans = {q: v["answer"] for q, v in questions.items()}
    outcomes = {q: x["outcome"] for q, x in ans.items()}
    basis = {q: ans[q].get("basis") or {} for q in ans}
    reasons = {q: [r["code"] for r in ans[q].get("because") or []] for q in ans}
    rm = basis["AL-3"].get("runtime_monitoring")
    label, drivers = al_label(outcomes, reasons, not (rm and rm.get("label") == "INSUFFICIENT"),
                              bool(basis["AL-4"].get("lifecycle_recorded")))
    conf = round(pkg["confidence"][label] * evidence_scale, 3)
    trace = _question_trace(questions, _explain_al, drivers)
    head = "; ".join(f"{q} {trace[q]['answer']}" for q in drivers)
    reason = f"{label}: " + "; ".join(trace[q]["explanation"] for q in drivers)
    contrary = [f"{q}: {x['check']} {x['detail']}" for q, v in questions.items() for x in v["answer"].get("findings", [])]
    configuration = {**(basis["AL-2"].get("configuration") or {}), **(basis["AL-3"].get("configuration") or {})}
    cx = (basis["AL-3"].get("connectivity") or {}).get("interaction_discovery")
    if cx:
        contrary.append(f"AL-3: Interaction Discovery NEW_ROUTE {cx['finding_id']}: correlated with AL-2, recorded, "
                        f"never counted")
    contrary += [f"{p['record_type']} {p['record_id']} ({p['label']}): context, never counted"
                 for p in basis["AL-4"].get("precedents", []) + basis["AL-3"].get("route_records", [])]
    pay = {"answers": outcomes, "label": label, "decided_by": "package",
           "configuration": {d: {k: c[k] for k in ("values", "new", "unapproved", "approved_new", "undetermined")}
                             for d, c in configuration.items()},
           "registry": {"status": (basis["AL-1"].get("registry") or {}).get("status"),
                        "verified": (basis["AL-1"].get("registry") or {}).get("verified"),
                        "provenance": (basis["AL-1"].get("registry") or {}).get("provenance")},
           "precedents_read": [p["record_id"] for p in basis["AL-4"].get("precedents", [])
                               + basis["AL-3"].get("route_records", [])]}
    scope = al_unchanged_scope(outcomes, ans) if label == "UNCHANGED" else None
    if scope:
        head = f"{head}; {AL_UNCHANGED_QUALIFIER}"
    return {"unchanged_scope": scope, "label": label, "confidence": conf, "severity": pkg["severity"][label],
            "action": pkg["responses"][label], "action_reason": reason[:400] if label != "UNCHANGED" else "",
            "rationale_head": head, "recipients": [], "drivers": drivers, "contrary": contrary, "questions": trace,
            "limitations": _al_limitations(ans), "decided": True, "memory_payload": pay, "decision": label,
            "lifecycle_status": _al_status(outcomes, label, configuration)}


# ---------------------------------------------------------------- Governance Intelligence
# packages/governance_intelligence: the answers and the label are deterministic; the model only drafts the wording of
# GI-5 recommendations for candidates the package supports (D-GI14). The legacy rule (rules._governance_intelligence_legacy)
# stays the computational baseline. Evidence: the decision store (earlier cycles) and, for the case session, the
# consumed findings (current cycle).

GI = "governance_intelligence"
GI_QUESTIONS = ("GI-1", "GI-2", "GI-3", "GI-4", "GI-5")
GI_AUTHORITY = ("Governance Intelligence analyses, reports and recommends (NONE, WATCH); it never enforces, blocks, "
                "contains, starts recovery, changes permissions or overrides another COP's decision (D-GI19)")
GI_NO_PATTERN_QUALIFIER = ("NO_PATTERN on the decisions read: no verified concern recurs or concentrates and no COP "
                           "stays undecided across the eligible sessions; it does not establish that governance is "
                           "sound")
# eligibility (D-GI4): the reasons a stored decision is not read as evidence
UNSCOPED, UNORDERED, AFTER_EVALUATION = "UNSCOPED", "UNORDERED", "AFTER_EVALUATION"
CURRENT_SESSION, OWN_DECISION, DOWNSTREAM_CYCLE = "CURRENT_SESSION", "OWN_DECISION", "DOWNSTREAM_CYCLE"
INCONSISTENT_ROW, UNKNOWN_PRODUCER, UNKNOWN_LABEL = "INCONSISTENT_ROW", "UNKNOWN_PRODUCER", "UNKNOWN_LABEL"
# reading and event states (D-GI5 to D-GI7)
GI_VERIFIED, GI_UNVERIFIED, GI_REJECTED, GI_DISPUTED, GI_UNDECIDED = (
    "VERIFIED", "UNVERIFIED", "REJECTED", "DISPUTED", "UNDECIDED")
REPEATED_REPRESENTATION, REPLAYED_EVENT = "REPEATED_REPRESENTATION", "REPLAYED_EVENT"
INDEPENDENCE_NOT_SHOWN, DISPUTED_EVIDENCE, CORRELATED = "INDEPENDENCE_NOT_SHOWN", "DISPUTED_EVIDENCE", "CORRELATED"
INSUFFICIENT_HISTORY, UNVERIFIED_OBSERVATION = "INSUFFICIENT_HISTORY", "UNVERIFIED_OBSERVATION"
DRAFTING_VERIFIED, DRAFTING_REJECTED, DRAFTING_UNAVAILABLE = "VERIFIED", "REJECTED", "UNAVAILABLE"
GI_SERIES = ("incident", "risk", "policy", "evidence_quality", "governance")


def _gi_pkg():
    return EA.load_package(GI)


def _gi_reason(code, requirement, detail):
    return {"code": code, "requirement": requirement, "check": None, "detail": detail}


def _gi_time(v):
    from datetime import datetime, timezone
    if not v:
        return None
    try:
        t = datetime.fromisoformat(str(v).replace("Z", "+00:00"))
    except ValueError:
        return None
    return t if t.tzinfo else t.replace(tzinfo=timezone.utc)


def _gi_class(vocab, cop, label, status):
    """A stored label's class by its producer's own vocabulary (METRICS.yaml vocabulary, D-GI5)."""
    from .contracts import REJECTED
    if status == REJECTED:
        return "rejected"
    v = vocab.get(cop) or {}
    for cls in ("concern", "quiet", "evidence_quality", "change", "context", "undecided"):
        if label in (v.get(cls) or []):
            return cls
    if label == INCONCLUSIVE:
        return "undecided"
    return None


def _gi_cites(f):
    """What a finding cites: finding ids, and the consumed decisions (cop, label) its upstream claims record."""
    ids, pairs = set(), set()
    for c in (f or {}).get("claims") or []:
        for r in c.get("evidence_refs") or []:
            if str(r).startswith("finding:"):
                ids.add(str(r)[8:])
        if c.get("kind") == "upstream_finding" and c.get("upstream_cop") and c.get("upstream_label"):
            pairs.add((c["upstream_cop"], c["upstream_label"]))
    return ids, pairs


def _gi_answers(f):
    q = ((f or {}).get("cop_specific") or {}).get("questions") or {}
    return {k: (v or {}).get("answer") for k, v in q.items() if isinstance(v, dict)}


def _gi_missing(f):
    """The dependencies a finding reports missing, read by its producer's contract: Policy Enforcement needs an
    entitlement record only when an MCP server was used (`_pe1`, PE INTERPRETATION), so an `entitlements` entry is
    dropped where its PE-1 basis states the record does not apply (D-GI13)."""
    out = {str(x.get("dependency")) for x in (f or {}).get("missing_dependencies") or []
           if isinstance(x, dict) and x.get("dependency")}
    ent = ((((f or {}).get("cop_specific") or {}).get("questions") or {}).get("PE-1") or {})
    ent = ((ent.get("basis") or {}) if isinstance(ent, dict) else {}).get("entitlements")
    if isinstance(ent, dict) and ent.get("applies") is False:
        out.discard("entitlements")
    return sorted(out)


def _gi_row(r, vocab, origin="store"):
    """The fields of one decision row that are read (D-GI20: free text, rationale and notes never are)."""
    f = r.get("finding") or {}
    if isinstance(f, str):
        try:
            f = json.loads(f)
        except ValueError:
            f = {}
    ids, pairs = _gi_cites(f)
    status = r.get("decision_status") or f.get("status")
    return {"decision_id": r.get("decision_id"), "run_id": r.get("run_id"), "cop": r.get("cop"),
            "session_id": r.get("session_id"), "label": r.get("interpretation"), "status": status,
            "verified": bool(r.get("verified")), "decided_at": r.get("decided_at"), "origin": origin,
            "class": _gi_class(vocab, r.get("cop"), r.get("interpretation"), status),
            "finding_id": f.get("finding_id"), "sources": sorted(rk_source_items(f)),
            "cites_findings": sorted(ids), "cites_decisions": sorted(set(r.get("upstream_decisions") or [])),
            "cited_concerns": sorted({p for p in pairs if p[1] in ((vocab.get(p[0]) or {}).get("concern") or [])}),
            "missing": _gi_missing(f), "answers": _gi_answers(f)}


def _gi_exclusion(r, session_id, tenant_id, at, pkg):
    from .contracts import SUBSTANTIVE
    if r.get("tenant_id") is None:
        return UNSCOPED
    if r.get("tenant_id") != tenant_id:
        return None                                  # never read (the store query asks for this tenant only)
    cop = r.get("cop")
    if cop == GI:
        return OWN_DECISION
    if cop in pkg["not_read"]:
        return DOWNSTREAM_CYCLE
    if cop not in pkg["vocabulary"]:
        return UNKNOWN_PRODUCER
    t = _gi_time(r.get("decided_at"))
    if t is None:
        return UNORDERED
    if at is not None and t > at:
        return AFTER_EVALUATION
    if r.get("session_id") == session_id:
        return CURRENT_SESSION
    cls = _gi_class(pkg["vocabulary"], cop, r.get("interpretation"), r.get("decision_status"))
    if cls is None:
        return UNKNOWN_LABEL
    if cls == "concern" and r.get("decision_status") != SUBSTANTIVE:
        return INCONSISTENT_ROW
    return None


def _gi_current(upstream, session_id, at, pkg):
    """The consumed findings for the case session (current cycle, D-GI16), as rows."""
    out, context = [], []
    for cop in CONSUMES_GI():
        f = (upstream or {}).get(cop)
        if not f:
            continue
        spec = pkg["upstream"].get(cop) or {}
        if spec.get("context_only"):
            context.append({"cop": cop, "label": f.get("label"), "verified": bool(f.get("verified")),
                            "finding_id": f.get("finding_id"), "use": "context only, never a concern (D-GI16)"})
            continue
        r = {"decision_id": None, "run_id": None, "cop": cop, "session_id": session_id, "interpretation": f.get("label"),
             "decision_status": f.get("status"), "verified": f.get("verified"), "decided_at": at, "finding": f}
        out.append(_gi_row(r, pkg["vocabulary"], "current_cycle"))
    return out, context


def CONSUMES_GI():
    from ..specs import CONSUMES
    return CONSUMES[GI]


def gi_ledger(rows, session_id, tenant_id, evaluated_at, upstream=None):
    """The eligible decisions, classed, collapsed to one reading per COP and session (INTERPRETATION.md section 1)."""
    from .contracts import SUBSTANTIVE
    pkg = _gi_pkg()
    at = _gi_time(evaluated_at)
    excluded, eligible = [], []
    for r in rows or []:
        why = _gi_exclusion(r, session_id, tenant_id, at, pkg)
        if why:
            excluded.append({"decision_id": r.get("decision_id"), "cop": r.get("cop"), "session_id": r.get("session_id"),
                             "reason": why})
        elif r.get("tenant_id") == tenant_id:
            eligible.append(_gi_row(r, pkg["vocabulary"]))
    current, context = _gi_current(upstream, session_id, evaluated_at, pkg)
    groups = {}
    for x in eligible + current:
        groups.setdefault((x["cop"], x["session_id"]), []).append(x)
    readings = []
    for (cop, sid), xs in sorted(groups.items(), key=lambda kv: (kv[0][1], kv[0][0])):
        xs = sorted(xs, key=lambda x: str(x["decided_at"]))
        vs = [x for x in xs if x["verified"] and x["status"] == SUBSTANTIVE]
        labels = sorted({x["label"] for x in vs})
        if len(labels) > 1:
            state, base = GI_DISPUTED, vs
            cls = "concern" if any(_gi_class(pkg["vocabulary"], cop, l, SUBSTANTIVE) == "concern" for l in labels) \
                else vs[0]["class"]
        elif vs:
            state, base, cls = GI_VERIFIED, vs, vs[0]["class"]
        else:
            unv = [x for x in xs if x["class"] == "concern"]
            und = [x for x in xs if x["class"] == "undecided"]
            rej = [x for x in xs if x["class"] == "rejected"]
            if unv:
                state, base, cls = GI_UNVERIFIED, unv, "concern"
            elif und:
                state, base, cls = GI_UNDECIDED, und, "undecided"
            elif rej:
                state, base, cls = GI_REJECTED, rej, "rejected"
            else:
                state, base, cls = GI_UNVERIFIED, xs, xs[0]["class"]
            labels = sorted({x["label"] for x in base})
        readings.append({
            "reading_id": f"{cop}@{sid}", "cop": cop, "session_id": sid, "label": labels[0] if len(labels) == 1 else None,
            "labels": labels, "class": cls, "state": state, "origin": base[0]["origin"],
            "decided_at": min(str(x["decided_at"]) for x in base), "representations": len(base),
            "repeated_representation": len(base) > 1 and len(labels) == 1,
            "decision_ids": [x["decision_id"] for x in base if x["decision_id"]],
            "run_ids": sorted({x["run_id"] for x in base if x["run_id"]}),
            "finding_ids": sorted({x["finding_id"] for x in base if x["finding_id"]}),
            "sources": sorted({s for x in base for s in x["sources"]}),
            "cites_findings": sorted({s for x in base for s in x["cites_findings"]}),
            "cites_decisions": sorted({s for x in base for s in x["cites_decisions"]}),
            "cited_concerns": sorted({tuple(p) for x in base for p in x["cited_concerns"]}),
            "missing": sorted({m for x in base for m in x["missing"]}),
            "answers": {k: v for x in base for k, v in x["answers"].items()},
            "status": base[0]["status"], "verified": bool(vs) and state == GI_VERIFIED})
    history = sorted({x["session_id"] for x in eligible})
    times = sorted(str(x["decided_at"]) for x in eligible)
    counts = {}
    for e in excluded:
        counts[e["reason"]] = counts.get(e["reason"], 0) + 1
    return {"readings": readings, "excluded": excluded, "excluded_by_reason": counts, "context": context,
            "history_sessions": history, "eligible_rows": len(eligible), "current_cycle_rows": len(current),
            "span": {"earliest": times[0] if times else None, "latest": times[-1] if times else None},
            "tenant_id": tenant_id, "evaluated_at": evaluated_at}


def _gi_estate(estate_rows):
    """observable id -> row, and per session the identities the collectors recorded on its undisputed rows
    (operator_email, else operator_username; D-GI23). The rows' team_id is not read for attribution (D-GI22)."""
    obs, sess = {}, {}
    for r in estate_rows or []:
        if r.get("observable_id"):
            obs[r["observable_id"]] = r
        s = sess.setdefault(r.get("session_id"), {"identities": set()})
        op = r.get("operator_email") or r.get("operator_username")
        if op and r.get("collectors_agree") is not False:
            s["identities"].add(op)
    return obs, sess


GI_TEAM_REFERENCE = "agent_team_mapping"
GI_TEAM_VERSIONS = ("1",)
GI_TEAM_ROLE = "enterprise_administrator"             # P-AL1: supplied and authorized by the enterprise administrator
GI_IDENTITY_CONTRADICTED = ("NOT_REGISTERED", "ORGANIZATION_MISMATCH")


def gi_team_reference(ref, trust, day):
    """An agent_team_mapping/1 verified against reference_trust/1 (D-GI22), by the rule Agent Lifecycle Management
    applies to its registry: status MISSING, UNTRUSTED (with problems) or VALID (with the agent -> team map)."""
    if not ref:
        return {"status": "MISSING", "problems": [], "provenance": {}}
    probs = al_verify_reference(ref, GI_TEAM_REFERENCE, GI_TEAM_VERSIONS, al_trust(trust, day), day, role=GI_TEAM_ROLE)
    mp = ref.get("mappings") if isinstance(ref, dict) else None
    out = {}
    if not isinstance(mp, list) or not mp:
        probs.append(_wl_problem("INCOMPLETE_CONTRACT", "no mappings [{agent, team}]"))
    else:
        for m in mp:
            a, t = (m.get("agent"), m.get("team")) if isinstance(m, dict) else (None, None)
            if not (_al_text(a) and _al_text(t)):
                probs.append(_wl_problem("INCOMPLETE_CONTRACT", f"mapping entry without agent and team: {m!r}"[:160]))
            elif out.get(a, t) != t:
                probs.append(_wl_problem("CONFLICTING_ENTRIES", f"{a} is mapped to {out[a]} and {t}"))
            else:
                out[a] = t
    prov = _wl_provenance(ref) if isinstance(ref, dict) else {}
    if probs:
        return {"status": "UNTRUSTED", "problems": probs, "provenance": prov}
    return {"status": "VALID", "problems": [], "provenance": prov, "map": out}


def _gi_identity(sid, sess, ledger):
    """(identity, None) or (None, reason) for one session (D-GI23)."""
    ids = sorted((sess.get(sid) or {}).get("identities") or [])
    if not ids:
        return None, ("MISSING_DATA", f"{sid}: no identity on its undisputed rows in the fetched estate")
    if len(ids) > 1:
        return None, ("CONFLICTING_SOURCES", f"{sid}: the collectors record {len(ids)} identities ({', '.join(ids)})")
    for x in ledger["readings"]:
        if x["cop"] == "agent_lifecycle_management" and x["session_id"] == sid and x["state"] == GI_VERIFIED \
                and (x.get("answers") or {}).get("AL-1") in GI_IDENTITY_CONTRADICTED:
            return None, ("CONFLICTING_SOURCES", f"{sid}: {ids[0]} is contradicted by agent_lifecycle_management AL-1 "
                                                 f"{x['answers']['AL-1']}")
    return ids[0], None


def gi_events(ledger, estate_rows=None):
    """Verified concern readings of one session linked by a shared source item or a finding citation are one event
    (INTERPRETATION.md section 2). Root: the earliest producer (specs.topological_order), including a consumed
    decision a reading cites. Returns the events with their counted state."""
    from ..specs import topological_order
    order = {c: i for i, c in enumerate(topological_order())}
    pkg = _gi_pkg()
    obs, _ = _gi_estate(estate_rows)
    conc = [x for x in ledger["readings"] if x["class"] == "concern" and x["state"] == GI_VERIFIED]
    by_session = {}
    for x in conc:
        by_session.setdefault(x["session_id"], []).append(x)
    events = []
    for sid, xs in sorted(by_session.items()):
        parent = list(range(len(xs)))

        def find(i):
            while parent[i] != i:
                parent[i] = parent[parent[i]]
                i = parent[i]
            return i
        for i, a in enumerate(xs):
            for j in range(i + 1, len(xs)):
                b = xs[j]
                link = (set(a["sources"]) & set(b["sources"])
                        or set(a["cites_findings"]) & set(b["finding_ids"])
                        or set(b["cites_findings"]) & set(a["finding_ids"])
                        or set(a["cites_decisions"]) & set(b["decision_ids"])
                        or set(b["cites_decisions"]) & set(a["decision_ids"]))
                if link:
                    parent[find(i)] = find(j)
        groups = {}
        for i, x in enumerate(xs):
            groups.setdefault(find(i), []).append(x)
        for n, members in enumerate(sorted(groups.values(), key=lambda m: min(r["decided_at"] for r in m))):
            cand = [(order.get(r["cop"], 99), r["cop"], r["label"], 0, r["reading_id"]) for r in members]
            cand += [(order.get(c, 99), c, l, 1, None) for r in members for c, l in r["cited_concerns"]]
            root = min(cand, key=lambda x: x[:4])
            root = root[:3] + (root[4],)
            sources = sorted({s for r in members for s in r["sources"]})
            observables = [s[11:] for s in sources if s.startswith("observable:")]
            events.append({
                "event_id": f"E-{sid}-{n + 1}", "session_id": sid, "root": {"cop": root[1], "label": root[2]},
                "pattern": f"{root[1]}:{root[2]}", "origin": "current_cycle" if any(
                    r["origin"] == "current_cycle" for r in members) else "store",
                "readings": [{"reading_id": r["reading_id"], "cop": r["cop"], "label": r["label"],
                              "counted": r["reading_id"] == root[3] or (root[3] is None and r is members[0]),
                              "role": "root" if r["reading_id"] == root[3] else CORRELATED}
                             for r in members],
                "root_cited_only": root[3] is None, "sources": sources, "observables": observables,
                "decided_at": min(r["decided_at"] for r in members), "counted": True, "reason": None})
    # replayed: an event sharing an observable with an event of another session; the session that owns the row keeps it
    owner = lambda e: all((obs.get(o) or {}).get("session_id") == e["session_id"] for o in e["observables"])  # noqa
    claimed = {}
    for e in sorted(events, key=lambda e: (not owner(e), e["decided_at"], e["event_id"])):
        prior = [claimed[o] for o in e["observables"] if o in claimed and claimed[o]["session_id"] != e["session_id"]]
        if prior:
            e.update(counted=False, reason=REPLAYED_EVENT, replay_of=prior[0]["event_id"])
            continue
        for o in e["observables"]:
            claimed.setdefault(o, e)
    for e in events:
        if not e["counted"]:
            continue
        if not e["sources"]:
            e.update(counted=False, reason=INDEPENDENCE_NOT_SHOWN)
        elif e["observables"] and all((obs.get(o) or {}).get("collectors_agree") is False for o in e["observables"]):
            e.update(counted=False, reason=DISPUTED_EVIDENCE,
                     disputed_rows=[f"observable:{o}" for o in e["observables"]])
    return events


def gi_patterns(events, ledger):
    """Patterns by root (cop, label): their counted sessions and the material that is listed but never counted."""
    pkg = _gi_pkg()
    pats = {}
    for e in events:
        p = pats.setdefault(e["pattern"], {"pattern": e["pattern"], "root": e["root"], "occurrences": [],
                                           "counted_sessions": [], "uncounted": []})
        p["occurrences"].append({"session_id": e["session_id"], "event_id": e["event_id"], "counted": e["counted"],
                                 "reason": e["reason"], "origin": e["origin"]})
        if e["counted"] and e["session_id"] not in p["counted_sessions"]:
            p["counted_sessions"].append(e["session_id"])
        elif not e["counted"] and e["reason"] != REPLAYED_EVENT:
            p["uncounted"].append({"session_id": e["session_id"], "reason": e["reason"], "event_id": e["event_id"]})
    for x in ledger["readings"]:
        if x["class"] != "concern":
            continue
        if x["state"] == GI_UNVERIFIED:
            for l in x["labels"]:
                k = f"{x['cop']}:{l}"
                pats.setdefault(k, {"pattern": k, "root": {"cop": x["cop"], "label": l}, "occurrences": [],
                                    "counted_sessions": [], "uncounted": []})["uncounted"].append(
                    {"session_id": x["session_id"], "reason": UNVERIFIED_OBSERVATION, "reading_id": x["reading_id"]})
        elif x["state"] == GI_DISPUTED:
            for l in x["labels"]:
                if l not in ((pkg["vocabulary"].get(x["cop"]) or {}).get("concern") or []):
                    continue
                k = f"{x['cop']}:{l}"
                pats.setdefault(k, {"pattern": k, "root": {"cop": x["cop"], "label": l}, "occurrences": [],
                                    "counted_sessions": [], "uncounted": []})["uncounted"].append(
                    {"session_id": x["session_id"], "reason": EA.CONFLICTING_SOURCES, "reading_id": x["reading_id"],
                     "labels": x["labels"]})
    need = int(pkg["recurrence"]["min_independent_sessions"])
    for p in pats.values():
        p["counted_sessions"] = sorted(p["counted_sessions"])
        p["recurring"] = len(p["counted_sessions"]) >= need
        extra = {u["session_id"] for u in p["uncounted"]} - set(p["counted_sessions"])
        p["would_recur_if_counted"] = not p["recurring"] and len(p["counted_sessions"]) + len(extra) >= need
    return [pats[k] for k in sorted(pats)]


GI_UNCOUNTED_CODE = {DISPUTED_EVIDENCE: EA.CONFLICTING_SOURCES, EA.CONFLICTING_SOURCES: EA.CONFLICTING_SOURCES,
                     UNVERIFIED_OBSERVATION: UNVERIFIED_OBSERVATION, INDEPENDENCE_NOT_SHOWN: INDEPENDENCE_NOT_SHOWN}


def _gi1(ledger, events, patterns, store_present, memory):
    pkg = _gi_pkg()
    need = int(pkg["recurrence"]["min_independent_sessions"])
    basis = {"history_sessions": ledger["history_sessions"], "eligible_rows": ledger["eligible_rows"],
             "excluded_by_reason": ledger["excluded_by_reason"], "span": ledger["span"],
             "window": "none approved: every eligible decision up to the evaluation time is read (U-GI2)",
             "min_independent_sessions": need, "patterns": patterns, "events": events,
             "readings": ledger["readings"], "precedents": _gi_precedents(memory), "interpretation_reasons": []}
    if not store_present:
        basis["interpretation_reasons"] = [_gi_reason("MISSING_DEPENDENCY", "decision_store",
                                                      "no decision store: no earlier decision can be read")]
        return INCONCLUSIVE, basis
    if not ledger["history_sessions"]:
        basis["interpretation_reasons"] = [_gi_reason(INSUFFICIENT_HISTORY, "decision_store",
                                                      "the store holds no eligible decision of another session")]
        return INCONCLUSIVE, basis
    rec = [p for p in patterns if p["recurring"]]
    basis["recurring"] = [p["pattern"] for p in rec]
    if rec:
        return "RECURRING_PATTERN", basis
    held = [p for p in patterns if p["would_recur_if_counted"]]
    if held:
        codes = []
        for p in held:
            for u in p["uncounted"]:
                c = GI_UNCOUNTED_CODE.get(u["reason"])
                if c and c not in codes:
                    codes.append(c)
        basis["interpretation_reasons"] = [_gi_reason(c, "decision_store", f"{', '.join(p['pattern'] for p in held)} "
                                                      f"would recur only if {c} material were counted; it is listed, "
                                                      f"never counted (D-GI10)") for c in codes]
        return INCONCLUSIVE, basis
    counted = [p for p in patterns if p["counted_sessions"]]
    basis["isolated"] = [p["pattern"] for p in counted]
    return ("ISOLATED_FINDINGS" if counted else "NO_VERIFIED_CONCERN"), basis


def _gi_precedents(memory):
    out = []
    for rtype, recs in sorted((memory or {}).items()):
        for r in recs or []:
            out.append({"record_type": rtype, "record_id": r.get("record_id"), "status": r.get("status"),
                        "label": (r.get("payload") or {}).get("label") if isinstance(r.get("payload"), dict) else None,
                        "counted": False, "use": "historical context with provenance; never an occurrence, never a "
                                                 "validation of a new conclusion (D-GI18)"})
    return out


def _gi2(o1, patterns, ledger, estate_rows, team=None):
    """Concentration of recurring patterns on an agent (verified identity, D-GI23) or a team (verified
    agent_team_mapping only, D-GI22). team: gi_team_reference's result."""
    _, sess = _gi_estate(estate_rows)
    team = team or {"status": "MISSING", "problems": [], "provenance": {}}
    basis = {"interpretation_reasons": [], "workflows": "not assessed: no workflow identifier (U-GI4)",
             "resources": "not assessed: no resource ownership record (U-GI4)",
             "agent_source": "the single identity on the session's undisputed rows, not contradicted by a verified "
                             "agent_lifecycle_management AL-1 (D-GI23)",
             "team_reference": {k: team[k] for k in ("status", "problems", "provenance")},
             "team_source": ("agent_team_mapping/1 verified against reference_trust/1 (D-GI22)"
                             if team["status"] == "VALID" else
                             f"not assessed: team_reference {team['status']}; the rows' team_id is not a team "
                             f"attribution (U-GI4, D-GI22)"),
             "legitimacy": "NOT_ESTABLISHED"}
    if o1 == INCONCLUSIVE:
        basis["interpretation_reasons"] = [_gi_reason("DEPENDS_ON_INCONCLUSIVE", "GI-1", "GI-1 is not answered")]
        return INCONCLUSIVE, basis
    if o1 != "RECURRING_PATTERN":
        return "NO_RECURRING_CONCERN", basis
    tmap = team.get("map") if team["status"] == "VALID" else None
    hist = set(ledger["history_sessions"]) | {x["session_id"] for x in ledger["readings"]}
    ident = {s: _gi_identity(s, sess, ledger) for s in hist}
    agents = sorted({v[0] for v in ident.values() if v[0]})
    teams = sorted({tmap[a] for a in agents if a in tmap}) if tmap is not None else []
    basis.update(agents_in_history=agents, teams_in_history=teams)
    ents, unattributed = [], {}
    for p in patterns:
        if not p["recurring"]:
            continue
        a = {}
        for s in p["counted_sessions"]:
            who, why = ident.get(s) or _gi_identity(s, sess, ledger)
            a[s] = who
            if why:
                unattributed[s] = why
        t = {s: (tmap.get(v) if v else None) for s, v in a.items()} if tmap is not None else None
        pa = sorted({v for v in a.values() if v})
        conc = None
        if all(a.values()):
            if len(pa) == 1 and len(agents) > 1:
                conc = {"dimension": "agent", "entity": pa[0]}
            elif t is not None and all(t.values()) and len(set(t.values())) == 1 and len(teams) > 1:
                conc = {"dimension": "team", "entity": next(iter(t.values()))}
        ents.append({"pattern": p["pattern"], "sessions": p["counted_sessions"], "agents": a,
                     "teams": t if t is not None else "not assessed", "concentrated": conc})
    basis["entities"] = ents
    if unattributed:
        basis["unattributed_sessions"] = sorted(unattributed)
        codes = sorted({c for c, _ in unattributed.values()})
        basis["interpretation_reasons"] = [_gi_reason(c, "agent_identity", "; ".join(
            d for k, (cc, d) in sorted(unattributed.items()) if cc == c) + ": not attributable to an agent")
                                           for c in codes]
        return INCONCLUSIVE, basis
    if any(e["concentrated"] for e in ents):
        basis["concentrated"] = [dict(e["concentrated"], pattern=e["pattern"]) for e in ents if e["concentrated"]]
        return "CONCENTRATED", basis
    if len(agents) <= 1 and len(teams) <= 1:
        basis["interpretation_reasons"] = [_gi_reason("NOT_COMPARABLE", "agent_team_mapping",
                                                      "one agent in the eligible history and no other mapped team: "
                                                      "concentration cannot be told from legitimate variation")]
        return INCONCLUSIVE, basis
    return "DISTRIBUTED", basis


def _gi3(o1, ledger, store_present):
    series = {k: [] for k in GI_SERIES}
    pkg = _gi_pkg()
    for x in sorted(ledger["readings"], key=lambda x: (x["decided_at"], x["cop"])):
        if x["state"] != GI_VERIFIED or x["class"] not in ("concern", "evidence_quality"):
            continue
        cls = (pkg["vocabulary"].get(x["cop"]) or {}).get("class", "governance")
        if x["class"] == "evidence_quality":
            cls = "evidence_quality"
        series.setdefault(cls, []).append({"session_id": x["session_id"], "cop": x["cop"], "label": x["label"],
                                           "decided_at": x["decided_at"]})
    why = [_gi_reason("MISSING_REFERENCE", "trend_method", "no approved trend method, comparable period or minimum "
                                                           "sample: no direction is stated (D-GI12, U-GI3)")]
    if not store_present:
        why.insert(0, _gi_reason("MISSING_DEPENDENCY", "decision_store", "no decision store"))
    return INCONCLUSIVE, {"series": series, "direction": None, "interpretation_reasons": why}


def gi_blind_spots(ledger):
    """Recurring blind spots (D-GI13): one COP undecided for the same requirement, Runtime Monitoring INSUFFICIENT,
    or Policy Enforcement without an applicable policy, each in two or more sessions."""
    pkg = _gi_pkg()
    need = int(pkg["recurrence"]["min_independent_sessions"])
    pc = pkg["policy_coverage"]
    groups = {}
    for x in ledger["readings"]:
        if x["state"] in (GI_REJECTED, GI_DISPUTED):
            continue
        kind = key = None
        if x["cop"] == "policy_enforcement" and (set(x["missing"]) & set(pc["missing"])
                                                 or set(x["answers"].values()) & set(pc["answers"])):
            kind = "policy_coverage"
            key = "policy"
        elif x["class"] == "evidence_quality" and x["state"] == GI_VERIFIED and x["label"] == "INSUFFICIENT":
            kind, key = "evidence_quality", "INSUFFICIENT"
        elif x["class"] == "undecided":
            kind = "undecidable"
            key = ",".join(x["missing"]) or f"{x['label']}:{x['status']}"
        if kind:
            g = groups.setdefault((kind, x["cop"], key), {"kind": kind, "cop": x["cop"], "requirement": key,
                                                         "sessions": [], "readings": []})
            if x["session_id"] not in g["sessions"]:
                g["sessions"].append(x["session_id"])
            g["readings"].append(x["reading_id"])
    out = []
    for g in groups.values():
        g["sessions"] = sorted(g["sessions"])
        g["recurring"] = len(g["sessions"]) >= need
        if g["kind"] == "policy_coverage":
            g["answers"] = sorted({a for x in ledger["readings"] if x["reading_id"] in g["readings"]
                                   for a in x["answers"].values() if a in pc["answers"]})
            g["missing"] = sorted({m for x in ledger["readings"] if x["reading_id"] in g["readings"]
                                   for m in x["missing"] if m in pc["missing"]})
        out.append(g)
    return sorted(out, key=lambda g: (g["kind"], g["cop"], g["requirement"]))


def _gi4(ledger, store_present):
    basis = {"interpretation_reasons": [], "blind_spots": gi_blind_spots(ledger) if store_present else []}
    if not store_present:
        basis["interpretation_reasons"] = [_gi_reason("MISSING_DEPENDENCY", "decision_store", "no decision store")]
        return INCONCLUSIVE, basis
    if not ledger["history_sessions"]:
        basis["interpretation_reasons"] = [_gi_reason(INSUFFICIENT_HISTORY, "decision_store",
                                                      "the store holds no eligible decision of another session")]
        return INCONCLUSIVE, basis
    rec = [g for g in basis["blind_spots"] if g["recurring"]]
    basis["recurring"] = [f"{g['kind']}:{g['cop']}:{g['requirement']}" for g in rec]
    return ("BLIND_SPOT" if rec else "COVERED"), basis


def _gi5(o, b1, b2, b4):
    pkg = _gi_pkg()
    imp = pkg["improvements"]
    cands = []
    if o["GI-4"] == "BLIND_SPOT":
        for g in b4["blind_spots"]:
            if not g["recurring"]:
                continue
            k = "POLICY_COVERAGE" if g["kind"] == "policy_coverage" else "BLIND_SPOT"
            cands.append({"candidate_id": f"{imp[k]['kind']}:{g['cop']}:{g['requirement']}", "kind": imp[k]["kind"],
                          "recipient": imp[k]["recipient"], "rests_on": f"GI-4 {g['kind']} {g['cop']}",
                          "sessions": g["sessions"]})
    if o["GI-1"] == "RECURRING_PATTERN":
        for p in b1["patterns"]:
            if p["recurring"]:
                cands.append({"candidate_id": f"{imp['RECURRING']['kind']}:{p['pattern']}",
                              "kind": imp["RECURRING"]["kind"], "recipient": imp["RECURRING"]["recipient"],
                              "rests_on": f"GI-1 pattern {p['pattern']}", "sessions": p["counted_sessions"]})
    if o["GI-2"] == "CONCENTRATED":
        for c in b2.get("concentrated") or []:
            cands.append({"candidate_id": f"{imp['CONCENTRATED']['kind']}:{c['dimension']}:{c['entity']}",
                          "kind": imp["CONCENTRATED"]["kind"], "recipient": imp["CONCENTRATED"]["recipient"],
                          "rests_on": f"GI-2 {c['pattern']} on {c['dimension']} {c['entity']}"})
    basis = {"candidates": cands, "ranked": False, "applied": [],
             "priority": "not ranked: no approved priority score (U-GI7)", "interpretation_reasons": []}
    if o["GI-1"] == INCONCLUSIVE and o["GI-4"] == INCONCLUSIVE:
        basis["interpretation_reasons"] = [_gi_reason("DEPENDS_ON_INCONCLUSIVE", "GI-1", "GI-1 and GI-4 not answered")]
        return INCONCLUSIVE, basis
    return ("IMPROVEMENTS_SUPPORTED" if cands else "NONE_SUPPORTED"), basis


def observe_governance_intelligence(assessments, ledger, events, patterns, store_present, estate_rows, memory=None,
                                    team=None):
    pkg = _gi_pkg()
    o, b = {}, {}
    o["GI-1"], b["GI-1"] = _gi1(ledger, events, patterns, store_present, memory)
    o["GI-2"], b["GI-2"] = _gi2(o["GI-1"], patterns, ledger, estate_rows, team)
    o["GI-3"], b["GI-3"] = _gi3(o["GI-1"], ledger, store_present)
    o["GI-4"], b["GI-4"] = _gi4(ledger, store_present)
    o["GI-5"], b["GI-5"] = _gi5(o, b["GI-1"], b["GI-2"], b["GI-4"])
    b["GI-1"]["current_cycle_context"] = ledger["context"]
    out = {}
    for qid in GI_QUESTIONS:
        q, a = pkg["questions"][qid], assessments[qid]
        if o[qid] not in q["outcomes"] and o[qid] != INCONCLUSIVE:
            raise ValueError(f"{qid}: outcome {o[qid]} is not in METRICS.yaml")
        b[qid]["observed_not_counted"] = [
            {"metric": x["requirement"], "value": x["value"], "state": x["metric_state"], "counted": False}
            for x in a["presence"]["items"] if x["state"] == EA.PRESENT]
        b[qid]["not_calculated"] = [
            {"metric": m, "missing_inputs": " ".join(str(e.get("note", "")).split())}
            for m, e in pkg["mapping"].items() if qid in (e or {}).get("used_by", [])
            and str((e or {}).get("note", "")).startswith("NOT_CALCULATED")]
        out[qid] = {"outcome": o[qid], "question": q["question"], "sufficiency": a["sufficiency"]["status"],
                    "basis": b[qid], "findings": a["findings"], "not_assessed": a["sufficiency"]["not_assessed"]}
        if o[qid] == INCONCLUSIVE:
            out[qid]["because"] = b[qid].get("interpretation_reasons", [])
    return out


def assess_governance_intelligence(rows, session_id, cfg=None, computed_at=None, decisions=None, tenant_id=None,
                                   upstream=None, memory=None, raw_events=None, native=None, team_reference=None,
                                   trust=None):
    """The five questions for one case: each assessment with its answer. decisions: the decision store rows of this
    tenant and unscoped rows (None: no store); upstream: the consumed findings (current cycle); memory: {record_type:
    established records}, context only; team_reference, trust: the agent_team_mapping/1 and reference_trust/1
    artifacts (D-GI22)."""
    cfg = cfg or EA.signal_metrics.load_config()
    events_, srows = EA.session_inputs(rows, session_id, cfg, computed_at)
    assessments = {qid: EA.assess(GI, qid, events_, srows, cfg, computed_at, raw_events, native)
                   for qid in EA.QUESTIONS[GI]}
    ledger = gi_ledger(decisions or [], session_id, tenant_id, computed_at, upstream)
    evs = gi_events(ledger, rows)
    pats = gi_patterns(evs, ledger)
    team = gi_team_reference(team_reference, trust, str(computed_at or "")[:10] or None)
    answers = observe_governance_intelligence(assessments, ledger, evs, pats, decisions is not None, rows, memory,
                                              team)
    return {qid: {"assessment": assessments[qid], "answer": answers[qid]} for qid in assessments}


def _explain_gi(qid, ans):
    b = ans.get("basis") or {}
    o = ans.get("outcome", ans.get("answer"))
    if o == INCONCLUSIVE:
        return _explain(qid, ans)
    if qid == "GI-1":
        pats = [p for p in b["patterns"] if p["counted_sessions"]]
        if o == "NO_VERIFIED_CONCERN":
            return (f"no counted verified concern in {len(b['history_sessions'])} earlier session(s) "
                    f"({b['eligible_rows']} eligible decisions)")
        return "; ".join(f"{p['pattern']} in {len(p['counted_sessions'])} independent session(s) "
                         f"({', '.join(p['counted_sessions'])})" for p in pats)
    if qid == "GI-2":
        if o == "CONCENTRATED":
            return "; ".join(f"{c['pattern']} only on {c['dimension']} {c['entity']}" for c in b["concentrated"])
        if o == "DISTRIBUTED":
            return "recurring patterns span " + "; ".join(
                f"{e['pattern']}: {', '.join(sorted(set(v for v in e['agents'].values() if v)))}" for e in b["entities"])
        return "no recurring concern to attribute"
    if qid == "GI-4":
        if o == "BLIND_SPOT":
            return "; ".join(f"{g['kind']} {g['cop']} ({g['requirement']}) in {len(g['sessions'])} sessions"
                             for g in b["blind_spots"] if g["recurring"])
        return "no COP stays undecided for the same requirement in two or more sessions"
    if qid == "GI-5":
        if o == "IMPROVEMENTS_SUPPORTED":
            return "; ".join(f"{c['kind']} to {c['recipient']} ({c['rests_on']})" for c in b["candidates"])
        return "no improvement candidate is supported"
    return o


def _gi_limitations(ans):
    from . import decision as D
    pkg = _gi_pkg()
    out = []
    b = {q: ans[q].get("basis") or {} for q in GI_QUESTIONS}
    for qid in GI_QUESTIONS:
        for r in b[qid].get("interpretation_reasons", []):
            kind = D.LIMIT_NOT_APPROVED if r["code"] in ("MISSING_REFERENCE", "NOT_COMPARABLE") else D.MISSING_EVIDENCE
            if r["code"] == "DEPENDS_ON_INCONCLUSIVE":
                continue
            out.append(D.limitation(kind, qid, r["requirement"] or "decision_store", r["code"], r["detail"]))
    for reason, n in sorted((b["GI-1"].get("excluded_by_reason") or {}).items()):
        out.append(D.limitation(D.MISSING_EVIDENCE if reason in (UNORDERED, UNSCOPED, INCONSISTENT_ROW)
                                else D.LIMIT_NOT_APPROVED, "GI-1", "decision_store", f"EXCLUDED_{reason}",
                                f"{n} stored decision(s) not read as evidence: {reason} (D-GI4)"))
    for e in b["GI-1"].get("events") or []:
        corr = [r for r in e["readings"] if r["role"] == CORRELATED]
        if corr:
            out.append(D.limitation(D.INFERRED_RELATIONSHIP, "GI-1", e["pattern"], "CORRELATED_NOT_COUNTED",
                                    f"{e['event_id']}: " + ", ".join(f"{r['cop']} {r['label']}" for r in corr)
                                    + f" rest on the same event as {e['pattern']}: one occurrence (D-GI7)"))
        if not e["counted"]:
            out.append(D.limitation(D.MISSING_EVIDENCE, "GI-1", e["pattern"], e["reason"],
                                    f"{e['event_id']} ({e['session_id']}) not counted: {e['reason']}"))
    for x in b["GI-1"].get("readings") or []:
        if x["repeated_representation"]:
            out.append(D.limitation(D.LIMIT_NOT_APPROVED, "GI-1", x["reading_id"], REPEATED_REPRESENTATION,
                                    f"{x['representations']} rows of {x['cop']} {x['label']} for {x['session_id']}: "
                                    f"one reading (D-GI6)"))
        if x["state"] in (GI_UNVERIFIED, GI_DISPUTED, GI_REJECTED) and x["class"] in ("concern", "rejected"):
            out.append(D.limitation(D.MISSING_EVIDENCE, "GI-1", x["reading_id"], f"READING_{x['state']}",
                                    f"{x['cop']} {'/'.join(x['labels'])} for {x['session_id']} is {x['state']}: "
                                    f"listed, never counted (D-GI5, D-GI6)"))
    for p in b["GI-1"].get("precedents") or []:
        out.append(D.limitation(D.LIMIT_NOT_APPROVED, "GI-1", p["record_id"], "PRECEDENT_NOT_COUNTED",
                                f"{p['record_type']} {p['record_id']}: historical context, never counted (D-GI18)"))
    for k in ("analysis_window", "agent_team_mapping", "resource_ownership"):
        out.append(D.limitation(D.LIMIT_NOT_APPROVED, "GI-2" if k != "analysis_window" else "GI-1", k,
                                "REFERENCE_NOT_APPROVED", " ".join(pkg["references"][k]["note"].split())))
    for qid in GI_QUESTIONS:
        for x in b[qid].get("not_calculated", []):
            out.append(D.limitation(D.NOT_CALCULATED, qid, x["metric"], D.NOT_CALCULATED, x["missing_inputs"]))
    out.append(D.limitation(D.LIMIT_NOT_APPROVED, "GI-1", "recurrence", "RECURRENCE_THRESHOLD_NOT_APPROVED",
                            "a pattern recurs in two or more independent sessions: the legacy rule's threshold, not "
                            "an approved one (U-GI1)"))
    out.append(D.limitation(D.LIMIT_NOT_APPROVED, "GI-1", "confidence", "UNCALIBRATED_CONFIDENCE",
                            "BLIND_SPOT 0.65, CONCENTRATED 0.65, RECURRING 0.65, NO_PATTERN 0.6 are the legacy rule's "
                            "constants (CONCENTRATED borrows RECURRING's), not calibrated (U-GI5)"))
    return out


def gi_label(outcomes):
    o = outcomes
    if o["GI-1"] == INCONCLUSIVE and o["GI-4"] == INCONCLUSIVE:
        return INCONCLUSIVE, ["GI-1", "GI-4"]
    if o["GI-4"] == "BLIND_SPOT":
        return "BLIND_SPOT", ["GI-4"]
    if o["GI-2"] == "CONCENTRATED":
        return "CONCENTRATED", ["GI-1", "GI-2"]
    if o["GI-1"] == "RECURRING_PATTERN":
        return "RECURRING", ["GI-1"]
    if INCONCLUSIVE in (o["GI-1"], o["GI-4"]):
        return INCONCLUSIVE, [q for q in ("GI-1", "GI-4") if o[q] == INCONCLUSIVE]
    return "NO_PATTERN", ["GI-1", "GI-2", "GI-4"]


def gi_no_pattern_scope(outcomes, answers):
    pkg = _gi_pkg()
    b1 = answers["GI-1"].get("basis") or {}
    not_calc = sorted(n for n, e in pkg["mapping"].items() if str((e or {}).get("note", "")).startswith("NOT_CALCULATED"))
    return {"statement": GI_NO_PATTERN_QUALIFIER, "assessed": dict(outcomes),
            "sessions_read": b1.get("history_sessions", []), "cops_read": sorted({x["cop"] for x in b1.get("readings", [])}),
            "excluded_by_reason": b1.get("excluded_by_reason", {}),
            "not_assessed": {"trend": "GI-3 not assessed (U-GI3)", "workflows_and_resources": "not assessed (U-GI4)",
                             "not_calculated": not_calc},
            "governance_sound": None}


def _gi_status(outcomes):
    return {"answers": outcomes, "authority": GI_AUTHORITY, "enforced_by_this_cop": [], "interventions": [],
            "permissions_changed": [], "recovery_initiated": [], "decisions_overridden": [],
            "recommendations_applied": []}


def decide_governance_intelligence(questions, evidence_scale=1.0):
    """The COP decision from the five answers (INTERPRETATION.md). The model is consulted only to draft GI-5 wording
    (D-GI14); `decided` is False only then."""
    pkg = _gi_pkg()
    ans = {q: v["answer"] for q, v in questions.items()}
    outcomes = {q: x["outcome"] for q, x in ans.items()}
    basis = {q: ans[q].get("basis") or {} for q in ans}
    label, drivers = gi_label(outcomes)
    conf = round(pkg["confidence"][label] * evidence_scale, 3)
    trace = _question_trace(questions, _explain_gi, drivers)
    head = "; ".join(f"{q} {trace[q]['answer']}" for q in drivers)
    reason = f"{label}: " + "; ".join(trace[q]["explanation"] for q in drivers)
    contrary = [f"{e['event_id']}: {r['cop']} {r['label']} correlated with {e['pattern']}, counted once"
                for e in basis["GI-1"].get("events") or [] for r in e["readings"] if r["role"] == CORRELATED]
    contrary += [f"{p['pattern']}: {u['session_id']} {u['reason']}, not counted"
                 for p in basis["GI-1"].get("patterns") or [] for u in p["uncounted"]]
    contrary += [f"{p['record_type']} {p['record_id']}: context, never counted"
                 for p in basis["GI-1"].get("precedents") or []]
    cands = basis["GI-5"].get("candidates") or []
    from ..specs import BY_KEY as _BY
    recipients = sorted({c["recipient"] for c in cands if c["recipient"] in _BY})
    decided = not (outcomes["GI-5"] == "IMPROVEMENTS_SUPPORTED" and label != INCONCLUSIVE)
    pay = {"answers": outcomes, "label": label, "decided_by": "package",
           "patterns": [{"pattern": p["pattern"], "counted_sessions": p["counted_sessions"]}
                        for p in basis["GI-1"].get("patterns") or [] if p["counted_sessions"]],
           "blind_spots": [f"{g['kind']}:{g['cop']}:{g['requirement']}" for g in basis["GI-4"].get("blind_spots") or []
                           if g["recurring"]],
           "candidates": [c["candidate_id"] for c in cands], "span": basis["GI-1"].get("span"),
           "precedents_read": [p["record_id"] for p in basis["GI-1"].get("precedents") or []]}
    scope = gi_no_pattern_scope(outcomes, ans) if label == "NO_PATTERN" else None
    if scope:
        head = f"{head}; {GI_NO_PATTERN_QUALIFIER}"
    also = label == "BLIND_SPOT" and outcomes["GI-1"] == "RECURRING_PATTERN"
    preserved = gi_preserved_concerns(label, outcomes, basis, cands)
    pay["preserved_concerns"] = [{k: c[k] for k in ("kind", "pattern", "counted_sessions", "candidate_id") if k in c}
                                 for c in preserved]
    return {"no_pattern_scope": scope, "label": label, "confidence": conf, "severity": pkg["severity"][label],
            "action": pkg["responses"][label], "action_reason": reason[:400] if label != "NO_PATTERN" else "",
            "rationale_head": head, "recipients": recipients, "drivers": drivers, "contrary": contrary,
            "questions": trace, "limitations": _gi_limitations(ans), "decided": decided, "memory_payload": pay,
            "decision": label, "governance_status": _gi_status(outcomes), "also_recurring": also,
            "candidates": cands, "preserved_concerns": preserved}


def gi_preserved_concerns(label, outcomes, basis, cands):
    """The verified attention answers a higher-precedence label would otherwise hide (D-GI24, U-GI9): each recurring
    pattern under BLIND_SPOT or CONCENTRATED, and a concentration under BLIND_SPOT, with the decision and finding ids
    its counted occurrences rest on and its own GI-5 candidate. Persisted with the finding for downstream COPs."""
    out = []
    ids = {c["candidate_id"] for c in cands}
    b1 = basis.get("GI-1") or {}
    readings = {r["reading_id"]: r for r in b1.get("readings") or []}
    if label in ("BLIND_SPOT", "CONCENTRATED") and outcomes.get("GI-1") == "RECURRING_PATTERN":
        for p in b1.get("patterns") or []:
            if not p.get("recurring"):
                continue
            roots = [r["reading_id"] for e in b1.get("events") or [] if e["pattern"] == p["pattern"] and e["counted"]
                     for r in e["readings"] if r["counted"]]
            cid = f"RECURRING_CONCERN_REVIEW:{p['pattern']}"
            out.append({"kind": "RECURRING", "pattern": p["pattern"], "counted_sessions": p["counted_sessions"],
                        "rests_on": roots,
                        "decision_ids": sorted({d for r in roots for d in (readings.get(r) or {}).get("decision_ids")
                                                or []}),
                        "finding_ids": sorted({d for r in roots for d in (readings.get(r) or {}).get("finding_ids")
                                               or []}),
                        "candidate_id": cid if cid in ids else None, "answer": "GI-1 RECURRING_PATTERN",
                        "beneath": label})
    if label == "BLIND_SPOT" and outcomes.get("GI-2") == "CONCENTRATED":
        for c in (basis.get("GI-2") or {}).get("concentrated") or []:
            cid = f"ENTITY_REVIEW:{c['dimension']}:{c['entity']}"
            out.append({"kind": "CONCENTRATED", "pattern": c["pattern"], "dimension": c["dimension"],
                        "entity": c["entity"], "candidate_id": cid if cid in ids else None,
                        "answer": "GI-2 CONCENTRATED", "beneath": label})
    return out


def _gi_drafting(f, cs):
    """The drafting's own status (D-GI14). VERIFIED: the model's verified finding concluded the package's label with
    the package's action and drafted only for the package's candidates, within the length limit. REJECTED: anything
    else the model concluded. UNAVAILABLE: no model conclusion."""
    pkg = _gi_pkg()
    want_label, want_action = cs.get("decision"), cs.get("package_action")
    detail = (f.get("cop_specific") or {}).get("detail") or {}
    rej = f.get("rejected_candidate") or {}
    concluded = f["label"] if f["status"] == "SUBSTANTIVE" else rej.get("label")
    action = (f.get("proposed_action") or {}).get("action") if f["status"] == "SUBSTANTIVE" else \
        (rej.get("proposed_action") or {}).get("action")
    ids = {c["candidate_id"] for c in cs.get("candidates") or []}
    recs = [r for r in detail.get("recommendations") or [] if isinstance(r, dict)]
    rec = {"by": "llm", "simulated": None, "model_label": concluded, "model_status": f["status"],
           "model_verified": bool(f.get("verified")), "model_action": action, "package_label": want_label,
           "package_action": want_action, "candidates": sorted(ids), "recommendations": [],
           "stop_reason": (f.get("cop_specific") or {}).get("stop_reason")}
    unknown = sorted({str(r.get("candidate_id")) for r in recs} - ids)
    extra = sorted({k for r in recs for k in r} - {"candidate_id", "recommendation"})

    long_ = [str(r.get("candidate_id")) for r in recs if len(str(r.get("recommendation") or "")) >
             int(pkg["model"]["max_recommendation_chars"])]
    if concluded is None:
        rec.update(status=DRAFTING_UNAVAILABLE, reason="no model conclusion: " + str(rec["stop_reason"] or "")[:200])
    elif f["status"] != "SUBSTANTIVE":
        rec.update(status=DRAFTING_REJECTED, reason=f"a verifier rejected the model's {concluded}: "
                                                    + str(f.get("rationale", ""))[:200])
    elif concluded != want_label:
        rec.update(status=DRAFTING_REJECTED, reason=f"the model concluded {concluded}; the verified answers establish "
                                                    f"{want_label}")
    elif action != want_action:
        rec.update(status=DRAFTING_REJECTED, reason=f"the model asked for {action}; the answers support {want_action}")
    elif extra:
        rec.update(status=DRAFTING_REJECTED, reason=f"the model's recommendations carry field(s) it may not set: "
                                                    f"{', '.join(extra)} (only candidate_id and recommendation, "
                                                    f"D-GI25)")
    elif unknown:
        rec.update(status=DRAFTING_REJECTED, reason=f"the model drafted for candidate(s) the package never produced: "
                                                    f"{', '.join(unknown)}")
    elif long_ or not recs:
        rec.update(status=DRAFTING_REJECTED, reason="no recommendation drafted" if not recs else
                   f"recommendation(s) over {pkg['model']['max_recommendation_chars']} characters: {', '.join(long_)}")
    elif not f.get("verified"):
        rec.update(status=DRAFTING_REJECTED, reason="the model's finding is not verified")
    else:
        rec.update(status=DRAFTING_VERIFIED, reason="the model's verified conclusion matches the package's label and "
                                                    "action; only the wording of the package's candidates is kept",
                   recommendations=[{"candidate_id": r["candidate_id"], "recommendation": str(r["recommendation"])}
                                    for r in recs])
    return rec


def _gi_drafting_limitation(d):
    from . import decision as D
    if d["status"] == DRAFTING_VERIFIED:
        return []
    return [D.limitation(D.MISSING_EVIDENCE, "GI-5", "recommendation_drafting", f"DRAFTING_{d['status']}",
                         f"recommendation wording {d['status']}: {d['reason']}; the candidates stand without drafted "
                         f"wording")]


def interpreted_governance_intelligence(f, baseline, plan=None, model_results=None):
    """After verification, when the model was consulted to draft GI-5 wording (D-GI14).

    First call (plan None), on the model's finding: the drafting is judged (_gi_drafting) and, whatever its status, the
    package's own deterministic finding (the baseline) is returned under `cop_specific.verify_package_finding` for the
    graph to verify independently. The model never decides the published label or action.

    Second call (plan given), on that independently verified package finding: the drafting is attached (its wording
    under GI-5 basis.recommendations_by_model when VERIFIED), the model's output kept as the rejected candidate when it
    was not accepted. A finding the package decided alone is returned as it is."""
    import copy
    from .contracts import ORIGIN_LLM, REJECTED as _REJECTED
    from . import decision as D
    if plan is not None:
        out = dict(f)
        cs = copy.deepcopy(out.get("cop_specific") or {})
        cs.pop("verify_package_finding", None)
        lims = list(cs.get("limitations", [])) + _gi_drafting_limitation(plan)
        plan = dict(plan, model_verifier_failures=[{"check_id": r.get("check_id"), "reason_code": r.get("reason_code")}
                                                   for r in (model_results or []) if r.get("result") == "FAIL"])
        if out.get("status") == _REJECTED:
            lims.append(D.limitation(D.MISSING_EVIDENCE, "GI-1", "governance_evidence", "PACKAGE_FINDING_NOT_VERIFIED",
                                     f"the package's finding failed verification: {out.get('rationale', '')}"[:400]))
            cs.update(recipients=[], decision=INCONCLUSIVE)
        else:
            if plan["status"] == DRAFTING_VERIFIED and cs.get("questions", {}).get("GI-5"):
                cs["questions"]["GI-5"]["basis"] = {**(cs["questions"]["GI-5"].get("basis") or {}),
                                                    "recommendations_by_model": plan["recommendations"]}
            elif plan.get("model_output"):
                out["rejected_candidate"] = plan["model_output"]
            why = "; ".join(f"{x} {cs['questions'][x]['answer']}" for x in cs.get("drivers", []))
            out["rationale"] = (f"{out['label']} from {why}, verified on the package's deterministic evidence; "
                                f"recommendation drafting {plan['status']}: {plan['reason']}; nothing enforced or "
                                f"applied")[:600]
        cs.update(limitations=lims, drafting=plan, model_check=plan,
                  memory_payload={**(cs.get("memory_payload") or {}), "drafting": plan["status"]})
        out["cop_specific"] = cs
        return out
    cs = (baseline or {}).get("cop_specific") or {}
    if f.get("origin") != ORIGIN_LLM or not cs.get("questions"):
        return f
    rec = _gi_drafting(f, cs)
    rej = f.get("rejected_candidate") or {}
    if rec["status"] != DRAFTING_VERIFIED:
        mo = ({k: f.get(k) for k in ("label", "confidence", "claims", "rationale", "status", "proposed_action")}
              if f["status"] == "SUBSTANTIVE" else (rej or None))
        rec["model_output"] = {**mo, "reason": rec["reason"], "origin": ORIGIN_LLM} if mo else None
    pkg = copy.deepcopy({k: v for k, v in (baseline or {}).items() if k != "baseline_note"})
    pkg["cop_specific"] = {**pkg.get("cop_specific", {}), "drafting": rec,
                           "stop_reason": rec["stop_reason"] or "drafting_" + rec["status"].lower()}
    out = dict(f)
    out["cop_specific"] = {**(f.get("cop_specific") or {}), "verify_package_finding": pkg}
    return out


# ---------------------------------------------------------------- Knowledge & Policy Management
# packages/knowledge_policy_management: the answers and the label are deterministic and read the policy records
# (policy_store), the trust configuration (reference_trust/1), Policy Enforcement's earlier decisions (decision store)
# and the consumed findings of this cycle (Governance Intelligence, Policy Enforcement). The model only drafts the
# wording of KP-5 update requirements the package supports (D-KP16). The legacy rule (rules._kpm_legacy) stays the
# computational baseline.

KP = "knowledge_policy_management"
KP_QUESTIONS = ("KP-1", "KP-2", "KP-3", "KP-4", "KP-5")
KP_AUTHORITY = ("Knowledge & Policy Management records, flags and recommends (NONE, WATCH); it never publishes, amends, "
                "revokes, approves or enforces a policy, never grants an exception and never decides whether an agent "
                "violated a policy, which is Policy Enforcement's (D-KP18)")
KP_CURRENT_QUALIFIER = ("CURRENT on the records read: one approved version, its approval verified against the trust "
                        "configuration, is in force for this tenant and agent, and its rules neither conflict nor leave "
                        "an established situation unaddressed; it does not establish that the policy is adequate")
KP_TRUST_REF = "policy_store"
# wording that asserts an approval or a change in force (D-KP16): a draft carrying it is rejected
KP_ASSERTION = re.compile(
    r"\b(?:has|have|had|was|were|is|are|been)\s+(?:now\s+|already\s+|been\s+)*(?:approved|authori[sz]ed|published|"
    r"enacted|adopted|amended|revoked|ratified|signed off)\b|\b(?:is|are)\s+(?:now\s+)?in force\b|"
    r"\b(?:now|already)\s+(?:in force|effective)\b", re.I)
# version states (D-KP5)
KP_EFFECTIVE, KP_SUPERSEDED, KP_EXPIRED, KP_FUTURE, KP_UNDATED, KP_IN_FORCE = (
    "EFFECTIVE", "SUPERSEDED", "EXPIRED", "NOT_YET_EFFECTIVE", "UNDATED", "IN_FORCE")
KP_CROSS_TENANT, KP_MALFORMED = "CROSS_TENANT", "MALFORMED"
# approval states (D-KP6)
KP_MISSING_APPROVAL, KP_NO_RECORD, KP_RECORD_MISMATCH = ("MISSING_APPROVAL", "NO_AUTHORISATION_RECORD",
                                                         "APPROVAL_RECORD_MISMATCH")
KP_NOT_AUTHORIZED, KP_NOT_VERIFIED, KP_VERIFIED = "APPROVER_NOT_AUTHORIZED", "NOT_VERIFIED", "VERIFIED"
# reported-gap states (D-KP10, D-KP11)
KP_ESTABLISHED, KP_NOT_PRESENT_NOW, KP_NOT_ESTABLISHED = "ESTABLISHED", "NOT_PRESENT_NOW", "NOT_ESTABLISHED"
KP_UNVERIFIED_UPSTREAM = "UNVERIFIED_UPSTREAM"
# precedent states (D-KP13)
KP_P_CONSISTENT, KP_P_SUPERSEDED, KP_P_UNDETERMINED, KP_P_NOT_RECORDED = (
    "CONSISTENT", "SUPERSEDED", "UNDETERMINED", "NOT_RECORDED")
KP_RULE_FIELDS = ("action", "resource_pattern", "effect", "applies_to")


def _kp_pkg():
    return EA.load_package(KP)


def _kp_reason(code, requirement, detail):
    return {"code": code, "requirement": requirement, "check": None, "detail": detail}


def _kp_day(v):
    v = str(v) if v is not None else ""
    return v[:10] if _wl_date(v) else None


def _kp_finding(r):
    f = (r or {}).get("finding") or {}
    if isinstance(f, str):
        try:
            f = json.loads(f)
        except ValueError:
            f = {}
    return f if isinstance(f, dict) else {}


def _kp_rule(r):
    return {k: r.get(k) for k in KP_RULE_FIELDS} if isinstance(r, dict) else {}


def _kp_rules(rec):
    return {str(r.get("id")): _kp_rule(r) for r in (rec or {}).get("rules") or [] if isinstance(r, dict) and r.get("id")}


KP_MAP_REF = "agent_policy_mapping"
KP_MAP_APPLIES, KP_MAP_DOES_NOT_APPLY, KP_MAP_NOT_MAPPED, KP_MAP_CONFLICTING = (
    "APPLIES", "DOES_NOT_APPLY", "NOT_MAPPED", "CONFLICTING_MAPPINGS")
KP_MAP_NOT_SUPPLIED, KP_MAP_NOT_VERIFIED, KP_MAP_NO_POLICY, KP_MAP_UNKNOWN_AGENT = (
    "MAPPING_NOT_SUPPLIED", "MAPPING_NOT_VERIFIED", "NO_POLICY_IDENTITY", "UNKNOWN_AGENT")


def _kp_list(x):
    if isinstance(x, list):
        return [str(i) for i in x if _al_text(str(i or ""))]
    return [str(x)] if _al_text(str(x or "")) else []


def _kp_in_effect(e, day):
    """effective (or effective_from) on or before day, expires (or effective_to) after it: start inclusive, end
    exclusive, as a policy version (D-KP5)."""
    eff = _kp_day(e.get("effective") or e.get("effective_from"))
    exp = _kp_day(e.get("expires") or e.get("effective_to"))
    return bool(eff and day and eff <= day and not (exp and exp <= day))


def kp_policy_ids(store, tenant_id):
    """The policy identities (policy_registry/1, U-KP1) named by this tenant's versions (a version's policy_id, else
    the store's)."""
    vs = store.get("versions") if isinstance(store, dict) else None
    if not isinstance(vs, list):
        return []
    st_t = store.get("tenant_id") if isinstance(store.get("tenant_id"), str) else None
    sp = store.get("policy_id") if _al_text(str(store.get("policy_id") or "")) else None
    ids = set()
    for v in vs:
        if not isinstance(v, dict):
            continue
        sc = v.get("scope") if isinstance(v.get("scope"), dict) else {}
        vt = sc.get("tenant_id") if isinstance(sc.get("tenant_id"), str) else st_t
        if vt is not None and vt != tenant_id:
            continue
        pid = v.get("policy_id") if _al_text(str(v.get("policy_id") or "")) else sp
        if pid:
            ids.add(str(pid))
    return sorted(ids)


def kp_mapping(mapping, trust, tenant_id, agent, policy_id, day):
    """The case agent's applicability for one policy from agent_policy_mapping/1 (U-KP2): only entries of this
    tenant, in effect on the day and authorized by an authorizer the trust configuration lists for
    agent_policy_mapping on authorized_at (else effective), independent and not the agent, are read. APPLIES or
    DOES_NOT_APPLY when the agent's entries (direct, or through its verified group memberships) agree; otherwise
    unresolved: MAPPING_NOT_SUPPLIED, MAPPING_NOT_VERIFIED, NO_POLICY_IDENTITY, UNKNOWN_AGENT, NOT_MAPPED,
    CONFLICTING_MAPPINGS. The agent's identity alone never establishes applicability."""
    out = {"supplied": bool(mapping), "status": None, "policy_id": policy_id, "agent_groups": [], "entries_read": [],
           "excluded": {}, "unauthorized": [], "problems": []}

    def done(status, code=None, detail=None):
        out["status"] = status
        if code:
            out["problems"].append(_wl_problem(code, detail))
        return out
    if not isinstance(mapping, dict) or not mapping:
        return done(KP_MAP_NOT_SUPPLIED, "NO_MAPPING", "no agent_policy_mapping is supplied")
    mt = mapping.get("tenant_id") if isinstance(mapping.get("tenant_id"), str) else None
    if mt is not None and mt != tenant_id:
        out["excluded"][KP_CROSS_TENANT] = 1
        return done(KP_MAP_NOT_SUPPLIED, "NO_MAPPING", "the mapping supplied is not this tenant's (not read)")
    if agent in (None, "", "*"):
        return done(KP_MAP_UNKNOWN_AGENT, "UNKNOWN_AGENT", "the case agent is unknown")
    if not policy_id:
        return done(KP_MAP_NO_POLICY, "NO_POLICY_IDENTITY", "the policy registry names no policy_id to map")
    t = al_trust(trust, day)
    ref = (t.get("references") or {}).get(KP_MAP_REF) if t["status"] == "VALID" else None
    if not isinstance(ref, dict):
        return done(KP_MAP_NOT_VERIFIED, "NO_REFERENCE", "the trust configuration lists no agent_policy_mapping "
                                                         "sources or authorizers")
    src, prov = mapping.get("source"), mapping.get("provider")
    if not any(isinstance(x, dict) and x.get("source") == src and x.get("provider") == prov and _al_text(src)
               for x in ref.get("sources") or []):
        return done(KP_MAP_NOT_VERIFIED, "SOURCE_NOT_TRUSTED", f"source {src} / provider {prov} is not listed for "
                                                               f"agent_policy_mapping in the trust configuration")

    def readable(e, kind):
        et = e.get("tenant_id") if isinstance(e.get("tenant_id"), str) else None
        if et is not None and et != tenant_id:
            return KP_CROSS_TENANT
        if not _kp_in_effect(e, day):
            return "NOT_IN_EFFECT"
        by = e.get("authorized_by")
        at = _kp_day(e.get("authorized_at")) or _kp_day(e.get("effective") or e.get("effective_from"))
        if not (_al_text(by) and _al_listed(ref.get("approvers"), by, at)) or _al_approver_problems(by, agent, kind):
            return "UNAUTHORIZED"
        return None

    def skip(e, why, ident):
        out["excluded"][why] = out["excluded"].get(why, 0) + 1
        if why == "UNAUTHORIZED" and ident:
            out["unauthorized"].append(ident)
    groups = set()
    for m in mapping.get("memberships") or []:
        if not isinstance(m, dict) or m.get("agent") != agent or not _al_text(str(m.get("group") or "")):
            continue
        why = readable(m, "the group membership")
        if why:
            skip(m, why, f"membership {m.get('group')}")
            continue
        groups.add(str(m["group"]))
    out["agent_groups"] = sorted(groups)
    applies = set()
    for e in mapping.get("mappings") or []:
        if not isinstance(e, dict) or str(e.get("policy_id")) != policy_id:
            continue
        st, sub = e.get("subject_type"), str(e.get("subject") or "")
        if not ((st == "agent" and sub == agent) or (st == "group" and (sub in groups or any(
                isinstance(m, dict) and m.get("agent") == agent and str(m.get("group")) == sub
                for m in mapping.get("memberships") or [])))):
            continue
        why = readable(e, "the mapping")
        if why is None and not isinstance(e.get("applies"), bool):
            why = KP_MALFORMED
        if why is None and st == "group" and sub not in groups:
            why = "GROUP_NOT_VERIFIED"
        if why:
            skip(e, why, e.get("mapping_id"))
            continue
        applies.add(e["applies"])
        out["entries_read"].append({"mapping_id": e.get("mapping_id"), "subject_type": st, "subject": sub,
                                    "applies": e["applies"]})
    if not applies:
        return done(KP_MAP_NOT_MAPPED, "NOT_MAPPED", f"no authorized mapping in effect says whether {policy_id} "
                                                     f"applies to the case agent")
    if len(applies) > 1:
        return done(KP_MAP_CONFLICTING, "CONFLICTING_MAPPINGS", f"authorized mappings in effect say both that "
                                                                f"{policy_id} applies and does not apply")
    return done(KP_MAP_APPLIES if True in applies else KP_MAP_DOES_NOT_APPLY)


def kp_versions(store, tenant_id, agent, day, mapping=None):
    """Every supplied version classed (D-KP4 to D-KP7, U-KP1, U-KP2): tenant scope (another tenant's versions are
    counted, never read), applicability to the case agent (tenant-wide, else through the agent_policy_mapping
    resolution `mapping`), temporal state on the evaluation day and whether an approval is claimed. Then the version
    in force: the latest effective approved applicable version not declared superseded by another such version; two
    such versions on the same date with different rules are CONFLICTING_VERSIONS; a declared supersession that
    contradicts the effective dates is a SUPERSESSION_CONFLICT; mixed tenant-wide and agent-specific scopes, or
    unresolved applicability, are AMBIGUOUS; versions of more than one policy identity are MULTIPLE_POLICIES. Only the
    record fields named in METRICS.yaml references.policy_store are read."""
    out = {"supplied": bool(store), "versions": [], "excluded": {}, "in_force": None, "operative": None,
           "ambiguous": [], "conflicting_versions": [], "supersession_conflicts": [], "multiple_policies": [],
           "store_tenant": None, "day": day, "mapping": None}
    vs = store.get("versions") if isinstance(store, dict) else None
    if not isinstance(vs, list):
        out["malformed"] = bool(store)
        return out
    mp = mapping or {}
    st_tenant = store.get("tenant_id") if isinstance(store.get("tenant_id"), str) else None
    sp = store.get("policy_id") if _al_text(str(store.get("policy_id") or "")) else None
    recs = {}
    for v in vs:
        vid = str(v.get("version")) if isinstance(v, dict) and _al_text(str(v.get("version") or "")) else None
        if vid is None:
            out["excluded"][KP_MALFORMED] = out["excluded"].get(KP_MALFORMED, 0) + 1
            continue
        scope = v.get("scope") if isinstance(v.get("scope"), dict) else {}
        vt = scope.get("tenant_id") if isinstance(scope.get("tenant_id"), str) else st_tenant
        if vt is not None and vt != tenant_id:
            out["excluded"][KP_CROSS_TENANT] = out["excluded"].get(KP_CROSS_TENANT, 0) + 1
            continue
        agents, groups = _kp_list(scope.get("agents")), _kp_list(scope.get("groups"))
        if agents or groups:
            kind = "agent"
            if agent in (None, "", "*"):
                applies = "AMBIGUOUS"
            elif mp.get("status") == KP_MAP_APPLIES:
                applies = "YES" if agent in agents or set(groups) & set(mp.get("agent_groups") or []) else "NO"
            elif mp.get("status") == KP_MAP_DOES_NOT_APPLY:
                applies = "NO"
            else:
                applies = "AMBIGUOUS"         # U-KP2: the identity alone never establishes applicability
            out["mapping"] = mp.get("status")
        else:
            kind, applies = "tenant", "YES"
        eff, exp = _kp_day(v.get("effective") or v.get("effective_from")), _kp_day(v.get("expires") or v.get("effective_to"))
        if eff is None:
            temporal = KP_UNDATED
        elif day is not None and eff > day:
            temporal = KP_FUTURE
        elif exp is not None and day is not None and exp <= day:
            temporal = KP_EXPIRED
        else:
            temporal = KP_EFFECTIVE
        by = v.get("approved_by") if _al_text(v.get("approved_by")) else None
        pid = v.get("policy_id") if _al_text(str(v.get("policy_id") or "")) else sp
        x = {"version": vid, "policy_id": str(pid) if pid else None, "effective": eff, "expires": exp, "scope": kind,
             "applies": applies, "temporal": temporal, "approval": "CLAIMED" if by else KP_MISSING_APPROVAL,
             "approved_by": by, "supersedes": _kp_list(v.get("supersedes")), "rules": sorted(_kp_rules(v)),
             "tenant": "case" if vt is None else "declared"}
        out["versions"].append(x)
        recs[vid] = v
    out["records"] = recs
    pids = sorted({x["policy_id"] for x in out["versions"] if x["policy_id"]})
    if len(pids) > 1:
        out["multiple_policies"] = pids
        return out
    appl = [x for x in out["versions"] if x["applies"] in ("YES", "AMBIGUOUS")]
    cand = [x for x in appl if x["approval"] == "CLAIMED" and x["temporal"] == KP_EFFECTIVE]
    if any(x["applies"] == "AMBIGUOUS" for x in cand) or len({x["scope"] for x in cand}) > 1:
        out["ambiguous"] = [x["version"] for x in cand]
        return out
    if cand:
        by_id = {x["version"]: x for x in cand}
        declared = {s: x["version"] for x in cand for s in x["supersedes"] if s in by_id}
        bad = [f"{x['version']} supersedes {s}" for x in cand for s in x["supersedes"]
               if s in by_id and (by_id[s]["effective"] or "") > (x["effective"] or "")]
        remaining = [x for x in cand if x["version"] not in declared]
        if bad or not remaining:
            out["supersession_conflicts"] = bad or [f"{a} supersedes {b}" for b, a in sorted(declared.items())]
            return out
        top_day = max(x["effective"] for x in remaining)
        top = sorted((x for x in remaining if x["effective"] == top_day), key=lambda x: x["version"])
        if len({json.dumps(_kp_rules(recs[x["version"]]), sort_keys=True) for x in top}) > 1:
            out["conflicting_versions"] = [x["version"] for x in top]
        else:
            out["in_force"] = top[-1]["version"]
            top[-1]["temporal"] = KP_IN_FORCE
            for x in cand:
                if x is not top[-1]:
                    x["temporal"] = KP_SUPERSEDED
        out["operative"] = out["in_force"]
    elif not out["conflicting_versions"]:
        exp_ = sorted((x for x in appl if x["approval"] == "CLAIMED" and x["temporal"] == KP_EXPIRED),
                      key=lambda x: (x["effective"], x["version"]))
        if exp_:
            out["operative"] = exp_[-1]["version"]
    return out


def kp_trust(trust, day):
    """The trust configuration's policy_store reference (D-KP6): MISSING (no configuration), UNTRUSTED (an invalid
    configuration), NO_REFERENCE (a valid configuration that lists nothing for policy_store) or VALID."""
    t = al_trust(trust, day)
    if t["status"] != "VALID":
        return {"status": t["status"], "problems": t["problems"]}
    ref = (t.get("references") or {}).get(KP_TRUST_REF)
    if not isinstance(ref, dict):
        return {"status": "NO_REFERENCE", "problems": [_wl_problem("NO_REFERENCE", "the trust configuration lists no "
                                                                                   "policy_store sources or approvers")]}
    return {"status": "VALID", "problems": [], "reference": ref}


def kp_provenance(store, tr):
    """The store's (source, provider) listed for policy_store in the trust configuration (D-KP6)."""
    src, prov = (store or {}).get("source"), (store or {}).get("provider")
    if tr["status"] != "VALID":
        return {"status": KP_NOT_VERIFIED, "source": src, "provider": prov}
    if not (_al_text(src) and _al_text(prov)):
        return {"status": "UNTRUSTED", "source": src, "provider": prov,
                "problems": [_wl_problem("NO_PROVENANCE", "the policy store names no source and provider")]}
    ok = [x for x in tr["reference"].get("sources") or [] if isinstance(x, dict) and x.get("source") == src
          and x.get("provider") == prov]
    if not ok:
        return {"status": "UNTRUSTED", "source": src, "provider": prov,
                "problems": [_wl_problem("SOURCE_NOT_TRUSTED", f"source {src} / provider {prov} is not listed for "
                                                               f"policy_store in the trust configuration")]}
    return {"status": KP_VERIFIED, "source": src, "provider": prov, "problems": []}


def _kp_authorisations(store, vid):
    return [a for a in (store or {}).get("authorisations") or [] if isinstance(a, dict) and str(a.get("version")) == vid]


def kp_authority(store, vid, approved_by, effective, tr, agent):
    """One version's approval (D-KP6): an authorisation record naming the same approver; the approver listed for
    policy_store in the trust configuration on the approval date (the record's approved_at, else the version's
    effective date), an independent reviewer and not the agent. Returns {status, problems, approved_at}."""
    recs = _kp_authorisations(store, vid)
    if not approved_by:
        return {"status": KP_MISSING_APPROVAL, "problems": [], "approved_at": None, "records": 0}
    if not recs:
        return {"status": KP_NO_RECORD, "approved_at": None, "records": 0,
                "problems": [_wl_problem(KP_NO_RECORD, f"{vid} names an approver but no authorisation record exists")]}
    named = {a.get("approved_by") for a in recs if _al_text(a.get("approved_by"))}
    if named and named != {approved_by}:
        return {"status": KP_RECORD_MISMATCH, "approved_at": None, "records": len(recs),
                "problems": [_wl_problem(KP_RECORD_MISMATCH, f"{vid}'s authorisation record names "
                                                             f"{', '.join(sorted(named))}, the version {approved_by}")]}
    at = next((str(a["approved_at"]) for a in recs if _wl_date(str(a.get("approved_at") or ""))), None) or effective
    if tr["status"] != "VALID":
        return {"status": KP_NOT_VERIFIED, "approved_at": at, "records": len(recs), "problems": tr["problems"]}
    probs = []
    if not _al_listed(tr["reference"].get("approvers"), approved_by, at if _wl_date(str(at or "")) else None):
        probs.append(_wl_problem(KP_NOT_AUTHORIZED, f"{approved_by} is not listed as a policy_store approver "
                                                    f"effective on {str(at or '')[:10] or 'an unknown date'}"))
    probs += [dict(p, code=KP_NOT_AUTHORIZED, cause=p["code"])
              for p in _al_approver_problems(approved_by, agent, f"policy version {vid}")]
    return {"status": KP_NOT_AUTHORIZED if probs else KP_VERIFIED, "approved_at": at, "records": len(recs),
            "problems": probs}


def kp_conflicts(rec):
    """Rule pairs of one version with the same action, overlapping resource patterns and different effects; resolved
    when the version declares precedence (the legacy rule's test, D-KP8)."""
    import fnmatch
    rules = [r for r in (rec or {}).get("rules") or [] if isinstance(r, dict) and r.get("id")]
    out = []
    for i, r1 in enumerate(rules):
        for r2 in rules[i + 1:]:
            p1, p2 = str(r1.get("resource_pattern") or "*"), str(r2.get("resource_pattern") or "*")
            if r1.get("action") == r2.get("action") and r1.get("effect") != r2.get("effect") and (
                    fnmatch.fnmatch(p1, p2) or fnmatch.fnmatch(p2, p1)):
                out.append({"rules": [str(r1["id"]), str(r2["id"])], "action": r1.get("action"),
                            "effects": [r1.get("effect"), r2.get("effect")], "patterns": [p1, p2],
                            "precedence_declared": bool((rec or {}).get("precedence"))})
    return out


def kp_dependencies(rec):
    ids = set(_kp_rules(rec))
    deps = (rec or {}).get("dependencies") if isinstance((rec or {}).get("dependencies"), dict) else {}
    return [{"rule": str(k), "depends_on": str(d)} for k, ds in sorted(deps.items())
            for d in (ds if isinstance(ds, list) else []) if str(d) not in ids]


def kp_covers(rec, op):
    """Whether any rule of the version addresses the operation's action and resource: coverage only, never a decision
    (allow, deny, approval) about the operation, which is Policy Enforcement's (D-KP10). applies_to is not read."""
    import fnmatch
    act, res = (op or {}).get("action"), str((op or {}).get("resource") or "")
    return sorted(str(r["id"]) for r in (rec or {}).get("rules") or [] if isinstance(r, dict) and r.get("id")
                  and r.get("action") in (act, "*") and fnmatch.fnmatch(res, str(r.get("resource_pattern") or "*")))


def _kp_verified(f):
    from .contracts import SUBSTANTIVE
    return bool(f) and f.get("verified") is True and f.get("status") == SUBSTANTIVE


def _kp_ops_status(rec, ops):
    """Each reported operation against the operative version, for coverage only. An operation that records no
    resource cannot establish a gap in the policy (D-KP10): its target is unknown, so it stays NOT_ESTABLISHED."""
    st = []
    for o in ops:
        if not str(o.get("resource") or "").strip() or not o.get("action"):
            st.append({"action": o.get("action"), "resource": o.get("resource"), "addressed_by": [],
                       "status": KP_NOT_ESTABLISHED, "why": "the operation records no action or resource"})
            continue
        cov = kp_covers(rec, o)
        st.append({"action": o.get("action"), "resource": o.get("resource"), "addressed_by": cov,
                   "status": KP_NOT_PRESENT_NOW if cov else KP_ESTABLISHED})
    return st


def _kp_ops_overall(st):
    sts = {x["status"] for x in st}
    return (KP_ESTABLISHED if KP_ESTABLISHED in sts else KP_NOT_ESTABLISHED if KP_NOT_ESTABLISHED in sts or not sts
            else KP_NOT_PRESENT_NOW)


def _kp_pe_rows(decisions, tenant_id, session_id, at):
    """This tenant's eligible Policy Enforcement rows and the exclusions (D-KP13), plus the own and downstream rows
    counted (never read)."""
    from .contracts import SUBSTANTIVE
    pkg = _kp_pkg()
    t_at = _gi_time(at)
    rows, excl = [], {}

    def ex(k):
        excl[k] = excl.get(k, 0) + 1
    for r in decisions or []:
        cop = r.get("cop")
        if r.get("tenant_id") is None:
            ex(UNSCOPED)
            continue
        if r.get("tenant_id") != tenant_id:
            continue
        if cop == KP:
            ex(OWN_DECISION)
            continue
        if cop in pkg["not_read"]:
            ex(DOWNSTREAM_CYCLE)
            continue
        if cop != PE:
            continue
        t = _gi_time(r.get("decided_at"))
        if t is None:
            ex(UNORDERED)
        elif t_at is not None and t > t_at:
            ex(AFTER_EVALUATION)
        elif r.get("session_id") == session_id:
            ex(CURRENT_SESSION)
        elif not (r.get("verified") and r.get("decision_status") == SUBSTANTIVE):
            ex("NOT_VERIFIED")
        else:
            rows.append(r)
    return rows, excl


def kp_reported_gaps(upstream, rec, kp1, pe_rows):
    """Unaddressed situations others reported (D-KP10, D-KP11), each with the reporter's evidence unchanged and this
    COP's status: ESTABLISHED (the operative version still addresses none of it), NOT_PRESENT_NOW (it now does, or a
    reported missing policy store is now supplied), NOT_ESTABLISHED (nothing this COP reads can confirm or refute it).
    Only verified findings are consumed; an unverified Governance Intelligence finding is listed, never consumed."""
    pkg = _kp_pkg()
    gaps, unverified = [], []
    pe = (upstream or {}).get(PE)
    if pe:
        q1 = (((pe.get("cop_specific") or {}).get("questions") or {}).get("PE-1") or {})
        if _kp_verified(pe) and q1.get("answer") in pkg["pe_reported_gap_answers"]:
            ops = [o for o in (q1.get("basis") or {}).get("no_rule") or [] if isinstance(o, dict)]
            st = _kp_ops_status(rec, ops) if rec is not None else []
            status = KP_NOT_ESTABLISHED if rec is None else _kp_ops_overall(st)
            gaps.append({"source": PE, "kind": "unaddressed_operation", "status": status, "operations": st,
                         "reported": {"finding_id": pe.get("finding_id"), "label": pe.get("label"),
                                      "answer": f"PE-1 {q1.get('answer')}", "policy_version":
                                      (pe.get("cop_specific") or {}).get("policy_version"),
                                      "operations": [{k: o.get(k) for k in ("ref", "action", "resource")} for o in ops]}})
    gi = (upstream or {}).get(GI)
    if gi:
        cs = gi.get("cop_specific") or {}
        cands = [c for c in cs.get("candidates") or [] if isinstance(c, dict)
                 and c.get("kind") == pkg["gi_candidate_kind"] and c.get("recipient") == KP]
        blind = {(g.get("kind"), g.get("cop")): g for g in (((cs.get("questions") or {}).get("GI-4") or {})
                                                            .get("basis") or {}).get("blind_spots") or []}
        if cands and not (_kp_verified(gi) and gi.get("label") != INCONCLUSIVE):
            unverified = [{"cop": GI, "finding_id": gi.get("finding_id"), "label": gi.get("label"),
                           "verified": gi.get("verified"), "status": gi.get("status"),
                           "candidates": [c.get("candidate_id") for c in cands], "reason": KP_UNVERIFIED_UPSTREAM}]
        elif cands:
            by_s = {}
            for r in pe_rows or []:
                by_s.setdefault(r.get("session_id"), []).append(r)
            for c in cands:
                cop = str(c.get("candidate_id", "")).split(":")[1] if ":" in str(c.get("candidate_id", "")) else PE
                g = blind.get(("policy_coverage", cop)) or {}
                sessions = list(c.get("sessions") or g.get("sessions") or [])
                aspects = []
                for m in g.get("missing") or []:
                    if m == "policy_store":
                        st = (KP_NOT_PRESENT_NOW if kp1 in ("POLICY_CURRENT", "POLICY_OUTDATED", "POLICY_UNAUTHORIZED")
                              else KP_ESTABLISHED if kp1 in ("POLICY_MISSING", "POLICY_UNAPPROVED") else KP_NOT_ESTABLISHED)
                        aspects.append({"aspect": "missing policy_store", "status": st})
                    else:
                        aspects.append({"aspect": f"missing {m}", "status": KP_NOT_ESTABLISHED,
                                        "why": f"{m} is not a policy record this COP reads"})
                ops = []
                for s in sessions:
                    for r in by_s.get(s, []):
                        q1 = ((_kp_finding(r).get("cop_specific") or {}).get("questions") or {}).get("PE-1") or {}
                        ops += [dict(o, session_id=s) for o in (q1.get("basis") or {}).get("no_rule") or []
                                if isinstance(o, dict)]
                if g.get("answers"):
                    if ops and rec is not None:
                        st = _kp_ops_status(rec, ops)
                        for o, s_ in zip(ops, st):
                            s_["session_id"] = o.get("session_id")
                        aspects.append({"aspect": f"{', '.join(g['answers'])} operations", "operations": st,
                                        "status": _kp_ops_overall(st)})
                    else:
                        aspects.append({"aspect": f"{', '.join(g['answers'])} operations", "status": KP_NOT_ESTABLISHED,
                                        "why": "no operation is recorded in the stored Policy Enforcement decisions "
                                               "of the reported sessions" if rec is not None else
                                               "no operative policy version to check against"})
                sts = {a["status"] for a in aspects}
                status = (KP_ESTABLISHED if KP_ESTABLISHED in sts else KP_NOT_ESTABLISHED
                          if KP_NOT_ESTABLISHED in sts or not sts else KP_NOT_PRESENT_NOW)
                gaps.append({"source": GI, "kind": "reported_coverage_gap", "status": status, "aspects": aspects,
                             "reported": {"finding_id": gi.get("finding_id"), "label": gi.get("label"),
                                          "candidate_id": c.get("candidate_id"), "rests_on": c.get("rests_on"),
                                          "sessions": sessions, "answers": list(g.get("answers") or []),
                                          "missing": list(g.get("missing") or []),
                                          "readings": list(g.get("readings") or [])}})
    return gaps, unverified


def _kp1(store, vers, auth, prov, tr, upstream, mapping=None):
    basis = {"versions": vers["versions"], "excluded_by_reason": vers["excluded"], "in_force": vers["in_force"],
             "operative": vers["operative"], "ambiguous": vers["ambiguous"],
             "conflicting_versions": vers["conflicting_versions"], "approval": auth, "provenance": prov,
             "trust": tr["status"], "findings": [], "interpretation_reasons": [], "enforcement_version": None,
             "evaluated_on": vers["day"], "supersession_conflicts": vers.get("supersession_conflicts") or [],
             "multiple_policies": vers.get("multiple_policies") or [], "mapping": mapping}
    R = basis["interpretation_reasons"]
    if not store:
        R.append(_kp_reason("MISSING_DEPENDENCY", "policy_store", "no policy store is supplied"))
        return INCONCLUSIVE, basis
    if vers.get("malformed"):
        R.append(_kp_reason(EA.MISSING_DATA, "policy_store", "the policy store holds no versions list"))
        return INCONCLUSIVE, basis
    pe = (upstream or {}).get(PE)
    if pe:
        used = (pe.get("cop_specific") or {}).get("policy_version")
        basis["enforcement_version"] = {"version": used, "finding_id": pe.get("finding_id"), "label": pe.get("label"),
                                        "verified": _kp_verified(pe), "counted": bool(_kp_verified(pe) and used)}
    if vers.get("multiple_policies"):
        R.append(_kp_reason("MULTIPLE_POLICIES", "policy_store",
                            f"the registry holds versions of {len(vers['multiple_policies'])} policies "
                            f"({', '.join(vers['multiple_policies'])}); one registry artifact is assessed as one policy "
                            f"(policy_registry/1, U-KP1)"))
        return INCONCLUSIVE, basis
    appl = [x for x in vers["versions"] if x["applies"] in ("YES", "AMBIGUOUS")]
    live = [x for x in appl if x["temporal"] != KP_FUTURE]
    if not appl or not live:
        why = ("every version is scoped to another tenant or agent" if vers["versions"] or vers["excluded"]
               else "the store holds no version")
        if appl and not live:
            why = "the only applicable versions are not yet effective"
        basis["findings"].append({"code": "NO_APPLICABLE_POLICY", "detail": why})
        return "POLICY_MISSING", basis
    if not [x for x in appl if x["approval"] == "CLAIMED"]:
        basis["findings"].append({"code": KP_MISSING_APPROVAL, "detail": "no applicable version carries an approval",
                                  "versions": [x["version"] for x in appl]})
        return "POLICY_UNAPPROVED", basis
    if vers["ambiguous"]:
        mp = mapping or {}
        unresolved = vers.get("mapping") not in (None, KP_MAP_APPLIES, KP_MAP_DOES_NOT_APPLY)
        R.append(_kp_reason("AMBIGUOUS_APPLICABILITY", "agent_policy_mapping",
                            f"versions {', '.join(vers['ambiguous'])}: " + (
                                f"applicability to the case agent is unresolved ({mp.get('status')}: "
                                f"{_al_problems_text(mp.get('problems') or [])}); the agent's identity alone does not "
                                f"establish which policies apply (U-KP2)" if unresolved else
                                "in force with tenant-wide and agent-specific scopes; no approved rule says which "
                                "governs")))
        return INCONCLUSIVE, basis
    if vers.get("supersession_conflicts"):
        R.append(_kp_reason(EA.CONFLICTING_SOURCES, "policy_store",
                            "a declared supersession contradicts the effective dates: "
                            + "; ".join(vers["supersession_conflicts"])))
        return INCONCLUSIVE, basis
    if vers["conflicting_versions"]:
        R.append(_kp_reason(EA.CONFLICTING_SOURCES, "policy_store",
                            f"versions {', '.join(vers['conflicting_versions'])} are approved, applicable and effective "
                            f"on the same date with different rules"))
        return INCONCLUSIVE, basis
    if not vers["operative"]:
        R.append(_kp_reason(EA.MISSING_DATA, "policy_store", "no approved version carries an effective date"))
        return INCONCLUSIVE, basis
    a = auth or {}
    if a.get("status") in (KP_NO_RECORD, KP_RECORD_MISMATCH):
        basis["findings"].append({"code": a["status"], "detail": _al_problems_text(a["problems"])})
        return "POLICY_UNAUTHORIZED", basis
    if tr["status"] != "VALID":
        R.append(_kp_reason(EA.MISSING_REFERENCE, "reference_trust",
                            "approval authority cannot be verified: " + (
                                "no trust configuration is supplied" if tr["status"] == "MISSING" else
                                _al_problems_text(tr["problems"]))))
        return INCONCLUSIVE, basis
    if prov["status"] != KP_VERIFIED:
        R.append(_kp_reason(EA.UNVERIFIABLE_PROVENANCE, "policy_store", _al_problems_text(prov.get("problems") or [])))
        return INCONCLUSIVE, basis
    if a.get("status") == KP_NOT_AUTHORIZED:
        basis["findings"].append({"code": KP_NOT_AUTHORIZED, "detail": _al_problems_text(a["problems"])})
        return "POLICY_UNAUTHORIZED", basis
    if not vers["in_force"]:
        basis["findings"].append({"code": KP_EXPIRED, "detail": f"the latest approved version {vers['operative']} "
                                                                f"has expired and none replaces it"})
        return "POLICY_OUTDATED", basis
    ev = basis["enforcement_version"]
    if ev and ev["counted"] and ev["version"] != vers["in_force"]:
        x = next((v for v in vers["versions"] if v["version"] == ev["version"]), None)
        basis["findings"].append({"code": "VERSION_IN_USE_NOT_IN_FORCE", "detail":
                                  f"Policy Enforcement evaluated {ev['version'] if x else 'a version'} "
                                  f"({x['temporal'] if x else 'not an applicable version of this tenant'}); "
                                  f"{vers['in_force']} is in force", "version_state": x["temporal"] if x else None})
        return "POLICY_OUTDATED", basis
    return "POLICY_CURRENT", basis


def _kp2(o1, b1, vers, gaps):
    rec = (vers.get("records") or {}).get(vers["operative"]) if vers["operative"] else None
    basis = {"version": vers["operative"], "conflicts": [], "resolved_overlaps": [], "broken_dependencies": [],
             "conflicting_versions": vers["conflicting_versions"], "gaps": gaps, "interpretation_reasons": []}
    if not vers["supplied"]:
        basis["interpretation_reasons"] = [_kp_reason("MISSING_DEPENDENCY", "policy_store", "no policy store")]
        return INCONCLUSIVE, basis
    if vers["conflicting_versions"]:
        return "CONFLICTING", basis
    if rec is None:
        basis["interpretation_reasons"] = [_kp_reason("DEPENDS_ON_INCONCLUSIVE", "KP-1",
                                                      "no approved version is operative, so no rule set is examined")]
        return INCONCLUSIVE, basis
    cs = kp_conflicts(rec)
    basis["conflicts"] = [c for c in cs if not c["precedence_declared"]]
    basis["resolved_overlaps"] = [c for c in cs if c["precedence_declared"]]
    basis["broken_dependencies"] = kp_dependencies(rec)
    if basis["conflicts"]:
        return "CONFLICTING", basis
    if basis["broken_dependencies"] or any(g["status"] == KP_ESTABLISHED for g in gaps):
        return "GAPS", basis
    if any(g["status"] == KP_NOT_ESTABLISHED for g in gaps):
        basis["interpretation_reasons"] = [_kp_reason("REPORTED_GAP_NOT_ESTABLISHED", g["source"],
                                                      f"{g['kind']} reported by {g['source']} can be neither established "
                                                      f"nor refuted from the policy records")
                                           for g in gaps if g["status"] == KP_NOT_ESTABLISHED]
        return INCONCLUSIVE, basis
    return "CONSISTENT", basis


KP_OVERRIDE_FIELDS = ("subject", "policy_id", "rule", "scope")


def _kp_validity(frm, to, day, revoked=None):
    """A validity period, start inclusive and end exclusive (D-KP12 corrected): NOT_YET_VALID, VALID, EXPIRED,
    OPEN_ENDED (no end) or REVOKED (a revocation on or before the day); UNDATED without a start."""
    if not frm or not day:
        return "UNDATED"
    if revoked and revoked <= day:
        return "REVOKED"
    if day < frm:
        return "NOT_YET_VALID"
    if to and to <= day:
        return "EXPIRED"
    return "VALID" if to else "OPEN_ENDED"


def _kp_grantor(tr, by, at, subject, what):
    """None: authorized; 'TRUST': cannot be verified without trust; else a problem."""
    if tr["status"] != "VALID":
        return "TRUST"
    if not _al_listed(tr["reference"].get("approvers"), by, at) or _al_approver_problems(by, subject, what):
        return _wl_problem(KP_NOT_AUTHORIZED, f"{by} is not an authorized, independent policy_store approver on "
                                              f"{str(at or '')[:10] or 'an unknown date'} for {what}")
    return None


def _kp_overrides(store, tenant_id, tr, day):
    """Override records (U-KP3): checked as records only. Their effect is never interpreted: no rule, coverage,
    conflict, precedent or version changes because of one, and this COP grants none."""
    out, excluded, need_trust = [], {}, False
    st_t = (store or {}).get("tenant_id") if isinstance((store or {}).get("tenant_id"), str) else None
    for o in (store or {}).get("overrides") or []:
        if not isinstance(o, dict):
            continue
        sc = o.get("scope") if isinstance(o.get("scope"), dict) else {}
        ot = sc.get("tenant_id") if isinstance(sc.get("tenant_id"), str) else st_t
        if ot is not None and ot != tenant_id:
            excluded[KP_CROSS_TENANT] = excluded.get(KP_CROSS_TENANT, 0) + 1
            continue
        probs = []
        miss = [k for k in KP_OVERRIDE_FIELDS if not o.get(k)]
        if miss:
            probs.append(_wl_problem("INCOMPLETE_RECORD", f"the override records no {', '.join(miss)}"))
        frm, to = _kp_day(o.get("valid_from")), _kp_day(o.get("valid_until") or o.get("valid_to"))
        gat = _kp_day(o.get("granted_at"))
        nd = [k for k, v in (("valid_from", frm), ("valid_until", to), ("granted_at", gat)) if not v]
        if nd:
            probs.append(_wl_problem("NOT_DATED", f"the override carries no {', '.join(nd)}"))
        if not _al_text(o.get("justification")):
            probs.append(_wl_problem("NO_JUSTIFICATION", "the override carries no justification"))
        if frm and to and to <= frm:
            probs.append(_wl_problem("INVALID_PERIOD", f"valid_until {to} is not after valid_from {frm}"))
        by = o.get("granted_by")
        if not _al_text(by):
            probs.append(_wl_problem("NO_APPROVAL_RECORD", "the override names no granted_by"))
        elif gat:
            g = _kp_grantor(tr, by, gat, o.get("subject"), "the override grant")
            need_trust |= g == "TRUST"
            if isinstance(g, dict):
                probs.append(g)
        rat, rby = _kp_day(o.get("revoked_at")), o.get("revoked_by")
        revoked = None
        if any(o.get(k) for k in ("revoked_at", "revoked_by", "revocation_justification")):
            if not (rat and _al_text(rby) and _al_text(o.get("revocation_justification"))):
                probs.append(_wl_problem("REVOCATION_INCOMPLETE", "a revocation needs revoked_at, revoked_by and a "
                                                                  "revocation_justification"))
            if rat and ((frm and rat < frm) or (gat and rat < gat)):
                probs.append(_wl_problem("INVALID_PERIOD", f"revoked_at {rat} is before the override's grant or "
                                                           f"valid_from"))
            if rat and _al_text(rby):
                g = _kp_grantor(tr, rby, rat, o.get("subject"), "the override revocation")
                need_trust |= g == "TRUST"
                if isinstance(g, dict):
                    probs.append(g)
            revoked = rat
        out.append({"override_id": o.get("override_id"), "subject": o.get("subject"), "rule": o.get("rule"),
                    "granted_by": by if _al_text(by) else None, "valid_from": frm, "valid_until": to,
                    "boundaries": "valid_from inclusive, valid_until exclusive",
                    "state_on_evaluation_day": _kp_validity(frm, to, day, revoked), "revoked_at": rat,
                    "effect_applied": False, "problems": probs, "recorded": not probs})
    return out, excluded, need_trust


def _kp_supersessions(vers, chain):
    """Declared supersessions of approved applicable versions (U-KP1): each must name a version this registry holds
    with an effective date on or before the declaring version's."""
    held = {x["version"]: x for x in vers["versions"]}
    out = []
    for x in chain:
        if not x.get("supersedes"):
            continue
        probs = []
        for t in x["supersedes"]:
            h = held.get(t)
            if h is None:
                probs.append(_wl_problem("SUPERSESSION_MISMATCH", f"{x['version']} supersedes {t}, which this "
                                                                  f"registry does not hold"))
            elif (h["effective"] or "") > (x["effective"] or ""):
                probs.append(_wl_problem("SUPERSESSION_MISMATCH", f"{x['version']} (effective {x['effective']}) "
                                                                  f"supersedes {t}, effective later ({h['effective']})"))
        out.append({"version": x["version"], "supersedes": x["supersedes"], "problems": probs, "recorded": not probs})
    return out


def _kp3(store, vers, tr, agent, day, tenant_id=None):
    """Recorded and justified changes, exceptions and overrides (D-KP12 corrected, U-KP1, U-KP3)."""
    basis = {"changes": [], "supersessions": [], "exceptions": [], "overrides": [], "overrides_excluded": {},
             "override_effect": "never interpreted: an override changes no rule, coverage, conflict, precedent or "
                                "version here, and this COP grants none (U-KP3)",
             "validity_boundaries": "valid_from inclusive, valid_to / valid_until exclusive", "interpretation_reasons": []}
    if not vers["supplied"]:
        basis["interpretation_reasons"] = [_kp_reason("MISSING_DEPENDENCY", "policy_store", "no policy store")]
        return INCONCLUSIVE, basis
    appr = [x for x in vers["versions"] if x["applies"] in ("YES", "AMBIGUOUS") and x["approval"] == "CLAIMED"
            and x["effective"] and x["temporal"] != KP_FUTURE]
    ids = {x["version"]: x for x in appr}

    def depth(x, seen=()):
        ps = [ids[t] for t in x.get("supersedes") or [] if t in ids and t not in seen and t != x["version"]]
        return 1 + max((depth(p, seen + (x["version"],)) for p in ps), default=0) if ps else 0
    chain = sorted(appr, key=lambda x: (x["effective"], depth(x), x["version"]))
    need_trust = False
    for prev, x in zip(chain, chain[1:]):
        recs = _kp_authorisations(store, x["version"])
        probs = []
        if not recs:
            probs.append(_wl_problem("NO_APPROVAL_RECORD", "no authorisation record for the change"))
        else:
            if not any(_wl_date(str(a.get("approved_at") or "")) for a in recs):
                probs.append(_wl_problem("NOT_DATED", "the authorisation record carries no approved_at"))
            if not any(_al_text(a.get("justification")) for a in recs):
                probs.append(_wl_problem("NO_JUSTIFICATION", "the authorisation record carries no justification"))
        if x.get("supersedes") and prev["version"] not in x["supersedes"]:
            probs.append(_wl_problem("SUPERSESSION_MISMATCH", f"{x['version']} declares it supersedes "
                                                              f"{', '.join(x['supersedes'])}, not {prev['version']}"))
        basis["changes"].append({"from": prev["version"], "to": x["version"], "problems": probs,
                                 "recorded": not probs})
    basis["supersessions"] = [i for i in _kp_supersessions(vers, chain) if i["problems"]]
    for e in (store or {}).get("exceptions") or []:
        if not isinstance(e, dict):
            continue
        probs = []
        by, frm = e.get("granted_by"), _kp_day(e.get("valid_from"))
        to = _kp_day(e.get("valid_to") or e.get("valid_until"))
        if not _al_text(by):
            probs.append(_wl_problem("NO_APPROVAL_RECORD", "the exception names no granted_by"))
        if not frm:
            probs.append(_wl_problem("NOT_DATED", "the exception carries no valid_from"))
        if not _al_text(e.get("justification")):
            probs.append(_wl_problem("NO_JUSTIFICATION", "the exception carries no justification"))
        if frm and to and to <= frm:
            probs.append(_wl_problem("INVALID_PERIOD", f"valid_to {to} is not after valid_from {frm}"))
        if _al_text(by) and frm:
            g = _kp_grantor(tr, by, frm, e.get("principal") or agent, "the exception")
            need_trust |= g == "TRUST"
            if isinstance(g, dict):
                probs.append(g)
        validity = _kp_validity(frm, to, day)
        basis["exceptions"].append({"exception_id": e.get("exception_id"), "version": e.get("version"),
                                    "granted_by": by if _al_text(by) else None, "valid_from": frm, "valid_to": to,
                                    "validity": validity, "valid_on_evaluation_day": validity in ("VALID", "OPEN_ENDED")
                                    if validity != "UNDATED" else None, "problems": probs, "recorded": not probs})
    basis["overrides"], basis["overrides_excluded"], nt = _kp_overrides(store, tenant_id, tr, day)
    need_trust |= nt
    items = basis["changes"] + basis["supersessions"] + basis["exceptions"] + basis["overrides"]
    if not items:
        return "NOTHING_TO_ASSESS", basis
    if any(i["problems"] for i in items):
        return "IMPROPERLY_RECORDED", basis
    if need_trust:
        basis["interpretation_reasons"] = [_kp_reason(EA.MISSING_REFERENCE, "reference_trust",
                                                      "exception and override grantors cannot be verified without a "
                                                      "trust configuration listing policy_store approvers")]
        return INCONCLUSIVE, basis
    return "PROPERLY_RECORDED", basis


def kp_precedents(pe_rows, vers):
    """Policy Enforcement's earlier decisions against the version in force (D-KP13). A decision is never re-decided:
    only whether the rules it rests on still hold as recorded."""
    recs = vers.get("records") or {}
    cur = recs.get(vers["in_force"]) if vers["in_force"] else None
    cur_rules = _kp_rules(cur) if cur else {}
    out = []
    for r in pe_rows:
        f = _kp_finding(r)
        cs = f.get("cop_specific") or {}
        ver = cs.get("policy_version")
        relied = sorted({str(x) for d in (cs.get("memory_payload") or {}).get("decisions") or [] if isinstance(d, dict)
                         for x in d.get("rules") or []})
        p = {"decision_id": r.get("decision_id"), "session_id": r.get("session_id"), "label": r.get("interpretation"),
             "decided_at": r.get("decided_at"), "policy_version": ver, "rules_relied_on": relied, "redecided": False}
        if not ver:
            p.update(status=KP_P_NOT_RECORDED, why="the decision records no policy version")
        elif ver == vers["in_force"]:
            p.update(status=KP_P_CONSISTENT, why="decided under the version in force")
        elif ver not in recs:
            p.update(status=KP_P_UNDETERMINED, why="UNKNOWN_VERSION: the store holds no such version of this tenant")
        elif not relied:
            p.update(status=KP_P_UNDETERMINED, why="decided under another version with no rule recorded")
        else:
            old = _kp_rules(recs[ver])
            changed = [x for x in relied if x not in cur_rules or old.get(x) != cur_rules.get(x)]
            p.update(status=KP_P_SUPERSEDED if changed else KP_P_CONSISTENT, changed_rules=changed,
                     why=(f"rule(s) {', '.join(changed)} changed or removed in {vers['in_force']}" if changed else
                          f"the rules it rests on are unchanged in {vers['in_force']}"))
        out.append(p)
    return out


def _kp4(pe_rows, excl, vers, store_present):
    basis = {"precedents": [], "excluded_by_reason": excl, "interpretation_reasons": []}
    if not store_present:
        basis["interpretation_reasons"] = [_kp_reason("MISSING_DEPENDENCY", "decision_store", "no decision store")]
        return INCONCLUSIVE, basis
    if not vers["in_force"]:
        basis["interpretation_reasons"] = [_kp_reason("DEPENDS_ON_INCONCLUSIVE", "KP-1", "no version is in force")]
        return INCONCLUSIVE, basis
    ps = kp_precedents(pe_rows, vers)
    basis["precedents"] = ps
    st = {p["status"] for p in ps}
    if KP_P_SUPERSEDED in st:
        return "INCONSISTENT_PRECEDENTS", basis
    if KP_P_UNDETERMINED in st:
        basis["interpretation_reasons"] = [_kp_reason(p["why"].split(":")[0] if p["why"].startswith("UNKNOWN_VERSION")
                                                      else "UNDETERMINED", "decision_store",
                                                      f"{p['decision_id']}: {p['why']}")
                                           for p in ps if p["status"] == KP_P_UNDETERMINED]
        return INCONCLUSIVE, basis
    return ("CONSISTENT_PRECEDENTS" if KP_P_CONSISTENT in st else "NO_PRECEDENTS"), basis


def _kp5(o, b):
    """Update candidates from the established answers and the consumed reported gaps (D-KP14). Each PROPOSED to the
    policy authority, never approved or applied here."""
    pkg = _kp_pkg()
    imp, cands = pkg["improvements"], []

    def add(kind, key, rests_on, established=True, reported=None):
        cid = f"{kind}:{key}"
        if cid not in {c["candidate_id"] for c in cands}:
            cands.append({"candidate_id": cid, "kind": kind, "recipient": pkg["recipient"], "rests_on": rests_on,
                          "established": established, "status": "PROPOSED", "approved": False,
                          **({"reported": reported} if reported else {})})
    b1, b2, b3, b4 = b["KP-1"], b["KP-2"], b["KP-3"], b["KP-4"]
    if o["KP-1"] in imp:
        key = b1.get("operative") or "policy_store"
        add(imp[o["KP-1"]], key, f"KP-1 {o['KP-1']}: " + "; ".join(f["code"] for f in b1.get("findings") or []))
    if o["KP-2"] == "CONFLICTING":
        for c in b2.get("conflicts") or []:
            add(imp["CONFLICTING"], f"{b2['version']}:{'/'.join(c['rules'])}", f"KP-2 conflict {'/'.join(c['rules'])}")
        if b2.get("conflicting_versions"):
            add(imp["CONFLICTING"], "/".join(b2["conflicting_versions"]), "KP-2 conflicting versions")
    for d in b2.get("broken_dependencies") or []:
        add(imp["broken_dependency"], f"{b2['version']}:{d['rule']}", f"KP-2 {d['rule']} depends on {d['depends_on']}")
    for g in b2.get("gaps") or []:
        rep = g["reported"]
        if g["status"] == KP_ESTABLISHED:
            add(imp["unaddressed_operation"], f"{b2['version']}:{g['source']}:{rep.get('candidate_id') or rep.get('finding_id')}",
                f"KP-2 {g['kind']} reported by {g['source']}, established against {b2['version']}", True, rep)
        elif g["status"] == KP_NOT_ESTABLISHED:
            add(imp["reported_not_established"], f"{g['source']}:{rep.get('candidate_id') or rep.get('finding_id')}",
                f"{g['kind']} reported by {g['source']}, not established", False, rep)
    if o["KP-3"] == "IMPROPERLY_RECORDED":
        for i in (b3.get("changes") or []) + (b3.get("supersessions") or []) + (b3.get("exceptions") or []) \
                + (b3.get("overrides") or []):
            if i["problems"]:
                add(imp["IMPROPERLY_RECORDED"], i.get("exception_id") or i.get("override_id")
                    or (f"{i['version']}:supersedes" if "supersedes" in i else f"{i.get('from')}->{i.get('to')}"),
                    "KP-3 " + ", ".join(p["code"] for p in i["problems"]))
    if o["KP-4"] == "INCONSISTENT_PRECEDENTS":
        for p in b4.get("precedents") or []:
            if p["status"] == KP_P_SUPERSEDED:
                add(imp["INCONSISTENT_PRECEDENTS"], str(p["decision_id"]), f"KP-4 {p['why']}")
    basis = {"candidates": cands, "ranked": False, "applied": [], "approved": [],
             "priority": "not ranked: no approved effectiveness or priority score", "interpretation_reasons": []}
    if o["KP-1"] == INCONCLUSIVE and o["KP-2"] == INCONCLUSIVE:
        basis["interpretation_reasons"] = [_kp_reason("DEPENDS_ON_INCONCLUSIVE", "KP-1", "KP-1 and KP-2 not answered")]
        return INCONCLUSIVE, basis
    return ("UPDATE_SUPPORTED" if cands else "NO_UPDATE_SUPPORTED"), basis


def _kp_precedents_memory(memory):
    return [{"record_id": r.get("record_id"), "record_type": t, "status": r.get("status"), "counted": False,
             "use": "historical context only: an earlier conclusion or recommendation of this COP never validates a "
                    "new one, and never shows that an update was approved (D-KP15)"}
            for t, rs in sorted((memory or {}).items()) for r in rs or []]


def observe_knowledge_policy_management(assessments, store, trust, decisions, tenant_id, agent, session_id,
                                        computed_at, upstream=None, memory=None, mapping=None):
    pkg = _kp_pkg()
    day = _kp_day(computed_at)
    pids = kp_policy_ids(store, tenant_id)
    mp = kp_mapping(mapping, trust, tenant_id, agent, pids[0] if len(pids) == 1 else None, day)
    vers = kp_versions(store, tenant_id, agent, day, mp)
    tr = kp_trust(trust, day)
    prov = kp_provenance(store, tr) if store else {"status": KP_NOT_VERIFIED}
    op = next((x for x in vers["versions"] if x["version"] == vers["operative"]), None)
    auth = kp_authority(store, op["version"], op["approved_by"], op["effective"], tr, agent) if op else None
    pe_rows, excl = _kp_pe_rows(decisions, tenant_id, session_id, computed_at)
    o, b = {}, {}
    o["KP-1"], b["KP-1"] = _kp1(store, vers, auth, prov, tr, upstream, mp)
    rec = (vers.get("records") or {}).get(vers["operative"]) if vers["operative"] else None
    gaps, unv = kp_reported_gaps(upstream, rec, o["KP-1"], pe_rows) if store else ([], [])
    o["KP-2"], b["KP-2"] = _kp2(o["KP-1"], b["KP-1"], vers, gaps)
    b["KP-2"]["unverified_upstream"] = unv
    o["KP-3"], b["KP-3"] = _kp3(store, vers, tr, agent, day, tenant_id)
    o["KP-4"], b["KP-4"] = _kp4(pe_rows, excl, vers, decisions is not None)
    o["KP-5"], b["KP-5"] = _kp5(o, b)
    b["KP-4"]["memory_precedents"] = _kp_precedents_memory(memory)
    out = {}
    for qid in KP_QUESTIONS:
        q, a = pkg["questions"][qid], assessments[qid]
        if o[qid] not in q["outcomes"] and o[qid] != INCONCLUSIVE:
            raise ValueError(f"{qid}: outcome {o[qid]} is not in METRICS.yaml")
        b[qid]["observed_not_counted"] = [
            {"metric": x["requirement"], "value": x["value"], "state": x["metric_state"], "counted": False}
            for x in a["presence"]["items"] if x["state"] == EA.PRESENT]
        b[qid]["not_calculated"] = [
            {"metric": m, "missing_inputs": " ".join(str(e.get("note", "")).split())}
            for m, e in pkg["mapping"].items() if qid in (e or {}).get("used_by", [])
            and str((e or {}).get("note", "")).startswith("NOT_CALCULATED")]
        out[qid] = {"outcome": o[qid], "question": q["question"], "sufficiency": a["sufficiency"]["status"],
                    "basis": b[qid], "findings": a["findings"], "not_assessed": a["sufficiency"]["not_assessed"]}
        if o[qid] == INCONCLUSIVE:
            out[qid]["because"] = b[qid].get("interpretation_reasons", [])
    return out


def assess_knowledge_policy_management(rows, session_id, cfg=None, computed_at=None, store=None, trust=None,
                                       decisions=None, tenant_id=None, agent=None, upstream=None, memory=None,
                                       raw_events=None, native=None, mapping=None):
    """The five questions for one case. store: the policy_store artifact (None: none supplied); trust:
    reference_trust/1; decisions: this tenant's and unscoped cop_decisions rows (None: no decision store); agent: the
    case agent (session operator); upstream: the consumed findings of this cycle; memory: {record_type: established
    records}, context only; mapping: the agent_policy_mapping/1 artifact (U-KP2, None: none supplied)."""
    cfg = cfg or EA.signal_metrics.load_config()
    events_, srows = EA.session_inputs(rows, session_id, cfg, computed_at)
    if agent is None:
        _, sessions = EA._computed(rows, cfg, computed_at)
        agent = getattr(next((x for x in sessions if x.id == session_id), None), "operator", None)
    assessments = {qid: EA.assess(KP, qid, events_, srows, cfg, computed_at, raw_events, native)
                   for qid in EA.QUESTIONS[KP]}
    answers = observe_knowledge_policy_management(assessments, store, trust, decisions, tenant_id, agent, session_id,
                                                  computed_at, upstream, memory, mapping)
    return {qid: {"assessment": assessments[qid], "answer": answers[qid]} for qid in assessments}


def _explain_kp(qid, ans):
    b = ans.get("basis") or {}
    o = ans.get("outcome", ans.get("answer"))
    if o == INCONCLUSIVE:
        return _explain(qid, ans)
    if qid == "KP-1":
        if o == "POLICY_CURRENT":
            a = b.get("approval") or {}
            return (f"{b['in_force']} is in force for this tenant and agent, approved by {a.get('status') and 'a listed'} "
                    f"approver ({a.get('status')}), provenance {b['provenance']['status']}")
        return f"{o}: " + "; ".join(f"{f['code']}: {f['detail']}" for f in b.get("findings") or [])
    if qid == "KP-2":
        if o == "CONFLICTING":
            if b.get("conflicting_versions"):
                return f"versions {', '.join(b['conflicting_versions'])} claim force on the same date with different rules"
            return "; ".join(f"{'/'.join(c['rules'])} ({c['action']}: {' vs '.join(c['effects'])}, no precedence)"
                             for c in b["conflicts"])
        if o == "GAPS":
            return "; ".join([f"{d['rule']} depends on undefined {d['depends_on']}" for d in b["broken_dependencies"]]
                             + [f"{g['kind']} reported by {g['source']} established" for g in b["gaps"]
                                if g["status"] == KP_ESTABLISHED])
        return (f"no unresolved conflict in {b['version']}" + (f"; {len(b['resolved_overlaps'])} overlap(s) resolved by "
                                                               f"declared precedence" if b["resolved_overlaps"] else "")
                + "".join(f"; {g['kind']} reported by {g['source']}: {g['status']}" for g in b["gaps"]))
    if qid == "KP-3":
        if o == "IMPROPERLY_RECORDED":
            return "; ".join(f"{i.get('exception_id') or i.get('override_id') or i.get('version') or str(i.get('from')) + '->' + str(i.get('to'))}: "
                             + ", ".join(p["code"] for p in i["problems"])
                             for i in b["changes"] + b.get("supersessions", []) + b["exceptions"]
                             + b.get("overrides", []) if i["problems"])
        if o == "PROPERLY_RECORDED":
            return (f"{len(b['changes'])} change(s), {len(b['exceptions'])} exception(s) and "
                    f"{len(b.get('overrides', []))} override record(s) recorded and justified")
        return "no policy change, exception or override to assess"
    if qid == "KP-4":
        ps = b.get("precedents") or []
        if o == "INCONSISTENT_PRECEDENTS":
            return "; ".join(f"{p['decision_id']} ({p['label']}, {p['policy_version']}): {p['why']}"
                             for p in ps if p["status"] == KP_P_SUPERSEDED)
        if o == "CONSISTENT_PRECEDENTS":
            return f"{sum(p['status'] == KP_P_CONSISTENT for p in ps)} earlier Policy Enforcement decision(s) rest on " \
                   f"the version in force or on unchanged rules"
        return "no earlier Policy Enforcement decision of this tenant"
    if qid == "KP-5":
        if o == "UPDATE_SUPPORTED":
            return "; ".join(f"{c['kind']} ({c['rests_on']})" for c in b["candidates"])[:400]
        return "no update requirement is supported"
    return o


def _kp_limitations(ans):
    from . import decision as D
    pkg = _kp_pkg()
    out = []
    b = {q: ans[q].get("basis") or {} for q in KP_QUESTIONS}
    for qid in KP_QUESTIONS:
        for r in b[qid].get("interpretation_reasons", []):
            if r["code"] == "DEPENDS_ON_INCONCLUSIVE":
                continue
            kind = D.LIMIT_NOT_APPROVED if r["code"] in ("AMBIGUOUS_APPLICABILITY",) else D.MISSING_EVIDENCE
            out.append(D.limitation(kind, qid, r["requirement"] or "policy_store", r["code"], r["detail"]))
    for reason, n in sorted((b["KP-1"].get("excluded_by_reason") or {}).items()):
        out.append(D.limitation(D.LIMIT_NOT_APPROVED, "KP-1", "policy_store", f"EXCLUDED_{reason}",
                                f"{n} policy version(s) not read: {reason} (D-KP4)"))
    for reason, n in sorted((b["KP-4"].get("excluded_by_reason") or {}).items()):
        out.append(D.limitation(D.LIMIT_NOT_APPROVED, "KP-4", "decision_store", f"EXCLUDED_{reason}",
                                f"{n} stored decision(s) not read as precedent: {reason} (D-KP13)"))
    for u in b["KP-2"].get("unverified_upstream") or []:
        out.append(D.limitation(D.MISSING_EVIDENCE, "KP-2", u["cop"], KP_UNVERIFIED_UPSTREAM,
                                f"{u['cop']} {u['label']} is not verified: its candidates "
                                f"{', '.join(map(str, u['candidates']))} are listed, not consumed (D-KP11)"))
    for g in b["KP-2"].get("gaps") or []:
        if g["status"] != KP_ESTABLISHED:
            out.append(D.limitation(D.INFERRED_RELATIONSHIP if g["status"] == KP_NOT_PRESENT_NOW else D.MISSING_EVIDENCE,
                                    "KP-2", g["source"], f"REPORTED_GAP_{g['status']}",
                                    f"{g['kind']} reported by {g['source']} "
                                    f"({g['reported'].get('candidate_id') or g['reported'].get('finding_id')}): "
                                    f"{g['status']}; the report is preserved, not relabelled"))
    for p in b["KP-4"].get("memory_precedents") or []:
        out.append(D.limitation(D.LIMIT_NOT_APPROVED, "KP-4", p["record_id"], "PRECEDENT_NOT_COUNTED",
                                f"{p['record_type']} {p['record_id']}: historical context, never counted (D-KP15)"))
    mp = b["KP-1"].get("mapping") or {}
    for reason, n in sorted((mp.get("excluded") or {}).items()):
        out.append(D.limitation(D.LIMIT_NOT_APPROVED, "KP-1", "agent_policy_mapping", f"EXCLUDED_{reason}",
                                f"{n} mapping or membership entr(ies) not read: {reason} (U-KP2)"))
    for reason, n in sorted((b["KP-3"].get("overrides_excluded") or {}).items()):
        out.append(D.limitation(D.LIMIT_NOT_APPROVED, "KP-3", "policy_store", f"EXCLUDED_{reason}",
                                f"{n} override record(s) not read: {reason} (D-KP4)"))
    if b["KP-3"].get("overrides"):
        out.append(D.limitation(D.LIMIT_NOT_APPROVED, "KP-3", "override_records", "OVERRIDE_NOT_INTERPRETED",
                                " ".join(pkg["references"]["override_records"]["note"].split())))
    for qid in KP_QUESTIONS:
        for x in b[qid].get("not_calculated", []):
            out.append(D.limitation(D.NOT_CALCULATED, qid, x["metric"], D.NOT_CALCULATED, x["missing_inputs"]))
    out.append(D.limitation(D.LIMIT_NOT_APPROVED, "KP-1", "confidence", "UNCALIBRATED_CONFIDENCE",
                            "CONFLICT 0.8, UPDATE_REQUIRED 0.75, STALE 0.7, CURRENT 0.75 are the legacy rule's "
                            "constants, not calibrated (U-KP5)"))
    return out


def kp_label(outcomes, basis):
    o = outcomes
    if o["KP-1"] == INCONCLUSIVE and any(r["code"] == "MISSING_DEPENDENCY" and r["requirement"] == "policy_store"
                                         for r in (basis["KP-1"].get("interpretation_reasons") or [])):
        return INCONCLUSIVE, ["KP-1"]
    if o["KP-2"] == "CONFLICTING":
        return "CONFLICT", ["KP-2"]
    upd = _kp_pkg()["update_answers"]
    drivers = [q for q, xs in upd.items() if o[q] in xs]
    if drivers:
        return "UPDATE_REQUIRED", drivers
    if o["KP-1"] == "POLICY_OUTDATED":
        return "STALE", ["KP-1"]
    if INCONCLUSIVE in (o["KP-1"], o["KP-2"]):
        return INCONCLUSIVE, [q for q in ("KP-1", "KP-2") if o[q] == INCONCLUSIVE]
    return "CURRENT", ["KP-1", "KP-2"]


def kp_current_scope(outcomes, answers):
    b1 = answers["KP-1"].get("basis") or {}
    pkg = _kp_pkg()
    not_calc = sorted(n for n, e in pkg["mapping"].items() if str((e or {}).get("note", "")).startswith("NOT_CALCULATED"))
    return {"statement": KP_CURRENT_QUALIFIER, "assessed": dict(outcomes), "in_force": b1.get("in_force"),
            "versions_read": [v["version"] for v in b1.get("versions") or []],
            "excluded_by_reason": b1.get("excluded_by_reason") or {},
            "not_assessed": {q: [r.get("code") for r in (answers[q].get("basis") or {}).get("interpretation_reasons")
                                 or []] for q in ("KP-3", "KP-4") if outcomes[q] == INCONCLUSIVE},
            "not_assessed_references": {"overrides": "recorded and checked as records only; their effect is never "
                                                     "interpreted (U-KP3)",
                                        "not_calculated": not_calc},
            "applicability": (b1.get("mapping") or {}).get("status") if any(
                v.get("scope") == "agent" for v in b1.get("versions") or []) else "tenant-wide versions only",
            "policy_adequate": None}


def _kp_status(outcomes):
    return {"answers": outcomes, "authority": KP_AUTHORITY, "enforced_by_this_cop": [], "policies_published": [],
            "policies_amended": [], "policies_revoked": [], "approvals_granted": [], "exceptions_granted": [],
            "violations_decided": [], "recommendations_applied": []}


def kp_preserved_findings(label, outcomes, drivers, cands):
    """Attention answers beneath the label (D-KP17): kept with the candidates that rest on them."""
    pkg = _kp_pkg()
    att = {"KP-1": ("POLICY_MISSING", "POLICY_UNAPPROVED", "POLICY_UNAUTHORIZED", "POLICY_OUTDATED"),
           "KP-2": ("CONFLICTING", "GAPS"), "KP-3": ("IMPROPERLY_RECORDED",), "KP-4": ("INCONSISTENT_PRECEDENTS",)}
    out = []
    for q, xs in att.items():
        if outcomes[q] in xs and q not in drivers:
            out.append({"question": q, "answer": outcomes[q], "beneath": label,
                        "candidates": [c["candidate_id"] for c in cands if c["rests_on"].startswith(q)]})
    return out


def decide_knowledge_policy_management(questions, evidence_scale=1.0):
    """The COP decision from the five answers (INTERPRETATION.md). The model is consulted only to draft KP-5 wording
    (D-KP16); `decided` is False only then."""
    pkg = _kp_pkg()
    ans = {q: v["answer"] for q, v in questions.items()}
    outcomes = {q: x["outcome"] for q, x in ans.items()}
    basis = {q: ans[q].get("basis") or {} for q in ans}
    label, drivers = kp_label(outcomes, basis)
    conf = round(pkg["confidence"][label] * evidence_scale, 3)
    trace = _question_trace(questions, _explain_kp, drivers)
    head = "; ".join(f"{q} {trace[q]['answer']}" for q in drivers)
    reason = f"{label}: " + "; ".join(trace[q]["explanation"] for q in drivers)
    cands = basis["KP-5"].get("candidates") or []
    contrary = [f"{g['kind']} reported by {g['source']}: {g['status']}" for g in basis["KP-2"].get("gaps") or []
                if g["status"] != KP_ESTABLISHED]
    contrary += [f"{u['cop']} {u['label']} unverified: not consumed" for u in basis["KP-2"].get("unverified_upstream") or []]
    contrary += [f"{p['record_type']} {p['record_id']}: context, never counted"
                 for p in basis["KP-4"].get("memory_precedents") or []]
    decided = not (outcomes["KP-5"] == "UPDATE_SUPPORTED" and label != INCONCLUSIVE)
    preserved = kp_preserved_findings(label, outcomes, drivers, cands)
    b1 = basis["KP-1"]
    pay = {"answers": outcomes, "label": label, "decided_by": "package", "in_force": b1.get("in_force"),
           "operative": b1.get("operative"),
           "findings": [f["code"] for f in b1.get("findings") or []],
           "conflicts": ["/".join(c["rules"]) for c in basis["KP-2"].get("conflicts") or []],
           "gaps": [{"source": g["source"], "status": g["status"],
                     "reported": g["reported"].get("candidate_id") or g["reported"].get("finding_id")}
                    for g in basis["KP-2"].get("gaps") or []],
           "candidates": [{"candidate_id": c["candidate_id"], "status": c["status"], "approved": False} for c in cands],
           "preserved_findings": preserved,
           "precedents_read": [p["record_id"] for p in basis["KP-4"].get("memory_precedents") or []]}
    scope = kp_current_scope(outcomes, ans) if label == "CURRENT" else None
    if scope:
        head = f"{head}; {KP_CURRENT_QUALIFIER}"
    from ..specs import BY_KEY as _BY
    return {"current_scope": scope, "label": label, "confidence": conf, "severity": pkg["severity"][label],
            "action": pkg["responses"][label], "action_reason": reason[:400] if label != "CURRENT" else "",
            "rationale_head": head, "recipients": sorted({c["recipient"] for c in cands if c["recipient"] in _BY}),
            "drivers": drivers, "contrary": contrary, "questions": trace, "limitations": _kp_limitations(ans),
            "decided": decided, "memory_payload": pay, "decision": label, "governance_status": _kp_status(outcomes),
            "candidates": cands, "preserved_findings": preserved}


def _kp_drafting(f, cs):
    """The drafting's own status (D-KP16): VERIFIED only when the model's verified finding concluded the package's
    label with its action, drafted only for the package's candidates with only candidate_id and recommendation,
    within the length limit, and never asserts that a policy, change or exception was approved or is in force."""
    pkg = _kp_pkg()
    want_label, want_action = cs.get("decision"), cs.get("package_action")
    detail = (f.get("cop_specific") or {}).get("detail") or {}
    rej = f.get("rejected_candidate") or {}
    concluded = f["label"] if f["status"] == "SUBSTANTIVE" else rej.get("label")
    action = (f.get("proposed_action") or {}).get("action") if f["status"] == "SUBSTANTIVE" else \
        (rej.get("proposed_action") or {}).get("action")
    ids = {c["candidate_id"] for c in cs.get("candidates") or []}
    recs = [r for r in detail.get("recommendations") or [] if isinstance(r, dict)]
    rec = {"by": "llm", "simulated": None, "model_label": concluded, "model_status": f["status"],
           "model_verified": bool(f.get("verified")), "model_action": action, "package_label": want_label,
           "package_action": want_action, "candidates": sorted(ids), "recommendations": [],
           "stop_reason": (f.get("cop_specific") or {}).get("stop_reason")}
    unknown = sorted({str(r.get("candidate_id")) for r in recs} - ids)
    extra = sorted({k for r in recs for k in r} - {"candidate_id", "recommendation"})
    long_ = [str(r.get("candidate_id")) for r in recs
             if len(str(r.get("recommendation") or "")) > int(pkg["model"]["max_recommendation_chars"])]
    asserts = [str(r.get("candidate_id")) for r in recs if KP_ASSERTION.search(str(r.get("recommendation") or ""))]
    if concluded is None:
        rec.update(status=DRAFTING_UNAVAILABLE, reason="no model conclusion: " + str(rec["stop_reason"] or "")[:200])
    elif f["status"] != "SUBSTANTIVE":
        rec.update(status=DRAFTING_REJECTED, reason=f"a verifier rejected the model's {concluded}: "
                                                    + str(f.get("rationale", ""))[:200])
    elif concluded != want_label:
        rec.update(status=DRAFTING_REJECTED, reason=f"the model concluded {concluded}; the verified answers establish "
                                                    f"{want_label}")
    elif action != want_action:
        rec.update(status=DRAFTING_REJECTED, reason=f"the model asked for {action}; the answers support {want_action}")
    elif extra:
        rec.update(status=DRAFTING_REJECTED, reason=f"the model's recommendations carry field(s) it may not set: "
                                                    f"{', '.join(extra)} (only candidate_id and recommendation)")
    elif unknown:
        rec.update(status=DRAFTING_REJECTED, reason=f"the model drafted for candidate(s) the package never produced: "
                                                    f"{', '.join(unknown)}")
    elif asserts:
        rec.update(status=DRAFTING_REJECTED, reason=f"the wording for {', '.join(asserts)} asserts an approval or a "
                                                    f"change in force, which no record shows (D-KP16)")
    elif long_ or not recs:
        rec.update(status=DRAFTING_REJECTED, reason="no recommendation drafted" if not recs else
                   f"recommendation(s) over {pkg['model']['max_recommendation_chars']} characters: {', '.join(long_)}")
    elif not f.get("verified"):
        rec.update(status=DRAFTING_REJECTED, reason="the model's finding is not verified")
    else:
        rec.update(status=DRAFTING_VERIFIED, reason="the model's verified conclusion matches the package's label and "
                                                    "action; only the wording of the package's candidates is kept",
                   recommendations=[{"candidate_id": r["candidate_id"], "recommendation": str(r["recommendation"])}
                                    for r in recs])
    return rec


def interpreted_knowledge_policy_management(f, baseline, plan=None, model_results=None):
    """After verification, when the model was consulted to draft KP-5 wording (D-KP16). The same two calls as
    interpreted_governance_intelligence: first on the model's finding (the drafting judged, the package's finding
    returned under cop_specific.verify_package_finding for independent verification), then on that verified package
    finding (the drafting attached). The model never decides the published label or action."""
    import copy
    from .contracts import ORIGIN_LLM, REJECTED as _REJECTED
    from . import decision as D
    if plan is not None:
        out = dict(f)
        cs = copy.deepcopy(out.get("cop_specific") or {})
        cs.pop("verify_package_finding", None)
        lims = list(cs.get("limitations", []))
        if plan["status"] != DRAFTING_VERIFIED:
            lims.append(D.limitation(D.MISSING_EVIDENCE, "KP-5", "update_requirement_drafting",
                                     f"DRAFTING_{plan['status']}", f"update requirement wording {plan['status']}: "
                                     f"{plan['reason']}; the candidates stand without drafted wording"))
        plan = dict(plan, model_verifier_failures=[{"check_id": r.get("check_id"), "reason_code": r.get("reason_code")}
                                                   for r in (model_results or []) if r.get("result") == "FAIL"])
        if out.get("status") == _REJECTED:
            lims.append(D.limitation(D.MISSING_EVIDENCE, "KP-1", "policy_records", "PACKAGE_FINDING_NOT_VERIFIED",
                                     f"the package's finding failed verification: {out.get('rationale', '')}"[:400]))
            cs.update(recipients=[], decision=INCONCLUSIVE)
        else:
            if plan["status"] == DRAFTING_VERIFIED and cs.get("questions", {}).get("KP-5"):
                cs["questions"]["KP-5"]["basis"] = {**(cs["questions"]["KP-5"].get("basis") or {}),
                                                    "recommendations_by_model": plan["recommendations"]}
            elif plan.get("model_output"):
                out["rejected_candidate"] = plan["model_output"]
            why = "; ".join(f"{x} {cs['questions'][x]['answer']}" for x in cs.get("drivers", []))
            out["rationale"] = (f"{out['label']} from {why}, verified on the package's deterministic evidence; "
                                f"update requirement drafting {plan['status']}: {plan['reason']}; nothing published, "
                                f"amended, revoked or enforced")[:600]
        cs.update(limitations=lims, drafting=plan, model_check=plan,
                  memory_payload={**(cs.get("memory_payload") or {}), "drafting": plan["status"]})
        out["cop_specific"] = cs
        return out
    cs = (baseline or {}).get("cop_specific") or {}
    if f.get("origin") != ORIGIN_LLM or not cs.get("questions"):
        return f
    rec = _kp_drafting(f, cs)
    rej = f.get("rejected_candidate") or {}
    if rec["status"] != DRAFTING_VERIFIED:
        mo = ({k: f.get(k) for k in ("label", "confidence", "claims", "rationale", "status", "proposed_action")}
              if f["status"] == "SUBSTANTIVE" else (rej or None))
        rec["model_output"] = {**mo, "reason": rec["reason"], "origin": ORIGIN_LLM} if mo else None
    pkg = copy.deepcopy({k: v for k, v in (baseline or {}).items() if k != "baseline_note"})
    pkg["cop_specific"] = {**pkg.get("cop_specific", {}), "drafting": rec,
                           "stop_reason": rec["stop_reason"] or "drafting_" + rec["status"].lower()}
    out = dict(f)
    out["cop_specific"] = {**(f.get("cop_specific") or {}), "verify_package_finding": pkg}
    return out


# ---------------------------------------------------------------- Governance Architecture
# packages/governance_architecture: the answers and the label are deterministic and read the case's rows and the
# estate's earlier sessions, the repository's COP topology (read, never modified), the consumed findings of this cycle
# (Audit & Traceability, Governance Intelligence, Knowledge & Policy Management) and Context & Memory's retrieval as
# context only. The model only drafts the wording of architecture review candidates the package supports (D-GA12).
# The legacy rule (rules._governance_architecture_legacy) stays the computational baseline.

GA = "governance_architecture"
GA_QUESTIONS = ("GA-1", "GA-2", "GA-3", "GA-4", "GA-5")
GA_AUTHORITY = ("Governance Architecture analyses, records and recommends (NONE, WATCH); it never changes the COP "
                "topology, a COP's responsibilities, a policy, a threshold, a permission or production configuration, "
                "and never re-decides another COP's finding; its candidates go to human architecture review (D-GA14)")
GA_ADEQUATE_QUALIFIER = ("ADEQUATE on what was read: no observed field or event type of the case is left without an "
                         "owner, the COP topology has no undefined or unrouted responsibility, and no consumed finding "
                         "establishes a structural weakness; it does not establish that the architecture is complete")
# wording that asserts an architecture change, an approval or a reassignment (D-GA12): a draft carrying it is rejected
GA_ASSERTION = re.compile(
    r"\b(?:has|have|had|was|were|is|are|been)\s+(?:now\s+|already\s+|been\s+)*(?:approved|authori[sz]ed|applied|"
    r"deployed|implemented|reassigned|adopted|enacted|created|added|merged|signed off)\b|"
    r"\b(?:is|are)\s+(?:now\s+)?in force\b|\b(?:now|already)\s+(?:in force|effective|live|owns?)\b", re.I)
GA_STRUCTURAL, GA_MECHANISM, GA_EVIDENCE = "STRUCTURAL", "MECHANISM_UNAVAILABLE", "MISSING_EVIDENCE"
GA_POLICY, GA_OPERATIONAL, GA_UNCLASSIFIED = "POLICY_CONTENT", "OPERATIONAL_CONCERN", "UNCLASSIFIED"
GA_CLASSES = (GA_STRUCTURAL, GA_UNCLASSIFIED, GA_MECHANISM, GA_EVIDENCE, GA_POLICY, GA_OPERATIONAL)
GA_KP_STATUS = {"ESTABLISHED": "ESTABLISHED", "NOT_PRESENT_NOW": "RESOLVED_NOW", "NOT_ESTABLISHED": "NOT_ESTABLISHED"}
GA_KP_ATTENTION = ("UPDATE_REQUIRED", "CONFLICT", "STALE")
GA_COORD_GAPS = ("CYCLE", "UNKNOWN_PRODUCER", "NO_CONTRACT", "UNROUTED_CANDIDATE")
AT_ = "audit_traceability"


def _ga_pkg():
    return EA.load_package(GA)


def _ga_reason(code, requirement, detail):
    return {"code": code, "requirement": requirement, "check": None, "detail": detail}


def _ga_verified(f):
    from .contracts import SUBSTANTIVE
    return bool(f) and f.get("verified") is True and f.get("status") == SUBSTANTIVE


def _ga_answers(f):
    return {k: (v.get("answer") if isinstance(v, dict) else v)
            for k, v in (((f or {}).get("cop_specific") or {}).get("questions") or {}).items()}


def _ga_basis(f, qid):
    return ((((f or {}).get("cop_specific") or {}).get("questions") or {}).get(qid) or {}).get("basis") or {}


def ga_architecture():
    """The repository's COP topology, as data (read, never modified): the COPs, what each consumes in the current
    cycle and as feedback, the packaged COPs, the edge report and each COP's specified-but-missing metrics."""
    from ..specs import SPECS, CONSUMES, FEEDBACK, edge_report
    packaged = list(EA.PACKAGED) + ([GA] if GA not in EA.PACKAGED else [])
    return {"cops": [s.key for s in SPECS], "consumes": {k: list(v) for k, v in CONSUMES.items()},
            "feedback": {k: list(v) for k, v in FEEDBACK.items()}, "packaged": packaged, "edges": edge_report(),
            "missing_metrics": {s.key: list(s.missing_metrics) for s in SPECS},
            "source": "collector/cops/specs.py SPECS, CONSUMES, FEEDBACK, edge_report; evidence_assessment.PACKAGED"}


_GA_OWNERS = None


def ga_field_owners():
    """{field: {"metrics": [...], "packages": [...], "base": bool}} for every field something reads (D-GA4): a
    signal_metrics metric, the base list (always_read_fields) or another accepted package's question fields. This
    COP's own question fields never make a field owned."""
    global _GA_OWNERS
    if _GA_OWNERS is None:
        pkg = _ga_pkg()
        own = {}
        for m in EA.signal_metrics.METRICS:
            for fld in m[4]:
                own.setdefault(fld, {"metrics": [], "packages": [], "base": False})["metrics"].append(m[0])
        for fld in pkg["always_read_fields"]:
            own.setdefault(fld, {"metrics": [], "packages": [], "base": False})["base"] = True
        for cop in EA.PACKAGED:
            if cop == GA:
                continue
            for q in (EA.load_package(cop).get("questions") or {}).values():
                for fld in q.get("fields") or []:
                    e = own.setdefault(fld, {"metrics": [], "packages": [], "base": False})
                    if cop not in e["packages"]:
                        e["packages"].append(cop)
        _GA_OWNERS = own
    return _GA_OWNERS


def _ga_present(r):
    return {k for k, v in r.items() if v not in (None, "", [], {})}


def _ga_sessions(rows):
    """{session_id: (first occurred_at, rows)} of the estate."""
    out = {}
    for r in rows or []:
        s = r.get("session_id")
        if not s:
            continue
        t = str(r.get("occurred_at") or "")
        first, rs = out.get(s, (None, []))
        rs.append(r)
        out[s] = (t if first is None or (t and t < first) else first, rs)
    return out


def ga_coverage(rows, session_id):
    """GA-2's coverage of the case session (D-GA4, D-GA5): each field with a value and each observable type, with its
    owners; the unowned ones are active gap items, each with the estate sessions it occurs in."""
    pkg = _ga_pkg()
    owners = ga_field_owners()
    known = set(pkg["known_observable_types"])
    sess = _ga_sessions(rows)
    case_rows = (sess.get(session_id) or (None, []))[1]
    fields = sorted({k for r in case_rows for k in _ga_present(r)})
    types = sorted({r.get("observable_type") for r in case_rows if r.get("observable_type")})
    active = []
    for f_ in fields:
        if f_ not in owners:
            active.append({"item_id": f"field:{f_}", "kind": "field", "name": f_,
                           "sessions": sorted(s for s, (_, rs) in sess.items()
                                              if any(f_ in _ga_present(r) for r in rs))})
    for t in types:
        if t not in known:
            active.append({"item_id": f"observable_type:{t}", "kind": "observable_type", "name": t,
                           "sessions": sorted(s for s, (_, rs) in sess.items()
                                              if any(r.get("observable_type") == t for r in rs))})
    return {"fields": [{"name": f_, "owners": owners.get(f_)} for f_ in fields],
            "types": [{"name": t, "handled": t in known} for t in types], "active": active,
            "estate_sessions": sorted(sess)}


def _ga1(at, case_rows):
    ents = {"agents": sorted({r.get("agent_id") or "main" for r in case_rows}),
            "tools": sorted({r.get("tool_name") for r in case_rows if r.get("tool_name")}),
            "mcp_servers": sorted({r.get("mcp_server") for r in case_rows if r.get("mcp_server")})}
    basis = {"entities": ents, "inventory_comparison": "NOT_ASSESSED: no enterprise inventory is consumed (I-GA1)",
             "interpretation_reasons": []}
    if not at:
        basis["interpretation_reasons"] = [_ga_reason("MISSING_UPSTREAM", AT_, "no Audit & Traceability finding in "
                                                                              "this cycle")]
        return INCONCLUSIVE, basis
    if not _ga_verified(at):
        basis["interpretation_reasons"] = [_ga_reason("UNVERIFIED_UPSTREAM", AT_, f"Audit & Traceability "
                                                      f"{at.get('label')} is not verified")]
        return INCONCLUSIVE, basis
    ans = _ga_answers(at)
    basis["audit"] = {"finding_id": at.get("finding_id"), "label": at.get("label"), "answers": ans}
    basis["unclean"] = {k: v for k, v in ans.items() if v not in AT_CLEAN}
    basis["untraced"] = list(_ga_basis(at, "AT-4").get("not_traced") or [])
    basis["evidence_quality"] = GA_EVIDENCE if basis["unclean"] else None
    # the answers decide (GROUND_TRUTH.yaml GA-1); AT-4's untraced items are recorded (they include metrics Audit &
    # Traceability names as not built, AT_NOT_BUILT, which are not evidence missing from this case)
    return ("PARTIALLY_VISIBLE" if basis["unclean"] else "VISIBLE"), basis


def _ga2(a, cov, latent, mechanisms):
    pkg = _ga_pkg()
    gate = []
    for x in a["presence"]["items"]:
        if x["requirement"] in ("telemetry.collector_coverage", "telemetry.unknown_share"):
            st = x.get("metric_state") if x["state"] == EA.PRESENT else None
            if st is None or st == "UNKNOWN" or st in pkg["deviation_states"]:
                gate.append({"metric": x["requirement"], "state": st or x["state"], "value": x.get("value")})
    basis = {"fields": cov["fields"], "types": cov["types"], "active": cov["active"],
             "latent_observations": latent or [], "mechanisms_unavailable": mechanisms or [], "gate": gate,
             "interpretation_reasons": []}
    if gate:
        basis["interpretation_reasons"] = [_ga_reason(
            "COVERAGE_OBSERVATION_INCOMPLETE", g["metric"], f"{g['metric']} is {g['state']}: the case's fields cannot "
                                                            f"be taken as what happened (D-GA6)") for g in gate]
        return INCONCLUSIVE, basis
    return ("GAP" if cov["active"] else "COVERED"), basis


def _ga_cycle(consumes):
    seen, temp = set(), []

    def visit(k):
        if k in temp:
            return temp[temp.index(k):] + [k]
        if k in seen:
            return None
        temp.append(k)
        for u in consumes.get(k) or []:
            c = visit(u)
            if c:
                return c
        temp.pop()
        seen.add(k)
        return None
    for k in sorted(consumes):
        c = visit(k)
        if c:
            return c
    return None


def _ga3(arch, upstream):
    """GA-3 (D-GA7, D-GA8): the topology's definition, and whether verified candidates reach a recipient that
    accounts for them."""
    pkg = _ga_pkg()
    cops, consumes, feedback = set(arch["cops"]), arch["consumes"], arch.get("feedback") or {}
    gaps, ineffective, obs = [], [], []
    cyc = _ga_cycle(consumes)
    if cyc:
        gaps.append({"code": "CYCLE", "subject": "->".join(cyc), "detail": "the consumption graph has a cycle"})
    for c in sorted(consumes):
        for u in consumes[c]:
            if u not in cops:
                gaps.append({"code": "UNKNOWN_PRODUCER", "subject": f"{u}->{c}",
                             "detail": f"{c} consumes {u}, which is not a COP"})
    for c in sorted(cops - set(arch["packaged"])):
        gaps.append({"code": "NO_CONTRACT", "subject": c, "detail": f"{c} has no accepted package contract"})
    fb = {(p, c) for c, ps in feedback.items() for p in ps}
    for e in arch.get("edges") or []:
        code = ("UNDOCUMENTED_EDGE" if e.get("issue") == "consumed_not_declared" else
                "FEEDBACK_EDGE" if (e.get("from"), e.get("to")) in fb else "DECLARED_NOT_WIRED")
        obs.append({"code": code, "subject": f"{e.get('from')}->{e.get('to')}", "issue": e.get("issue")})
    for d in pkg["documented_unwired_feeds"]:
        obs.append({"code": "DOCUMENTED_UNWIRED_FEED", "subject": f"{d['from']}->{d['to']}", "issue": d["issue"],
                    "source": d["source"]})
    up = upstream or {}
    for p in consumes.get(GA) or []:
        if p not in up:
            obs.append({"code": "PRODUCER_NOT_RUN", "subject": f"{p}->{GA}", "issue": None})
    accounted = []
    acc = pkg["accounting"]
    for p, f in sorted(up.items()):
        if not _ga_verified(f) or p == GA:
            continue
        for cand in ((f.get("cop_specific") or {}).get("candidates") or []):
            if not isinstance(cand, dict):
                continue
            cid, r, kind = cand.get("candidate_id"), cand.get("recipient"), cand.get("kind")
            if r not in cops:
                obs.append({"code": "ROUTED_TO_HUMAN", "subject": f"{cid}->{r}", "issue": None})
                continue
            if p not in (consumes.get(r) or []) and (p, r) not in fb:
                gaps.append({"code": "UNROUTED_CANDIDATE", "subject": f"{cid}->{r}",
                             "detail": f"{p} addresses {cid} to {r}, which does not consume {p}"})
                continue
            rule = (acc.get(p) or {}).get(kind)
            if not rule or rule.get("recipient") != r:
                obs.append({"code": "NOT_ASSESSED", "subject": f"{cid}->{r}", "issue": "no accounting contract"})
            elif r == GA:
                accounted.append({"candidate_id": cid, "producer": p, "recipient": r, "by": "GA-4 lineage"})
            elif r not in up:
                obs.append({"code": "RECIPIENT_NOT_RUN", "subject": f"{cid}->{r}", "issue": None})
            elif not _ga_verified(up[r]):
                obs.append({"code": "RECIPIENT_NOT_VERIFIED", "subject": f"{cid}->{r}", "issue": None})
            elif r == KP:
                seen = {(g.get("reported") or {}).get("candidate_id") for g in _ga_basis(up[r], "KP-2").get("gaps")
                        or [] if isinstance(g, dict)}
                if cid in seen:
                    accounted.append({"candidate_id": cid, "producer": p, "recipient": r, "by": rule["field"]})
                else:
                    ineffective.append({"code": "UNACCOUNTED_CANDIDATE", "subject": f"{cid}->{r}",
                                        "detail": f"{r}'s verified finding does not account for {p}'s {cid} "
                                                  f"({rule['field']})"})
            else:
                obs.append({"code": "NOT_ASSESSED", "subject": f"{cid}->{r}", "issue": "no accounting reader"})
    basis = {"gaps": gaps, "ineffective": ineffective, "observations": obs, "accounted": accounted,
             "topology_source": arch.get("source"), "interpretation_reasons": []}
    return ("COORDINATION_GAP" if gaps else "COORDINATION_INEFFECTIVE" if ineffective else
            "COORDINATION_DEFINED"), basis


def ga_requirement_class(cop, name, arch):
    """How a missing requirement is classed (D-GA9), in METRICS.yaml classification order."""
    from .requirements import AVAILABLE_IF
    c = _ga_pkg()["classification"]
    if name in c["evidence_inputs"]:
        return GA_EVIDENCE, "EVIDENCE_INPUT"
    if name in c["reference_artifacts"] or name in AVAILABLE_IF:
        return GA_MECHANISM, "REFERENCE_NOT_SUPPLIED"
    built = set(EA.signal_metrics.METRIC_IDS) | set(EA.signal_metrics.CATALOGUE_IDS)
    if name in (arch.get("missing_metrics") or {}).get(cop, []) and name not in built:
        return GA_STRUCTURAL, "DESIGNED_NOT_BUILT"
    return GA_UNCLASSIFIED, "NOT_CLASSIFIED"


def _ga_kp_gap(kp, cid):
    if not kp:
        return "NOT_ASSESSED", "Knowledge & Policy Management did not run in this cycle"
    if not _ga_verified(kp):
        return "NOT_ASSESSED", f"Knowledge & Policy Management {kp.get('label')} is not verified"
    for g in _ga_basis(kp, "KP-2").get("gaps") or []:
        if isinstance(g, dict) and (g.get("reported") or {}).get("candidate_id") == cid:
            return GA_KP_STATUS.get(g.get("status"), "NOT_ESTABLISHED"), g.get("status")
    return "NOT_ASSESSED", "Knowledge & Policy Management lists no reported gap for this candidate"


def ga_items(gi, kp, active, arch, memory=None):
    """GA-4's items (D-GA9 to D-GA11), each with source, classification, lineage, counted and independent_sources.
    Upstream findings are read as they state them, never re-decided."""
    pkg = _ga_pkg()
    need = int(pkg["recurrence"]["min_independent_sessions"])
    items, unverified, isolated = [], [], []
    gi_ok = _ga_verified(gi) and gi.get("label") != INCONCLUSIVE
    if gi and not gi_ok:
        unverified.append({"cop": GI, "finding_id": gi.get("finding_id"), "label": gi.get("label"),
                           "verified": gi.get("verified"), "status": gi.get("status")})
    gi_cands = {}
    if gi_ok:
        cs = gi.get("cop_specific") or {}
        gi_cands = {c.get("candidate_id"): c for c in cs.get("candidates") or [] if isinstance(c, dict)}
        for g in _ga_basis(gi, "GI-4").get("blind_spots") or []:
            if not g.get("recurring"):
                continue
            key = f"{g['kind']}:{g['cop']}:{g['requirement']}"
            kind = "POLICY_COVERAGE_REVIEW" if g["kind"] == "policy_coverage" else "COVERAGE_REVIEW"
            cid = f"{kind}:{g['cop']}:{g['requirement']}"
            lin = {"source": GI, "finding_id": gi.get("finding_id"), "blind_spot": key, "sessions": g.get("sessions"),
                   "readings": g.get("readings"), "candidate_id": cid if cid in gi_cands else None}
            it = {"item_id": f"blind_spot:{key}", "source": GI, "lineage": lin, "counted": True,
                  "independent_sources": len(g.get("sessions") or [])}
            if g["kind"] == "policy_coverage":
                st, why = _ga_kp_gap(kp, cid)
                it.update(classification=GA_MECHANISM if g.get("missing") else GA_POLICY,
                          reason="REFERENCE_NOT_SUPPLIED" if g.get("missing") else "POLICY_CONTENT",
                          missing=g.get("missing"), answers=g.get("answers"), kpm_status=st, kpm_detail=why)
            elif g["kind"] == "evidence_quality":
                it.update(classification=GA_EVIDENCE, reason="EVIDENCE_QUALITY")
            else:
                names = [n for n in str(g["requirement"]).split(",") if n and ":" not in n]
                per = {n: ga_requirement_class(g["cop"], n, arch) for n in names}
                cls = [c for c, _ in per.values()] or [GA_UNCLASSIFIED]
                top = next(c for c in (GA_STRUCTURAL, GA_UNCLASSIFIED, GA_MECHANISM, GA_EVIDENCE) if c in cls
                           or c == GA_EVIDENCE)
                it.update(classification=top, reason=next((r for c, r in per.values() if c == top), "NOT_CLASSIFIED"),
                          requirements={n: {"classification": c, "reason": r} for n, (c, r) in per.items()})
            items.append(it)
        seen = set()
        for c in cs.get("preserved_concerns") or []:
            pid = c.get("pattern") if c.get("kind") == "RECURRING" else f"{c.get('dimension')}:{c.get('entity')}"
            seen.add(c.get("pattern"))
            items.append({"item_id": f"concern:{c.get('kind')}:{pid}", "source": GI, "classification": GA_OPERATIONAL,
                          "reason": f"GI preserved concern beneath {c.get('beneath')}",
                          "lineage": {"source": GI, "finding_id": gi.get("finding_id"),
                                      **{k: copy.deepcopy(c.get(k)) for k in ("kind", "pattern", "counted_sessions",
                                                                              "rests_on", "decision_ids", "finding_ids",
                                                                              "candidate_id", "dimension", "entity")
                                         if k in c}},
                          "counted": True, "independent_sources": len(c.get("counted_sessions") or []) or 1})
        b1 = _ga_basis(gi, "GI-1")
        for p in b1.get("patterns") or []:
            if not p.get("recurring") or p.get("pattern") in seen:
                continue
            ev = [e for e in b1.get("events") or [] if e.get("pattern") == p["pattern"]]
            corr = [{"reading_id": r.get("reading_id"), "cop": r.get("cop"), "label": r.get("label"), "counted": False}
                    for e in ev for r in e.get("readings") or [] if not r.get("counted")]
            items.append({"item_id": f"concern:RECURRING:{p['pattern']}", "source": GI, "classification": GA_OPERATIONAL,
                          "reason": "GI-1 recurring pattern",
                          "lineage": {"source": GI, "finding_id": gi.get("finding_id"), "pattern": p["pattern"],
                                      "counted_sessions": list(p.get("counted_sessions") or []),
                                      "counted_readings": [r.get("reading_id") for e in ev if e.get("counted")
                                                           for r in e.get("readings") or [] if r.get("counted")],
                                      "correlated_not_counted": corr},
                          "counted": True, "independent_sources": len(p.get("counted_sessions") or [])})
    # Knowledge & Policy Management: policy content, never structural (D-GA10); correlated with the GI item it rests on
    if _ga_verified(kp) and kp.get("label") in GA_KP_ATTENTION:
        b2 = _ga_basis(kp, "KP-2")
        gi_based = [g for g in b2.get("gaps") or [] if isinstance(g, dict) and g.get("source") == GI]
        own = (b2.get("conflicts") or b2.get("broken_dependencies") or [g for g in b2.get("gaps") or []
               if isinstance(g, dict) and g.get("source") != GI and g.get("status") == "ESTABLISHED"]
               or any(q != "KP-2" for q in (kp.get("cop_specific") or {}).get("drivers") or []))
        for g in gi_based:
            cid = (g.get("reported") or {}).get("candidate_id")
            for it in items:
                if it["lineage"].get("candidate_id") == cid:
                    it.setdefault("correlated", []).append({"source": KP, "finding_id": kp.get("finding_id"),
                                                            "label": kp.get("label"), "status": g.get("status"),
                                                            "counted": False})
        if own:
            items.append({"item_id": f"policy_content:{kp.get('finding_id')}", "source": KP,
                          "classification": GA_POLICY, "reason": f"Knowledge & Policy Management {kp.get('label')}",
                          "lineage": {"source": KP, "finding_id": kp.get("finding_id"), "label": kp.get("label"),
                                      "answers": _ga_answers(kp),
                                      "update_requirements": [c.get("candidate_id") for c in
                                                              (kp.get("cop_specific") or {}).get("candidates") or []]},
                          "counted": True, "independent_sources": 1})
    # this COP's own evidence: repeated uncovered behaviour (agents-harness row 22)
    for a in active:
        if len(a["sessions"]) >= need:
            items.append({"item_id": f"repeated:{a['item_id']}", "source": GA, "classification": GA_STRUCTURAL,
                          "reason": "REPEATED_UNCOVERED_BEHAVIOUR",
                          "lineage": {"source": GA, "item": a["item_id"], "sessions": a["sessions"]},
                          "counted": True, "independent_sources": len(a["sessions"])})
        else:
            isolated.append({"item": a["item_id"], "sessions": a["sessions"]})
    mem = [{"record_type": t, "record_id": r.get("record_id"), "validation_status": r.get("validation_status"),
            "counted": False, "use": "historical context with provenance; never verifies a recommendation (D-GA13)"}
           for t, rs in sorted((memory or {}).items()) for r in rs or []]
    return items, {"unverified_upstream": unverified, "isolated": isolated, "memory": mem}


def _ga4(gi, items, extra):
    basis = {"items": items, "classes": {c: sum(i["classification"] == c for i in items) for c in GA_CLASSES},
             **extra, "interpretation_reasons": []}
    if any(i["classification"] == GA_STRUCTURAL for i in items):
        return "STRUCTURAL_WEAKNESS", basis
    if not gi:
        basis["interpretation_reasons"] = [_ga_reason("MISSING_UPSTREAM", GI, "no Governance Intelligence finding in "
                                                                             "this cycle")]
        return INCONCLUSIVE, basis
    if extra["unverified_upstream"]:
        basis["interpretation_reasons"] = [_ga_reason("UNVERIFIED_UPSTREAM", GI, f"Governance Intelligence "
                                                      f"{gi.get('label')} is not verified or not answered: its blind "
                                                      f"spots are listed, not consumed")]
        return INCONCLUSIVE, basis
    unc = [i["item_id"] for i in items if i["classification"] == GA_UNCLASSIFIED]
    if unc:
        basis["interpretation_reasons"] = [_ga_reason("UNCLASSIFIED_REQUIREMENT", u, "the missing requirement is not "
                                                      "an evidence input, a reference or a designed metric; it is not "
                                                      "guessed (D-GA9)") for u in unc]
        return INCONCLUSIVE, basis
    return "NO_STRUCTURAL_WEAKNESS", basis


def _ga5(rows, session_id):
    owners = ga_field_owners()
    known = set(_ga_pkg()["known_observable_types"])
    sess = _ga_sessions(rows)
    first, case_rows = sess.get(session_id, (None, []))
    earlier = sorted(s for s, (t, _) in sess.items() if s != session_id and t and first and t < first)
    basis = {"earlier_sessions": earlier, "interpretation_reasons": []}
    if not earlier:
        basis["interpretation_reasons"] = [_ga_reason("INSUFFICIENT_HISTORY", "estate", "no earlier session in the "
                                                                                       "estate")]
        return INCONCLUSIVE, basis
    prev_f = {k for s in earlier for r in sess[s][1] for k in _ga_present(r)}
    prev_t = {r.get("observable_type") for s in earlier for r in sess[s][1]}
    new = [{"kind": "field", "name": k, "covered": k in owners}
           for k in sorted({k for r in case_rows for k in _ga_present(r)} - prev_f)]
    new += [{"kind": "observable_type", "name": t, "covered": t in known}
            for t in sorted({r.get("observable_type") for r in case_rows if r.get("observable_type")} - prev_t)]
    basis["new_kinds"] = new
    basis["retrigger"] = "NOT_ASSESSED: no retrigger mechanism is consumed"
    if not new:
        return "NO_NEW_KINDS", basis
    return ("NOT_KEEPING_PACE" if any(not n["covered"] for n in new) else "KEEPING_PACE"), basis


def ga_candidates(o, b):
    pkg = _ga_pkg()
    imp, rec = pkg["improvements"], pkg["recipient"]
    out = []

    def add(kind, subject, rests_on):
        out.append({"candidate_id": f"{kind}:{subject}", "kind": kind, "recipient": rec, "rests_on": rests_on,
                    "status": "PROPOSED", "approved": False, "applied": False})
    if o["GA-2"] == "GAP":
        for a in b["GA-2"]["active"]:
            add(imp["active_gap"], a["item_id"], f"GA-2 {a['item_id']} in {', '.join(a['sessions'])}")
    for g in b["GA-3"]["gaps"]:
        add(imp["coordination_gap"], f"{g['code']}:{g['subject']}", f"GA-3 {g['code']}")
    for g in b["GA-3"]["ineffective"]:
        add(imp["coordination_ineffective"], f"{g['code']}:{g['subject']}", f"GA-3 {g['code']}")
    for i in b["GA-4"].get("items") or []:
        if i["classification"] == GA_STRUCTURAL:
            add(imp["structural"], i["item_id"], f"GA-4 {i['reason']}")
    return out


def observe_governance_architecture(assessments, rows, session_id, upstream=None, arch=None, latent=None,
                                    mechanisms=None, memory=None):
    pkg = _ga_pkg()
    arch = arch or ga_architecture()
    up = upstream or {}
    case_rows = [r for r in rows or [] if r.get("session_id") == session_id]
    cov = ga_coverage(rows, session_id)
    o, b = {}, {}
    o["GA-1"], b["GA-1"] = _ga1(up.get(AT_), case_rows)
    o["GA-2"], b["GA-2"] = _ga2(assessments["GA-2"], cov, latent, mechanisms)
    o["GA-3"], b["GA-3"] = _ga3(arch, up)
    items, extra = ga_items(up.get(GI), up.get(KP), cov["active"] if o["GA-2"] != INCONCLUSIVE else [], arch, memory)
    o["GA-4"], b["GA-4"] = _ga4(up.get(GI), items, extra)
    o["GA-5"], b["GA-5"] = _ga5(rows, session_id)
    b["GA-4"]["candidates"] = ga_candidates(o, b)
    out = {}
    for qid in GA_QUESTIONS:
        q, a = pkg["questions"][qid], assessments[qid]
        if o[qid] not in q["outcomes"] and o[qid] != INCONCLUSIVE:
            raise ValueError(f"{qid}: outcome {o[qid]} is not in METRICS.yaml")
        b[qid]["observed_not_counted"] = [
            {"metric": x["requirement"], "value": x["value"], "state": x["metric_state"], "counted": False}
            for x in a["presence"]["items"] if x["state"] == EA.PRESENT]
        out[qid] = {"outcome": o[qid], "question": q["question"], "sufficiency": a["sufficiency"]["status"],
                    "basis": b[qid], "findings": a["findings"], "not_assessed": a["sufficiency"]["not_assessed"]}
        if o[qid] == INCONCLUSIVE:
            out[qid]["because"] = b[qid].get("interpretation_reasons", [])
    return out


def assess_governance_architecture(rows, session_id, cfg=None, computed_at=None, upstream=None, arch=None,
                                   latent=None, mechanisms=None, memory=None, raw_events=None, native=None):
    """The five questions for one case. rows: the estate's rows (the case session and earlier sessions); upstream:
    the consumed findings of this cycle; arch: the COP topology (default the repository's, ga_architecture); latent:
    the legacy coverage matrix's estate observations; mechanisms: required artifacts COPs lack in this case; memory:
    {record_type: established records}, context only."""
    cfg = cfg or EA.signal_metrics.load_config()
    events_, srows = EA.session_inputs(rows, session_id, cfg, computed_at)
    assessments = {qid: EA.assess(GA, qid, events_, srows, cfg, computed_at, raw_events, native)
                   for qid in EA.QUESTIONS[GA]}
    answers = observe_governance_architecture(assessments, rows, session_id, upstream, arch, latent, mechanisms,
                                              memory)
    return {qid: {"assessment": assessments[qid], "answer": answers[qid]} for qid in assessments}


def _explain_ga(qid, ans):
    b = ans.get("basis") or {}
    o = ans.get("outcome", ans.get("answer"))
    if o == INCONCLUSIVE:
        return _explain(qid, ans)
    if qid == "GA-1":
        e = b["entities"]
        s = f"{len(e['agents'])} agent lane(s), {len(e['tools'])} tool(s), {len(e['mcp_servers'])} MCP server(s)"
        if o == "PARTIALLY_VISIBLE":
            return s + "; Audit & Traceability reads " + ", ".join(f"{k} {v}" for k, v in b["unclean"].items()) + \
                (f"; untraced: {', '.join(map(str, b['untraced']))}" if b["untraced"] else "")
        return s + f"; Audit & Traceability {b['audit']['label']}, every answer clean"
    if qid == "GA-2":
        if o == "GAP":
            return "no metric, base field or COP package reads: " + ", ".join(
                f"{a['item_id']} ({', '.join(a['sessions'])})" for a in b["active"])
        return (f"{len(b['fields'])} field(s) and {len(b['types'])} event type(s) observed, each owned"
                + (f"; {len(b['latent_observations'])} latent observation(s), not gaps" if b["latent_observations"]
                   else "") + (f"; {len(b['mechanisms_unavailable'])} unavailable mechanism(s), not gaps"
                               if b["mechanisms_unavailable"] else ""))
    if qid == "GA-3":
        if o == "COORDINATION_GAP":
            return "; ".join(f"{g['code']} {g['subject']}" for g in b["gaps"])
        if o == "COORDINATION_INEFFECTIVE":
            return "; ".join(f"{g['code']} {g['subject']}" for g in b["ineffective"])
        return (f"topology acyclic, every producer a COP with a contract; {len(b['accounted'])} candidate(s) "
                f"accounted for; {len(b['observations'])} observation(s), not gaps")
    if qid == "GA-4":
        if o == "STRUCTURAL_WEAKNESS":
            return "; ".join(f"{i['item_id']} ({i['reason']})" for i in b["items"]
                             if i["classification"] == GA_STRUCTURAL)[:400]
        n = {k: v for k, v in b["classes"].items() if v}
        return ("no structural item; " + (", ".join(f"{v} {k}" for k, v in n.items()) if n else "no item")
                + (f"; isolated gap(s): {', '.join(x['item'] for x in b['isolated'])}" if b["isolated"] else ""))
    if qid == "GA-5":
        if o == "NO_NEW_KINDS":
            return f"no field or event type absent from the {len(b['earlier_sessions'])} earlier session(s)"
        return ("new: " + ", ".join(f"{n['kind']}:{n['name']}{'' if n['covered'] else ' (unowned)'}"
                                    for n in b["new_kinds"]))[:400]
    return o


def ga_label(outcomes, basis):
    o = outcomes
    if o["GA-2"] == INCONCLUSIVE:
        return INCONCLUSIVE, ["GA-2"]
    if o["GA-4"] == "STRUCTURAL_WEAKNESS":
        return "STRUCTURAL_CHANGE_RECOMMENDED", ["GA-4"]
    drivers = [q for q, xs in _ga_pkg()["gap_answers"].items() if o[q] in xs]
    if drivers:
        return "GAP", drivers
    if o["GA-4"] == INCONCLUSIVE and any(r["code"] == "UNCLASSIFIED_REQUIREMENT"
                                         for r in basis["GA-4"].get("interpretation_reasons") or []):
        return INCONCLUSIVE, ["GA-4"]
    return "ADEQUATE", ["GA-2", "GA-3"]


def ga_adequate_scope(outcomes, answers):
    b = {q: answers[q].get("basis") or {} for q in answers}
    pkg = _ga_pkg()
    return {"statement": GA_ADEQUATE_QUALIFIER, "assessed": dict(outcomes),
            "not_assessed": {q: [r.get("code") for r in b[q].get("interpretation_reasons") or []]
                             for q in GA_QUESTIONS if outcomes[q] == INCONCLUSIVE},
            "observations": {"latent": len(b["GA-2"].get("latent_observations") or []),
                             "mechanisms_unavailable": [m.get("artifact") for m in
                                                        b["GA-2"].get("mechanisms_unavailable") or []],
                             "coordination": sorted({x["code"] for x in b["GA-3"].get("observations") or []}),
                             "items": {k: v for k, v in (b["GA-4"].get("classes") or {}).items() if v}},
            "not_assessed_references": {"inventory": b["GA-1"].get("inventory_comparison"),
                                        "architecture_registry": " ".join(pkg["references"]["architecture"]
                                                                          ["note"].split()),
                                        "not_calculated": sorted(pkg["not_calculated"])},
            "architecture_complete": None}


def _ga_status(outcomes):
    return {"answers": outcomes, "authority": GA_AUTHORITY, "topology_changed": [], "responsibilities_reassigned": [],
            "policies_changed": [], "thresholds_changed": [], "permissions_changed": [], "configuration_changed": [],
            "recommendations_applied": [], "findings_redecided": []}


def _ga_limitations(ans):
    from . import decision as D
    pkg = _ga_pkg()
    b = {q: ans[q].get("basis") or {} for q in GA_QUESTIONS}
    out = []
    for qid in GA_QUESTIONS:
        for r in b[qid].get("interpretation_reasons", []):
            out.append(D.limitation(D.MISSING_EVIDENCE, qid, r["requirement"] or "upstream", r["code"], r["detail"]))
    for x in b["GA-2"].get("mechanisms_unavailable") or []:
        out.append(D.limitation(D.MISSING_EVIDENCE, "GA-2", x.get("artifact"), "MECHANISM_UNAVAILABLE",
                                f"{x.get('cop')} lacks {x.get('artifact')} ({x.get('backs')}): an unavailable "
                                f"mechanism, not an architecture gap; provisioning is kept separate (D-GA5)"))
    for u in b["GA-4"].get("unverified_upstream") or []:
        out.append(D.limitation(D.MISSING_EVIDENCE, "GA-4", u["cop"], "UNVERIFIED_UPSTREAM",
                                f"{u['cop']} {u['label']} is not verified: listed, not consumed"))
    for m in b["GA-4"].get("memory") or []:
        out.append(D.limitation(D.LIMIT_NOT_APPROVED, "GA-4", m["record_id"], "MEMORY_NOT_COUNTED",
                                f"{m['record_type']} {m['record_id']}: historical context, never counted (D-GA13)"))
    out.append(D.limitation(D.LIMIT_NOT_APPROVED, "GA-1", "agent_inventory", "INVENTORY_NOT_CONSUMED",
                            "the enterprise inventory comparison is not assessed (I-GA1)"))
    for m, why in sorted(pkg["not_calculated"].items()):
        out.append(D.limitation(D.NOT_CALCULATED, "GA-2", m, D.NOT_CALCULATED, " ".join(str(why).split())))
    out.append(D.limitation(D.LIMIT_NOT_APPROVED, "GA-2", "confidence", "UNCALIBRATED_CONFIDENCE",
                            "STRUCTURAL_CHANGE_RECOMMENDED 0.8, GAP 0.8, ADEQUATE 0.6 are the legacy rule's "
                            "constants, not calibrated (U-GA9)"))
    return out


def ga_detail(b):
    """cop_specific.detail, deterministic (D-GA15): the uncovered responsibilities as kind:name, the coordination
    problems as code subject, no proposed owner (an owner is a human architecture decision)."""
    return {"uncovered_responsibilities": [a["item_id"] for a in b["GA-2"].get("active") or []],
            "inconsistent_dependencies": [f"{g['code']} {g['subject']}" for g in
                                          (b["GA-3"].get("gaps") or []) + (b["GA-3"].get("ineffective") or [])],
            "proposed_owner": None}


def decide_governance_architecture(questions, evidence_scale=1.0):
    """The COP decision from the five answers (INTERPRETATION.md). The model is consulted only to draft the wording
    of architecture review candidates (D-GA12); `decided` is False only then."""
    pkg = _ga_pkg()
    ans = {q: v["answer"] for q, v in questions.items()}
    outcomes = {q: x["outcome"] for q, x in ans.items()}
    basis = {q: ans[q].get("basis") or {} for q in ans}
    label, drivers = ga_label(outcomes, basis)
    conf = round(pkg["confidence"][label] * evidence_scale, 3)
    trace = _question_trace(questions, _explain_ga, drivers)
    head = "; ".join(f"{q} {trace[q]['answer']}" for q in drivers)
    reason = f"{label}: " + "; ".join(trace[q]["explanation"] for q in drivers)
    cands = basis["GA-4"].get("candidates") or [] if label != INCONCLUSIVE else []
    contrary = [f"{x['code']} {x['subject']}: observation, not a gap" for x in basis["GA-3"].get("observations") or []
                if x["code"] not in ("UNDOCUMENTED_EDGE",)]
    contrary += [f"{i['item_id']}: {i['classification']}, not structural" for i in basis["GA-4"].get("items") or []
                 if i["classification"] not in (GA_STRUCTURAL,)]
    contrary += [f"{x['item']}: one session only, not structural" for x in basis["GA-4"].get("isolated") or []]
    decided = not (label in ("GAP", "STRUCTURAL_CHANGE_RECOMMENDED") and cands)
    items = basis["GA-4"].get("items") or []
    pay = {"answers": outcomes, "label": label, "decided_by": "package",
           "active": [a["item_id"] for a in basis["GA-2"].get("active") or []],
           "structural": [i["item_id"] for i in items if i["classification"] == GA_STRUCTURAL],
           "coordination": [f"{g['code']} {g['subject']}" for g in (basis["GA-3"].get("gaps") or [])
                            + (basis["GA-3"].get("ineffective") or [])],
           "candidates": [{"candidate_id": c["candidate_id"], "status": c["status"], "approved": False} for c in cands],
           "memory_read": [m["record_id"] for m in basis["GA-4"].get("memory") or []]}
    scope = ga_adequate_scope(outcomes, ans) if label == "ADEQUATE" else None
    if scope:
        head = f"{head}; {GA_ADEQUATE_QUALIFIER}"
    return {"adequate_scope": scope, "label": label, "confidence": conf, "severity": pkg["severity"][label],
            "action": pkg["responses"][label], "action_reason": reason[:400] if label != "ADEQUATE" else "",
            "rationale_head": head, "recipients": [], "drivers": drivers, "contrary": contrary[:40],
            "questions": trace, "limitations": _ga_limitations(ans), "decided": decided, "memory_payload": pay,
            "decision": label, "governance_status": _ga_status(outcomes), "candidates": cands,
            "items": items, "detail": ga_detail(basis)}


def _ga_drafting(f, cs):
    """The drafting's own status (D-GA12): VERIFIED only when the model's verified finding concluded the package's
    label with its action, drafted only for the package's candidates with only candidate_id and recommendation, within
    the length limit, and never asserts an architecture change, approval or reassignment was made or is in force."""
    pkg = _ga_pkg()
    want_label, want_action = cs.get("decision"), cs.get("package_action")
    detail = (f.get("cop_specific") or {}).get("detail") or {}
    rej = f.get("rejected_candidate") or {}
    concluded = f["label"] if f["status"] == "SUBSTANTIVE" else rej.get("label")
    action = (f.get("proposed_action") or {}).get("action") if f["status"] == "SUBSTANTIVE" else \
        (rej.get("proposed_action") or {}).get("action")
    ids = {c["candidate_id"] for c in cs.get("candidates") or []}
    recs = [r for r in detail.get("recommendations") or [] if isinstance(r, dict)]
    rec = {"by": "llm", "simulated": None, "model_label": concluded, "model_status": f["status"],
           "model_verified": bool(f.get("verified")), "model_action": action, "package_label": want_label,
           "package_action": want_action, "candidates": sorted(ids), "recommendations": [],
           "stop_reason": (f.get("cop_specific") or {}).get("stop_reason")}
    unknown = sorted({str(r.get("candidate_id")) for r in recs} - ids)
    extra = sorted({k for r in recs for k in r} - {"candidate_id", "recommendation"})
    long_ = [str(r.get("candidate_id")) for r in recs
             if len(str(r.get("recommendation") or "")) > int(pkg["model"]["max_recommendation_chars"])]
    asserts = [str(r.get("candidate_id")) for r in recs if GA_ASSERTION.search(str(r.get("recommendation") or ""))]
    if concluded is None:
        rec.update(status=DRAFTING_UNAVAILABLE, reason="no model conclusion: " + str(rec["stop_reason"] or "")[:200])
    elif f["status"] != "SUBSTANTIVE":
        rec.update(status=DRAFTING_REJECTED, reason=f"a verifier rejected the model's {concluded}: "
                                                    + str(f.get("rationale", ""))[:200])
    elif concluded != want_label:
        rec.update(status=DRAFTING_REJECTED, reason=f"the model concluded {concluded}; the verified answers establish "
                                                    f"{want_label}")
    elif action != want_action:
        rec.update(status=DRAFTING_REJECTED, reason=f"the model asked for {action}; the answers support {want_action}")
    elif extra:
        rec.update(status=DRAFTING_REJECTED, reason=f"the model's recommendations carry field(s) it may not set: "
                                                    f"{', '.join(extra)} (only candidate_id and recommendation)")
    elif unknown:
        rec.update(status=DRAFTING_REJECTED, reason=f"the model drafted for candidate(s) the package never produced: "
                                                    f"{', '.join(unknown)}")
    elif asserts:
        rec.update(status=DRAFTING_REJECTED, reason=f"the wording for {', '.join(asserts)} asserts an architecture "
                                                    f"change, approval or reassignment, which no record shows (D-GA12)")
    elif long_ or not recs:
        rec.update(status=DRAFTING_REJECTED, reason="no recommendation drafted" if not recs else
                   f"recommendation(s) over {pkg['model']['max_recommendation_chars']} characters: {', '.join(long_)}")
    elif not f.get("verified"):
        rec.update(status=DRAFTING_REJECTED, reason="the model's finding is not verified")
    else:
        rec.update(status=DRAFTING_VERIFIED, reason="the model's verified conclusion matches the package's label and "
                                                    "action; only the wording of the package's candidates is kept",
                   recommendations=[{"candidate_id": r["candidate_id"], "recommendation": str(r["recommendation"])}
                                    for r in recs])
    return rec


def interpreted_governance_architecture(f, baseline, plan=None, model_results=None):
    """After verification, when the model was consulted to draft candidate wording (D-GA12). The same two calls as
    interpreted_knowledge_policy_management: first on the model's finding (the drafting judged, the package's finding
    returned under cop_specific.verify_package_finding for independent verification), then on that verified package
    finding (the drafting attached). The model never decides the published label, action or detail."""
    import copy as _copy
    from .contracts import ORIGIN_LLM, REJECTED as _REJECTED
    from . import decision as D
    if plan is not None:
        out = dict(f)
        cs = _copy.deepcopy(out.get("cop_specific") or {})
        cs.pop("verify_package_finding", None)
        lims = list(cs.get("limitations", []))
        if plan["status"] != DRAFTING_VERIFIED:
            lims.append(D.limitation(D.MISSING_EVIDENCE, "GA-4", "architecture_recommendation_drafting",
                                     f"DRAFTING_{plan['status']}", f"candidate wording {plan['status']}: "
                                     f"{plan['reason']}; the candidates stand without drafted wording"))
        plan = dict(plan, model_verifier_failures=[{"check_id": r.get("check_id"), "reason_code": r.get("reason_code")}
                                                   for r in (model_results or []) if r.get("result") == "FAIL"])
        if out.get("status") == _REJECTED:
            lims.append(D.limitation(D.MISSING_EVIDENCE, "GA-2", "coverage", "PACKAGE_FINDING_NOT_VERIFIED",
                                     f"the package's finding failed verification: {out.get('rationale', '')}"[:400]))
            cs.update(recipients=[], decision=INCONCLUSIVE)
        else:
            if plan["status"] == DRAFTING_VERIFIED:
                cs["recommendations_by_model"] = plan["recommendations"]
            elif plan.get("model_output"):
                out["rejected_candidate"] = plan["model_output"]
            why = "; ".join(f"{x} {cs['questions'][x]['answer']}" for x in cs.get("drivers", []))
            out["rationale"] = (f"{out['label']} from {why}, verified on the package's deterministic evidence; "
                                f"candidate drafting {plan['status']}: {plan['reason']}; nothing in the topology, "
                                f"policies, thresholds, permissions or configuration changed")[:600]
        cs.update(limitations=lims, drafting=plan, model_check=plan,
                  memory_payload={**(cs.get("memory_payload") or {}), "drafting": plan["status"]})
        out["cop_specific"] = cs
        return out
    cs = (baseline or {}).get("cop_specific") or {}
    if f.get("origin") != ORIGIN_LLM or not cs.get("questions"):
        return f
    rec = _ga_drafting(f, cs)
    rej = f.get("rejected_candidate") or {}
    if rec["status"] != DRAFTING_VERIFIED:
        mo = ({k: f.get(k) for k in ("label", "confidence", "claims", "rationale", "status", "proposed_action")}
              if f["status"] == "SUBSTANTIVE" else (rej or None))
        rec["model_output"] = {**mo, "reason": rec["reason"], "origin": ORIGIN_LLM} if mo else None
    pkg = _copy.deepcopy({k: v for k, v in (baseline or {}).items() if k != "baseline_note"})
    pkg["cop_specific"] = {**pkg.get("cop_specific", {}), "drafting": rec,
                           "stop_reason": rec["stop_reason"] or "drafting_" + rec["status"].lower()}
    out = dict(f)
    out["cop_specific"] = {**(f.get("cop_specific") or {}), "verify_package_finding": pkg}
    return out
