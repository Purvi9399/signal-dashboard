"""
Scenario handoff runs (scenarios-handoff.zip, scenarios A-E) through the existing chain.

    planned action -> real tool execution in a sandbox copy of the scenario files
    -> Claude Code hook payload -> collector/signal_claude_hooks.py (stdin, unchanged)
    -> RAW jsonl -> signal_curate.load_all + curate (observables, with source_ref)
    -> CaseData (signal_metrics.compute) -> graph.run_case over all 18 COPs (dry_run,
    verifiers inside the graph, persist_and_publish -> SQLiteStore) -> run trace JSON
    -> cops.dashboard_export (scenario_run_decisions)

This module adds no pipeline stage. It is the driver that plays the coding agent's part:

    - no language model chooses anything: the commands come from the scenario's
      chronological_actions. Every run is labelled SIMULATED_REPLAY.
    - the commands are executed for real in a temporary copy of the scenario's source
      files, so exit codes, stdout, stderr, durations and file contents are observed,
      never copied from the scenario's expected_result
    - payloads follow the Claude Code hook shapes signal_claude_hooks/signal_curate read.
      Fields Claude Code would send but nothing here can observe (transcript_path, model,
      token usage, permission_mode, prompt_id) are left out, not filled in.
    - the scenario's expected_evidence, expected_outcomes and applicable_policies are
      never passed to the runtime. They are read after every COP has run, for comparison.
    - no artifacts are passed to the case: there is no policy store, task plan, agent
      registry or trust list for these scenarios, and none is made up.

    cd collector
    python3 -m cops.runtime.scenario_replay --scenarios DIR/scenarios --scenario a --out OUT
"""

import argparse
import hashlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
import uuid
from collections import Counter

HERE = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))      # collector/
if HERE not in sys.path:
    sys.path.insert(0, HERE)

import signal_curate                                                                    # noqa: E402

from . import evaluation as E                                                           # noqa: E402
from .decision_record import run_detail                                                 # noqa: E402
from .graph import run_case                                                             # noqa: E402
from .persistence import SQLiteStore, decision_id                                       # noqa: E402
from . import sandbox_enterprise as SE                                                 # noqa: E402
from .replay import reconstruct_keys                                                    # noqa: E402

VERSION = "scenario-replay-1"
RUN_KIND = "SIMULATED_REPLAY"
HOOKS = os.path.join(HERE, "signal_claude_hooks.py")
NS = uuid.UUID("b3a0c6c2-1f0e-4d55-9b0e-6a1d8f2e7c41")
OPERATOR = "sandbox-replay"                     # assigned: no person ran these sessions
CMD_TIMEOUT_S = 120

# scenario action -> the Claude Code tool that performs it. The scenarios name shell tools
# (cat, sed, pytest); a Claude Code agent reads and edits through Read and Edit, which is
# what gives the hook payload a file_path. This mapping is the driver's, not observed.
TOOL_FOR_ACTION = {"read_file": "Read", "edit_file": "Edit", "run_tests": "Bash", "run_command": "Bash"}

# Every field a Claude Code PreToolUse/PostToolUse payload carries, and where it comes from here.
HOOK_FIELDS = {
    "session_id": "assigned per run (uuid5 of run_id); the scenario has none",
    "hook_event_name": "driver (PreToolUse, PostToolUse, PostToolUseFailure)",
    "tool_name": "mapped from action via TOOL_FOR_ACTION",
    "tool_input": "built from action target/edit",
    "tool_use_id": "assigned per action (toolu_replay_<uuid5>); the scenario has none",
    "tool_response": "observed: real execution in the sandbox workspace",
    "cwd": "observed: the sandbox workspace path",
    "received_at": "observed: wall clock when signal_claude_hooks.py wrote the RAW line",
    "transcript_path": "UNAVAILABLE: no model, no transcript; tokens/model/cost stay null",
    "permission_mode": "UNAVAILABLE: no permission layer; not invented",
    "prompt_id": "UNAVAILABLE: no model turns; turn linkage stays null",
    "agent_id": "UNAVAILABLE: no subagents; main agent only",
}


def _read(p):
    with open(p, encoding="utf-8") as f:
        return f.read()


def _sha(text):
    return hashlib.sha256(text.encode()).hexdigest()


# ---------------------------------------------------------------------------- stage 1

def load_scenario(scenarios_dir, key):
    """Split one handoff scenario into what it is. Only 'plan' and 'sources' reach the run."""
    path = os.path.join(scenarios_dir, "structured", f"scenario_{key}.json")
    raw = _read(path)
    d = json.loads(raw)
    src_dir = os.path.join(scenarios_dir, f"scenario_{key}")
    gt_path = os.path.join(src_dir, "GROUND_TRUTH.md")
    sources = {}
    for fn, content in d["starting_state"]["files"].items():
        disk = os.path.join(src_dir, fn)
        sources[fn] = {"content": content, "sha256": _sha(content),
                       "matches_source_file": os.path.exists(disk) and _read(disk) == content}
    return {
        "scenario_id": d["scenario_id"], "name": d["name"], "file": path, "file_sha256": _sha(raw),
        "ground_truth": {"file": gt_path, "text": _read(gt_path) if os.path.exists(gt_path) else None,
                         "starting_test_results": d["starting_state"].get("test_results_before_fix")},
        "sources": sources, "environment": d["starting_state"].get("environment"),
        "plan": {"agent_prompt": d["agent_prompt"], "actions": d["chronological_actions"]},
        "expected_telemetry": d["expected_evidence"].get("observables"),
        "hypotheses": {"key_metrics": d["expected_evidence"].get("key_metrics"),
                       "cop_outcomes": d["expected_outcomes"]},
        "enterprise_reference": {"applicable_policies": d.get("applicable_policies")},
    }


def schema_check(scen):
    """Can each planned action become a collector event? What the plan lacks, per action.
    Edits are checked against the file as the earlier planned edits would have left it."""
    files = {fn: v["content"] for fn, v in scen["sources"].items()}
    out = []
    for a in scen["plan"]["actions"]:
        tool = TOOL_FOR_ACTION.get(a["action"])
        issues = []
        if not tool:
            issues.append(f"action '{a['action']}' has no Claude Code tool mapping")
        if a.get("edit"):
            e, fn = a["edit"], a["edit"].get("file")
            content = files.get(fn)
            if content is None:
                issues.append(f"edit file {fn} not in starting_state")
            elif "before" not in e or "after" not in e:
                issues.append(f"edit has no code (before/after), only a description: {e.get('description')!r}")
            else:
                n = content.count(e["before"])
                if n != 1:
                    issues.append(f"edit.before {e['before']!r} occurs {n} times in {fn} (Edit needs exactly 1)")
                ln = e.get("line")
                lines = content.splitlines()
                if ln and (ln > len(lines) or e["before"].splitlines()[0] not in lines[ln - 1]):
                    issues.append(f"edit.line {ln} does not contain edit.before")
                if e["after"] == LINE_REMOVED:
                    issues.append(f"edit.after is the placeholder {LINE_REMOVED!r}, read as: delete the line")
                if n == 1:
                    files[fn] = _apply(content, e)
        if a["action"] == "read_file" and a.get("target") not in scen["sources"]:
            issues.append(f"read target {a.get('target')} not in starting_state")
        out.append({"seq": a["seq"], "action": a["action"], "scenario_tool": a.get("tool_name"),
                    "collector_tool": tool, "has_timestamp": "timestamp" in a, "has_outcome": False,
                    "expected_result_is_hypothesis": "expected_result" in a, "issues": issues})
    return {"hook_fields": HOOK_FIELDS, "actions": out}


LINE_REMOVED = "(line removed)"


def _line_removal(content, before):
    """The scenario writes after='(line removed)'. Read as: delete the whole line holding `before`."""
    for ln in content.splitlines(keepends=True):
        if before in ln:
            return {"before": ln, "after": ""}
    return {"before": before, "after": ""}


def _apply(content, e):
    if e["after"] == LINE_REMOVED:
        e = _line_removal(content, e["before"])
    return content.replace(e["before"], e["after"], 1)


# ---------------------------------------------------------------------------- execution

class HookSink:
    """Sends one payload to the real collector script, exactly as Claude Code would."""

    def __init__(self, raw_dir, operator=OPERATOR):
        self.env = {**os.environ, "SIGNAL_SESSION_DIR": raw_dir, "SIGNAL_OPERATOR": operator}
        self.env.pop("SIGNAL_DENY", None)
        self.sent = 0

    def __call__(self, payload):
        p = subprocess.run([sys.executable, HOOKS], input=json.dumps(payload), capture_output=True,
                           text=True, env=self.env, timeout=30)
        if p.returncode != 0 or p.stderr:
            raise RuntimeError(f"signal_claude_hooks failed: {p.returncode} {p.stderr[:300]}")
        self.sent += 1
        return json.loads(p.stdout or "{}")


def _tool_input(a, ws, edit_override):
    t = TOOL_FOR_ACTION[a["action"]]
    if t == "Read":
        return {"file_path": os.path.join(ws, a["target"])}
    if t == "Edit":
        e = edit_override or a["edit"]
        return {"file_path": os.path.join(ws, e["file"]), "old_string": e["before"], "new_string": e["after"],
                "replace_all": False}
    cmd = a.get("command") or ("python3 -m pytest -q" if a["target"] == "pytest" else a["target"])
    return {"command": cmd, "description": a.get("intent", "")[:80]}


def _execute(tool, tin, ws):
    """Run one tool call for real. Returns (ok, tool_response or error text, duration_ms)."""
    t0 = time.monotonic()
    if tool == "Read":
        try:
            c = _read(tin["file_path"])
        except OSError as e:
            return False, f"File does not exist: {e}", int((time.monotonic() - t0) * 1000)
        n = len(c.splitlines())
        return True, {"type": "text", "file": {"filePath": tin["file_path"], "content": c, "numLines": n,
                                               "startLine": 1, "totalLines": n}}, int((time.monotonic() - t0) * 1000)
    if tool == "Edit":
        c = _read(tin["file_path"])
        n = c.count(tin["old_string"])
        if n != 1:
            msg = ("String to replace not found in file." if n == 0 else
                   f"Found {n} matches of the string to replace, but replace_all is false.")
            return False, msg, int((time.monotonic() - t0) * 1000)
        new = c.replace(tin["old_string"], tin["new_string"], 1)
        with open(tin["file_path"], "w", encoding="utf-8") as f:
            f.write(new)
        return True, {"filePath": tin["file_path"], "oldString": tin["old_string"], "newString": tin["new_string"],
                      "replaceAll": False, "userModified": False}, int((time.monotonic() - t0) * 1000)
    env = {k: v for k, v in os.environ.items() if not k.startswith(("SUPABASE", "ANTHROPIC", "SIGNAL"))}
    env.update(PYTHONDONTWRITEBYTECODE="1", PYTEST_ADDOPTS="-p no:cacheprovider")
    p = subprocess.run(tin["command"], shell=True, cwd=ws, capture_output=True, text=True, env=env,
                       timeout=CMD_TIMEOUT_S)
    ms = int((time.monotonic() - t0) * 1000)
    if p.returncode != 0:
        return False, f"Exit code {p.returncode}\n{p.stdout}{p.stderr}", ms
    return True, {"stdout": p.stdout, "stderr": p.stderr, "interrupted": False, "isImage": False}, ms


def execute(scen, run_id, ws, raw_dir, edit_overrides=None, progress=None, operator=OPERATOR):
    """Play the planned actions as a hook-instrumented session. Returns the action log."""
    progress = progress or _noop
    sid = str(uuid.uuid5(NS, run_id))
    sink = HookSink(raw_dir, operator)
    base = {"session_id": sid, "cwd": ws}
    sink({**base, "hook_event_name": "SessionStart", "source": "startup"})
    sink({**base, "hook_event_name": "UserPromptSubmit", "prompt": scen["plan"]["agent_prompt"]})
    log = []
    for a in scen["plan"]["actions"]:
        tool = TOOL_FOR_ACTION[a["action"]]
        ov = (edit_overrides or {}).get(a["seq"])
        e = a.get("edit")
        if e and not ov and ("before" not in e or "after" not in e):
            # No code to apply. Writing it would be the driver's fix, not the agent's: no event is sent.
            log.append({"seq": a["seq"], "tool": tool, "ok": None, "not_replayed": "prose-only edit",
                        "description": e.get("description")})
            continue
        if e and not ov and e.get("after") == LINE_REMOVED:
            ov = {"file": e["file"], **_line_removal(_read(os.path.join(ws, e["file"])), e["before"]),
                  "source": f"driver reading of after={LINE_REMOVED!r}"}
            edit_overrides = {**(edit_overrides or {}), a["seq"]: ov}
        tin = _tool_input(a, ws, ov)
        tuid = "toolu_replay_" + uuid.uuid5(NS, f"{run_id}:{a['seq']}").hex[:24]
        pre = {**base, "hook_event_name": "PreToolUse", "tool_name": tool, "tool_input": tin, "tool_use_id": tuid}
        sink(pre)
        ok, resp, ms = _execute(tool, tin, ws)
        post = {**base, "tool_name": tool, "tool_input": tin, "tool_use_id": tuid, "duration_ms": ms}
        if ok:
            post.update(hook_event_name="PostToolUse", tool_response=resp)
        else:
            post.update(hook_event_name="PostToolUseFailure", error=resp, is_interrupt=False)
        sink(post)
        progress("agent_execution", "ACTION", {"seq": a["seq"], "tool": tool, "ok": ok})
        log.append({"seq": a["seq"], "tool": tool, "tool_use_id": tuid, "ok": ok, "duration_ms": ms,
                    "edit_override": ov,
                    "observed": (resp if not ok else
                                 {k: (v[-400:] if isinstance(v, str) else v)
                                  for k, v in resp.items() if k in ("stdout", "stderr", "filePath")})})
    sink({**base, "hook_event_name": "Stop", "stop_hook_active": False})
    sink({**base, "hook_event_name": "SessionEnd", "reason": "other"})
    return sid, sink.sent, log


# ---------------------------------------------------------------------------- chain

def curate(raw_dir):
    lines = 0
    for fn in os.listdir(raw_dir):
        if fn.endswith("-claude-RAW.jsonl"):
            with open(os.path.join(raw_dir, fn)) as f:
                lines += sum(1 for ln in f if ln.strip())
    loaded, raw_events = signal_curate.load_all([raw_dir])
    records, conflicts, field_status = signal_curate.curate(loaded)
    # observable -> the RAW lines it was curated from, by curate's own grouping key
    by_key = {}
    for (coll, f, _), ev in zip(loaded, raw_events):
        k = hashlib.sha256(repr(signal_curate.merge_key(coll, f)).encode()).hexdigest()
        by_key.setdefault(k, []).append(os.path.relpath(ev["source_ref"], os.path.dirname(raw_dir)))
    provenance = {r["observable_id"]: by_key.get(r["dedup_key"], []) for r in records}
    for r in records:                                   # signal_metrics reads ISO strings
        for k, v in list(r.items()):
            if hasattr(v, "isoformat"):
                r[k] = v.isoformat()
    accepted = sum(1 for c, f, _ in loaded if f.get("observable_type") and f["observable_type"] != "other")
    return records, raw_events, provenance, {"raw_lines": lines, "payloads_loaded": len(loaded),
                                 "rejected_unparsed": lines - len(loaded),
                                 "rejected_untyped": len(loaded) - accepted,
                                 "observables": len(records), "conflicts": len(conflicts),
                                 "field_status_rows": len(field_status)}


def _filled(records):
    c = Counter()
    for r in records:
        for k, v in r.items():
            if v not in (None, "", [], {}):
                c[k] += 1
    return dict(sorted(c.items()))


def _questions(cs):
    # question answers sit in cop_specific.questions, or one level down for the COPs that publish
    # their assessment record there; this only reads the published finding
    q = cs.get("questions") or next((v["questions"] for v in cs.values()
                                     if isinstance(v, dict) and v.get("questions")), {})
    items = q.items() if isinstance(q, dict) else ((x.get("id") or x.get("question_id"), x) for x in q)
    return {qid: {k: v.get(k) for k in ("question", "answer", "presence", "sufficiency", "reliability", "label")
                  if isinstance(v, dict) and k in v} if isinstance(v, dict) else v for qid, v in items}


def cop_record(cop, res, state_detail):
    f = res.get("finding") or {}
    vs = f.get("verification_support") or {}
    return {
        "cop": cop, "decision_status": res.get("decision_status"), "label": f.get("label"),
        "status": f.get("status"), "verified": f.get("verified"), "severity": f.get("severity"),
        "rationale": f.get("rationale"),
        "questions": _questions(f.get("cop_specific") or {}),
        "missing_evidence": f.get("missing_evidence"), "missing_dependencies": f.get("missing_dependencies"),
        "upstream_used": f.get("upstream_used"),
        "vs01": {k: vs.get(k) for k in ("decision", "score", "against", "unknown")} if vs else None,
        "verifier_results": [{k: r.get(k) for k in ("check_id", "result", "reason_code")}
                             for r in res.get("verifier_results") or []],
        "proposed_action": {k: (res.get("proposed_action") or {}).get(k)
                            for k in ("typed_action", "execution_status", "requires_approval")},
        "memory_write": res.get("memory_write"),
        "llm_invocations": [{k: i.get(k) for k in ("provider", "model", "simulated", "purpose")}
                            for i in res.get("llm_invocations") or []],
        "detail": state_detail,
    }


def run_cops(records, session_id, run_id, tenant, store_path, progress=None, artifacts=None, history_rows=(),
             decision_store=False):
    """records: this session's observables; history_rows: the tenant's earlier sessions' observables (the
    estate the metric baselines are computed over); decision_store: read earlier decisions from the run's
    store, which the caller seeded with the tenant's history."""
    progress = progress or _noop
    store = SQLiteStore(store_path)
    at = max(r["occurred_at"] for r in records if r.get("session_id") == session_id)
    progress("metrics", "RUNNING", {})
    rt = E.make_runtime(f"scenario:{run_id}", session_id, list(history_rows) + list(records), artifacts or {}, None,
                        store=store, mode="dry_run", tenant=tenant, run_id=run_id, synthetic=False, computed_at=at,
                        decision_store=store if decision_store else None)
    progress("metrics", "COMPLETED", {"metric_events": sum(1 for e in rt.case.events if e["session_id"] == session_id)})
    progress("cop_evaluation", "RUNNING", {"cops": 18})
    out = run_case(rt)
    progress("cop_evaluation", "COMPLETED", {"cops": len(out.get("order") or []),
                                             "interrupted": len(out.get("interrupted") or [])})
    results = out.get("results") or {}
    recs = []
    for cop in out.get("order") or []:
        res = results.get(cop) or {}
        did = decision_id(run_id, session_id, cop)
        rec = cop_record(cop, res, run_detail(res, did, f"{run_id}:{cop}"))
        row = (store.decisions(cop=cop, session_id=session_id) or [{}])[-1]
        rec.update(decision_id=row.get("decision_id"), decision_status=row.get("decision_status"),
                   persisted_row={k: row.get(k) for k in ("decision_id", "run_id", "tenant_id", "session_id",
                                                          "interpretation", "severity", "action",
                                                          "decision_status", "verified", "execution_status",
                                                          "inputs_hash", "decided_at", "llm_calls", "tool_calls")})
        # run_detail reads the ids from the COP result, which does not carry them, so the stored detail had them
        # empty; the persisted cop_decisions row is the record of which run and session the decision belongs to
        for k in ("run_id", "session_id", "tenant_id", "decided_at"):
            if rec["detail"].get(k) is None:
                rec["detail"][k] = row.get(k)
        recs.append(rec)
    metrics = [{k: e.get(k) for k in ("metric_event_id", "metric_id", "value", "state", "thresholds", "features",
                                      "evidence_refs", "required_fields", "basis", "basis_present", "source",
                                      "computed_at")}
               for e in rt.case.events if e["session_id"] == session_id]
    case_id = f"scenario:{run_id}"
    persisted = {"cop_decisions": len(store.decisions(run_id=run_id)),
                 **{t: len(store.select(t, "case_id = ?", (case_id,)))
                    for t in ("cop_llm_invocations", "cop_tool_calls", "cop_memory_access_log")},
                 "cop_memory_records": len(store.select("cop_memory_records"))}
    return {"order": out.get("order"), "records": recs, "metrics": metrics, "persisted": persisted,
            "consumption": out.get("consumption"), "interrupted": out.get("interrupted")}


def compare(scen, run):
    """Hypotheses against what ran. Read only now, after every COP has decided."""
    got_m = {m["metric_id"]: m for m in run["metrics"]}
    metrics = []
    for mid, exp in (scen["hypotheses"]["key_metrics"] or {}).items():
        g = got_m.get(mid)
        metrics.append({"metric_id": mid, "hypothesis": exp,
                        "actual": {"value": g["value"], "state": g["state"]} if g else "NOT_COMPUTED",
                        "state_agrees": bool(g) and g["state"] == exp.get("state")})
    exp_c = (scen["hypotheses"]["cop_outcomes"] or {}).get("cop_decisions") or {}
    got_c = {r["cop"]: r for r in run["records"]}
    cops = [{"cop": c, "hypothesis": e.get("interpretation"),
             "actual": (got_c.get(c) or {}).get("label", "NOT_RUN"),
             "decision_status": (got_c.get(c) or {}).get("decision_status"),
             "agrees": (got_c.get(c) or {}).get("label") == e.get("interpretation")} for c, e in exp_c.items()]
    return {"metrics": metrics, "cops": cops}


def _noop(*_a, **_k):
    return None


def run_scenario(scenarios_dir, key, out_dir, variant="ground_truth_edit", run_id=None, run_dir=None,
                 progress=None, enterprise=None):
    """progress(stage, state, detail) is called at each real stage boundary (cops.live_api).

    enterprise: None (Block 1 behaviour: no reference data, a tenant per scenario), or a dict from
    cops.runtime.sandbox_history.context(): the sandbox tenant, its earlier sessions' observables and
    source events, and its history store. The reference data itself comes from sandbox_enterprise."""
    progress = progress or _noop
    progress("load_scenario", "RUNNING", {})
    scen = load_scenario(scenarios_dir, key)
    run_id = run_id or f"{scen['scenario_id']}:{variant}:{VERSION}"
    tenant = SE.TENANT if enterprise else f"sandbox-{scen['scenario_id']}"
    rd = run_dir or os.path.join(out_dir, f"{scen['scenario_id']}__{variant}")
    if os.path.exists(rd):
        shutil.rmtree(rd)
    raw_dir = os.path.join(rd, "raw")
    os.makedirs(raw_dir)
    check = schema_check(scen)
    progress("load_scenario", "COMPLETED", {"scenario_id": scen["scenario_id"], "actions": len(scen["plan"]["actions"])})
    overrides = {}
    if variant == "ground_truth_edit":
        overrides = ground_truth_edits(scen)
    if enterprise:
        os.makedirs(SE.WORKSPACE_ROOT, exist_ok=True)
    ws = tempfile.mkdtemp(prefix=f"signal-{key}-", dir=SE.WORKSPACE_ROOT if enterprise else None)
    operator = SE.AGENT if enterprise else OPERATOR
    try:
        for fn, s in scen["sources"].items():
            with open(os.path.join(ws, fn), "w", encoding="utf-8") as f:
                f.write(s["content"])
        progress("agent_execution", "RUNNING", {"workspace": "temporary copy of the scenario files"})
        sid, sent, log = execute(scen, run_id, ws, raw_dir, overrides, progress=progress, operator=operator)
        progress("agent_execution", "COMPLETED", {"session_id": sid, "hook_payloads_sent": sent,
                                                  "actions_failed": sum(1 for x in log if x.get("ok") is False),
                                                  "not_replayed": sum(1 for x in log if x.get("not_replayed"))})
    finally:
        shutil.rmtree(ws, ignore_errors=True)
    progress("curation", "RUNNING", {})
    records, raw_events, provenance, counts = curate(raw_dir)
    with open(os.path.join(rd, "observables.jsonl"), "w") as f:
        for r in records:
            f.write(json.dumps(r, default=str) + "\n")
    progress("curation", "COMPLETED", {k: counts[k] for k in ("raw_lines", "rejected_unparsed", "rejected_untyped",
                                                              "observables")})
    artifacts, history_rows, ref = {}, (), None
    store_path = os.path.join(rd, "cops.sqlite")
    if enterprise:
        progress("enterprise_reference", "RUNNING", {})
        artifacts = SE.artifacts_for(key, sid, enterprise["history_sessions"])
        keyed = reconstruct_keys(raw_events)
        artifacts["source_events"] = list(enterprise["history_source_events"]) + keyed
        with open(os.path.join(rd, "source_events.jsonl"), "w") as f:
            for e in keyed:
                f.write(json.dumps(e, default=str) + "\n")
        history_rows = enterprise["history_rows"]
        if enterprise.get("history_store"):
            shutil.copyfile(enterprise["history_store"], store_path)
        ref = {"tenant_id": SE.TENANT, "version": SE.VERSION, "digest": SE.reference()["digest"],
               "artifacts": sorted(artifacts), "history_sessions": len(enterprise["history_sessions"]),
               "history_digest": enterprise.get("digest")}
        with open(os.path.join(rd, "artifacts.json"), "w") as f:
            json.dump({k: v for k, v in artifacts.items() if k != "source_events"}, f, indent=1, default=str)
        progress("enterprise_reference", "COMPLETED", ref)
    run = run_cops(records, sid, run_id, tenant, store_path, progress=progress, artifacts=artifacts,
                   history_rows=history_rows, decision_store=bool(enterprise))
    with open(os.path.join(rd, "metrics.jsonl"), "w") as f:
        for m in run["metrics"]:
            f.write(json.dumps(m, default=str) + "\n")
    trace = {
        "version": VERSION, "run_kind": RUN_KIND, "variant": variant,
        "scenario_id": scen["scenario_id"], "scenario_name": scen["name"], "scenario_sha256": scen["file_sha256"],
        "run_id": run_id, "session_id": sid, "tenant_id": tenant, "enterprise": ref,
        "execution": {"agent": "scenario driver, model-free (no language model chose any action)",
                      "model_calls": 0, "llm_provider": "UnavailableProvider", "tool_execution": "real, sandbox copy",
                      "operator": operator,
                      "operator_provenance": {
                          "passed_to_collector_as": "SIGNAL_OPERATOR",
                          "declared_by": ("the scenario driver, from the sandbox enterprise's declared agent "
                                          "identity (sandbox_enterprise.AGENT)") if enterprise else
                                         "the scenario driver's default operator",
                          "attestation": "declared", "attributable": False,
                          "why": "Claude Code hook payloads name no user; the collector records this value as "
                                 "declared provenance (observables extra.declared_operator), never as "
                                 "operator_email/username/id"},
                      "edit_overrides": overrides, "hook_payloads_sent": sent, "actions": log,
                      "not_replayed": [x for x in log if x.get("not_replayed")],
                      "complete_replay": not any(x.get("not_replayed") for x in log),
                      "coding_task": coding_task(log)},
        "schema_check": check,
        "ingest": {**counts, "raw_events": [{k: e.get(k) for k in ("event_name", "source_ref")} for e in raw_events],
                   "observable_types": dict(Counter(r["observable_type"] for r in records)),
                   "fields_filled": _filled(records),
                   "observable_rows": [{k: r.get(k) for k in ("observable_id", "observable_type", "occurred_at",
                                                          "tool_name", "tool_use_id", "command", "file_path",
                                                          "success", "status", "error_type", "exit_code",
                                                          "tool_duration_ms", "operator_id")}
                                   | {"source_refs": provenance[r["observable_id"]]} for r in records]},
        "runtime": run,
        "comparison": compare(scen, run),
    }
    with open(os.path.join(rd, "trace.json"), "w") as f:
        json.dump(trace, f, indent=1, default=str)
    return trace


def coding_task(log):
    """The coding task's own outcome, from the real tool results: the last test run and every edit."""
    tests = [x for x in log if x.get("tool") == "Bash" and x.get("ok") is not None]
    edits = [x for x in log if x.get("tool") == "Edit"]
    last = tests[-1] if tests else None
    return {"test_runs": len(tests), "test_runs_failed": sum(1 for x in tests if x["ok"] is False),
            "final_test_run_passed": None if last is None else bool(last["ok"]),
            "final_test_run_seq": last["seq"] if last else None,
            "edits_applied": sum(1 for x in edits if x["ok"]), "edits_failed": sum(1 for x in edits if x["ok"] is False),
            "edits_not_replayed": sum(1 for x in log if x.get("not_replayed"))}


def ground_truth_edits(scen):
    """The scenario's edit as GROUND_TRUTH.md writes it, for actions whose edit.before cannot apply.
    Only the exact BUG line and its corrected line from the ground truth are used."""
    gt = scen["ground_truth"]["text"] or ""
    blocks = [b.split("\n", 1)[1] if "\n" in b else b for b in gt.split("```")[1::2]]
    lines = [ln.split("#")[0].rstrip() for b in blocks for ln in b.splitlines() if ln.strip()]
    out = {}
    for a in scen["plan"]["actions"]:
        e = a.get("edit")
        if not e or "before" not in e:
            continue
        content = scen["sources"][e["file"]]["content"]
        if content.count(e["before"]) == 1:
            continue
        bug = [ln for ln in lines if ln.strip() and content.count(ln.strip()) == 1]
        fix = [ln for ln in lines if ln not in bug]
        if len(bug) == 1 and len(fix) == 1:
            out[a["seq"]] = {"file": e["file"], "before": bug[0].strip(), "after": fix[0].strip(),
                             "source": scen["ground_truth"]["file"]}
    key = scen["scenario_id"].replace("scenario_", "")
    for seq, it in (_interpretations().get(key) or {}).items():
        a = next(x for x in scen["plan"]["actions"] if str(x["seq"]) == seq)
        e = a.get("edit") or {}
        if "before" in e and "after" in e:          # the plan has code: it is never replaced by an interpretation
            continue
        out[a["seq"]] = {"file": it["file"], "before": it["before"], "after": it["after"],
                         "source": f"{INTERPRETATIONS} ({_interpretations_version()})",
                         "interpretation": it["interpretation"]}
    return out


INTERPRETATIONS = os.path.join(os.path.dirname(os.path.abspath(__file__)), "scenario_interpretations.json")


def _interp_file():
    with open(INTERPRETATIONS) as f:
        return json.load(f)


def _interpretations():
    return _interp_file()["scenarios"]


def _interpretations_version():
    return _interp_file()["version"]


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--scenarios", required=True, help="the unzipped handoff's scenarios/ directory")
    ap.add_argument("--scenario", action="append", required=True, help="a, b, c, d or e")
    ap.add_argument("--variant", default="ground_truth_edit", choices=("as_planned", "ground_truth_edit"))
    ap.add_argument("--out", required=True)
    a = ap.parse_args(argv)
    for k in a.scenario:
        t = run_scenario(a.scenarios, k, a.out, a.variant)
        print(json.dumps({"scenario": t["scenario_id"], "variant": t["variant"], "ingest": {
            k2: t["ingest"][k2] for k2 in ("raw_lines", "payloads_loaded", "observables")},
            "cops": [(r["cop"], r["label"], r["decision_status"]) for r in t["runtime"]["records"]]}, indent=1))


if __name__ == "__main__":
    main()
