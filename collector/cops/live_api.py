#!/usr/bin/env python3
"""Live sandbox API: start a scenario run and watch it go through the real chain.

One process, standard library only. A run is executed by the existing driver
(cops.runtime.scenario_replay.run_scenario), which sends Claude Code hook
payloads to the unchanged hook collector, curates them with signal_curate,
computes metrics with signal_metrics and runs the 18 COPs with graph.run_case
into the run's own SQLiteStore. This module adds no second runner: it queues a
request, gives it a run id and a directory, records the stage callbacks the
driver makes, and serves what the run wrote.

    python -m cops.live_api                 # from collector/, serves 127.0.0.1:8790
    SIGNAL_SANDBOX_DIR=/path  SIGNAL_API_TOKEN=secret  python -m cops.live_api --port 8790

Nothing here fabricates progress: a stage appears only when the driver reports
it, and every response is read from files the run produced.
"""

import argparse
import json
import os
import queue
import re
import sqlite3
import threading
import time
import traceback
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlparse, parse_qs

from cops.runtime import scenario_replay as SR
from cops.runtime import sandbox_enterprise as SE
from cops.runtime import sandbox_history as SH
from cops.runtime import scenario_ground_truth as GT
from cops.runtime import coverage_matrix as CM
from cops.runtime.persistence import SQLiteStore
from cops import cloud as CL

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.abspath(os.path.join(HERE, "..", ".."))
SCENARIOS_DIR = os.environ.get("SIGNAL_SCENARIOS_DIR",
                               os.path.join(REPO, "experiments", "scenarios_handoff", "scenarios"))
SANDBOX_DIR = os.environ.get("SIGNAL_SANDBOX_DIR", os.path.join(REPO, ".sandbox_runs"))
# Cloud mode (GCP staging): run records and outputs live in SIGNAL_RUN_STORE (gs://bucket); each run is one Cloud
# Run Job execution. SANDBOX_DIR is then only a local cache of completed runs' immutable outputs.
STORE = CL.store_from_env()
STATIC_DIR = os.environ.get("SIGNAL_STATIC_DIR")       # the built dashboard, served beside /api when set

# Block 2: the five handoff scenarios, each evaluated inside the sandbox enterprise (sandbox_enterprise) with the
# tenant's history (sandbox_history).
ENABLED = {"a", "b", "c", "d", "e"}
VARIANTS = ("ground_truth_edit", "as_planned")
STAGES = ("tenant_history", "load_scenario", "agent_execution", "curation", "enterprise_reference", "metrics",
          "cop_evaluation", "persist_trace")
HISTORY_LOCK = threading.Lock()
RUN_ID_RE = re.compile(r"^run_[0-9]{8}T[0-9]{6}Z_[0-9a-f]{8}$")
COP_RE = re.compile(r"^[a-z_]{3,60}$")


def _now():
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())


def new_run_id():
    return f"run_{time.strftime('%Y%m%dT%H%M%SZ', time.gmtime())}_{uuid.uuid4().hex[:8]}"


# ------------------------------------------------------------------ run registry

class Registry:
    """runs.sqlite: one row per requested run, plus an append-only stage log."""

    def __init__(self, root):
        os.makedirs(root, exist_ok=True)
        self.root = root
        self.conn = sqlite3.connect(os.path.join(root, "runs.sqlite"), check_same_thread=False)
        self.lock = threading.Lock()
        with self.lock:
            self.conn.executescript("""
                CREATE TABLE IF NOT EXISTS runs (
                  run_id TEXT PRIMARY KEY, scenario TEXT, scenario_id TEXT, variant TEXT, run_kind TEXT,
                  status TEXT, created_at TEXT, started_at TEXT, finished_at TEXT, error TEXT,
                  session_id TEXT, tenant_id TEXT, idempotency_key TEXT UNIQUE, stages TEXT);
                CREATE TABLE IF NOT EXISTS stage_events (
                  seq INTEGER PRIMARY KEY AUTOINCREMENT, run_id TEXT, at TEXT, stage TEXT,
                  state TEXT, detail TEXT);
            """)
            # A run that was QUEUED or RUNNING when the last process stopped did not finish.
            self.conn.execute("UPDATE runs SET status='FAILED', finished_at=?, "
                              "error='interrupted: the API process stopped before the run finished' "
                              "WHERE status IN ('QUEUED','RUNNING')", (_now(),))
            self.conn.commit()

    def _row(self, cur):
        cols = [d[0] for d in cur.description]
        out = []
        for v in cur.fetchall():
            r = dict(zip(cols, v))
            r["stages"] = json.loads(r["stages"] or "{}")
            r.pop("idempotency_key", None)
            out.append(r)
        return out

    def create(self, scenario, variant, idem=None):
        with self.lock:
            if idem:
                cur = self.conn.execute("SELECT * FROM runs WHERE idempotency_key=?", (idem,))
                found = self._row(cur)
                if found:
                    return found[0], False
            rid = new_run_id()
            stages = {s: {"state": "PENDING"} for s in STAGES}
            self.conn.execute("INSERT INTO runs (run_id, scenario, variant, run_kind, status, created_at, "
                              "idempotency_key, stages) VALUES (?,?,?,?,?,?,?,?)",
                              (rid, scenario, variant, SR.RUN_KIND, "QUEUED", _now(), idem, json.dumps(stages)))
            self.conn.commit()
        return self.get(rid), True

    def get(self, rid):
        with self.lock:
            r = self._row(self.conn.execute("SELECT * FROM runs WHERE run_id=?", (rid,)))
        return r[0] if r else None

    def list(self, limit=50):
        with self.lock:
            return self._row(self.conn.execute("SELECT * FROM runs ORDER BY created_at DESC, run_id DESC "
                                               "LIMIT ?", (limit,)))

    def set(self, rid, **kv):
        with self.lock:
            self.conn.execute(f"UPDATE runs SET {', '.join(f'{k}=?' for k in kv)} WHERE run_id=?",
                              (*kv.values(), rid))
            self.conn.commit()

    def stage(self, rid, stage, state, detail):
        at = _now()
        with self.lock:
            self.conn.execute("INSERT INTO stage_events (run_id, at, stage, state, detail) VALUES (?,?,?,?,?)",
                              (rid, at, stage, state, json.dumps(detail, default=str)))
            if state != "ACTION":
                cur = self.conn.execute("SELECT stages FROM runs WHERE run_id=?", (rid,))
                stages = json.loads(cur.fetchone()[0])
                s = stages.setdefault(stage, {})
                s["state"] = state
                s["started_at" if state == "RUNNING" else "finished_at"] = at
                if detail:
                    s["detail"] = detail
                self.conn.execute("UPDATE runs SET stages=? WHERE run_id=?", (json.dumps(stages, default=str), rid))
            self.conn.commit()

    def stage_events(self, rid, after=0):
        with self.lock:
            cur = self.conn.execute("SELECT seq, at, stage, state, detail FROM stage_events "
                                    "WHERE run_id=? AND seq>? ORDER BY seq", (rid, after))
            return [{"seq": s, "at": a, "stage": st, "state": x, "detail": json.loads(d)}
                    for s, a, st, x, d in cur.fetchall()]


# ------------------------------------------------------------------ worker

class Worker(threading.Thread):
    """One run at a time: the driver writes a hook RAW file and a SQLite store per run."""

    def __init__(self, reg):
        super().__init__(daemon=True)
        self.reg, self.q = reg, queue.Queue()

    def submit(self, rid):
        self.q.put(rid)

    def run(self):
        while True:
            rid = self.q.get()
            try:
                self.execute(rid)
            finally:
                self.q.task_done()

    def execute(self, rid):
        execute(self.reg, rid)


def _local_history(progress):
    with HISTORY_LOCK:
        built = not SH.exists(SANDBOX_DIR)
        if built:
            SH.build(SANDBOX_DIR, SCENARIOS_DIR, progress=progress)
    return built


def execute(reg, rid, ensure_history=_local_history, before_complete=None):
    """One run through the existing chain. The local Worker and the cloud runner job (cops.runner_job) both
    call this; only where the tenant history comes from and where the outputs go differ."""
    r = reg.get(rid)
    rd = run_dir(rid)
    reg.set(rid, status="RUNNING", started_at=_now())
    current = {"stage": None}

    def progress(stage, state, detail):
        if state == "RUNNING":
            current["stage"] = stage
        reg.stage(rid, stage, state, detail)

    try:
        progress("tenant_history", "RUNNING", {})
        built = ensure_history(progress)
        ctx = SH.context(SANDBOX_DIR)
        progress("tenant_history", "COMPLETED", {"tenant_id": SE.TENANT, "sessions": len(ctx["history_sessions"]),
                                                 "digest": ctx["digest"], "built_now": built})
        trace = SR.run_scenario(SCENARIOS_DIR, r["scenario"], SANDBOX_DIR, r["variant"],
                                run_id=rid, run_dir=rd, progress=progress, enterprise=ctx)
        progress("persist_trace", "RUNNING", {})
        n = len(trace["runtime"]["records"])
        detail = {"trace": "trace.json", "cop_records": n}
        if before_complete:
            detail.update(before_complete(rid, rd) or {})
        progress("persist_trace", "COMPLETED", detail)
        reg.set(rid, status="COMPLETED", finished_at=_now(), scenario_id=trace["scenario_id"],
                session_id=trace["session_id"], tenant_id=trace["tenant_id"])
    except Exception as e:  # noqa: BLE001 - the failure is the result
        if current["stage"]:
            reg.stage(rid, current["stage"], "FAILED", {"error": f"{type(e).__name__}: {e}"})
        reg.set(rid, status="FAILED", finished_at=_now(),
                error=f"{type(e).__name__}: {e}\n{traceback.format_exc()[-2000:]}")


def run_dir(rid):
    return os.path.join(SANDBOX_DIR, rid)


# ------------------------------------------------------------------ readers

def _jsonl(path):
    if not os.path.exists(path):
        return None
    with open(path) as f:
        return [json.loads(ln) for ln in f if ln.strip()]


def _trace(rid):
    p = os.path.join(run_dir(rid), "trace.json")
    if not os.path.exists(p):
        return None
    with open(p) as f:
        return json.load(f)


def _store(rid):
    p = os.path.join(run_dir(rid), "cops.sqlite")
    return SQLiteStore(p) if os.path.exists(p) else None


def raw_events(rid):
    """Every hook payload the collector wrote for this run, with its file:line reference."""
    d = os.path.join(run_dir(rid), "raw")
    if not os.path.isdir(d):
        return None
    out = []
    for fn in sorted(os.listdir(d)):
        if not fn.endswith("-claude-RAW.jsonl"):
            continue
        with open(os.path.join(d, fn)) as f:
            for i, ln in enumerate(f, 1):
                if not ln.strip():
                    continue
                try:
                    rec = json.loads(ln)
                except ValueError:
                    out.append({"ref": f"raw/{fn}:{i}", "unparsed": True})
                    continue
                p = rec.get("payload") or rec
                out.append({"ref": f"raw/{fn}:{i}", "received_at": rec.get("received_at"),
                            "hook_event_name": p.get("hook_event_name"), "tool_name": p.get("tool_name"),
                            "tool_use_id": p.get("tool_use_id"), "session_id": p.get("session_id"),
                            "record": rec})
    return out


def observables(rid):
    rows = _jsonl(os.path.join(run_dir(rid), "observables.jsonl"))
    if rows is None:
        return None
    t = _trace(rid)
    prov = {o["observable_id"]: o["source_refs"] for o in (t or {}).get("ingest", {}).get("observable_rows", [])}
    for r in rows:
        r["source_refs"] = prov.get(r["observable_id"])  # None until the trace is written
    return rows


def metrics(rid):
    return _jsonl(os.path.join(run_dir(rid), "metrics.jsonl"))


def model_mode(row, invocations):
    """How each COP's model step ran. Taken from the persisted invocations, never assumed."""
    if not invocations:
        return {"mode": "no_model_call",
                "reason": "dry run with UnavailableProvider: no language model was called for this COP",
                "cop_mode": row.get("cop_mode")}
    if all(i.get("provider") == "none" and str(i.get("error") or "").startswith("unavailable") for i in invocations):
        return {"mode": "no_model_call", "provider_unavailable": len(invocations),
                "reason": "the COP asked for a model step and UnavailableProvider refused it; no language model "
                          "was called (recorded as an unavailable invocation)",
                "cop_mode": row.get("cop_mode")}
    if any(i.get("simulated") for i in invocations):
        return {"mode": "scripted", "invocations": len(invocations)}
    return {"mode": "live", "invocations": len(invocations),
            "providers": sorted({i.get("provider") for i in invocations if i.get("provider")})}


def lifecycle_summary(pa):
    """The stored ActionLifecycle (runtime/actions.py), reduced to what a summary row shows. Read, never derived:
    None when the decision carries no lifecycle."""
    pa = pa or {}
    lc = pa.get("lifecycle")
    if not lc:
        return None
    return {k: lc.get(k) for k in ("stage", "candidate_action", "verified_action", "final_action",
                                   "final_typed_action", "execution_status", "mode", "authorised", "substitute",
                                   "external_effect", "simulated")} | {
        "requested_action": pa.get("requested_action"), "source": "proposed_action.lifecycle"}


def _pending(t):
    """Approval requests the run stopped at (graph.await_approval interrupt). Such a COP has no stored decision:
    the request in the trace is the only record, so it is returned as that, marked persisted=False."""
    return {p.get("cop"): p for p in (t.get("runtime") or {}).get("interrupted") or [] if p.get("cop")}


def cops(rid):
    st = _store(rid)
    if st is None:
        return None
    t = _trace(rid) or {}
    recs = {r["cop"]: r for r in t.get("runtime", {}).get("records", [])}
    order = t.get("runtime", {}).get("order") or []
    hyp = {c["cop"]: c["hypothesis"] for c in (t.get("comparison") or {}).get("cops", [])}
    inv = st.select("cop_llm_invocations")
    out = []
    for row in st.decisions(run_id=rid):
        rec = recs.get(row["cop"], {})
        out.append({"cop": row["cop"], "decision_id": row["decision_id"], "label": row["interpretation"],
                    "decision_status": row["decision_status"], "severity": row["severity"],
                    "verified": row["verified"], "action": row["action"],
                    "execution_status": row["execution_status"],
                    "lifecycle": lifecycle_summary(row.get("proposed_action")),
                    "verifier_summary": _verifier_summary(row.get("verifier_results")),
                    "vs01": rec.get("vs01"),
                    "model": model_mode(row, [i for i in inv if i["decision_id"] == row["decision_id"]]),
                    "hypothesis": hyp.get(row["cop"]),
                    "order": order.index(row["cop"]) if row["cop"] in order else None})
    have = {o["cop"] for o in out}
    for cop, p in _pending(t).items():
        if cop in have:
            continue
        f = p.get("finding") or {}
        out.append({"cop": cop, "decision_id": None, "label": f.get("label"), "decision_status": f.get("status"),
                    "severity": None, "verified": f.get("verified"), "action": p.get("action"),
                    "execution_status": "AWAITING_APPROVAL", "persisted": False,
                    "lifecycle": {"stage": "AWAITING_APPROVAL", "requested_action": p.get("action"),
                                  "final_action": p.get("action"), "final_typed_action": p.get("typed_action"),
                                  "execution_status": "AWAITING_APPROVAL", "external_effect": False,
                                  "source": "runtime.interrupted (approval request; no decision stored yet)"},
                    "verifier_summary": {}, "vs01": None, "model": None, "hypothesis": hyp.get(cop),
                    "order": order.index(cop) if cop in order else None})
    out.sort(key=lambda x: (x["order"] is None, x["order"]))
    return out


def _verifier_summary(vr):
    s = {}
    for v in vr or []:
        s[v.get("result")] = s.get(v.get("result"), 0) + 1
    return s


def handoff(t, cop, pa, triage):
    """PASS_TO_COP / REQUEST_COP_SUPPORT: the receiving COP the referral names, the referral record, and whether
    the receiver's decision in this run actually consumed anything from this COP (runtime.consumption)."""
    rcpt_task = ((pa or {}).get("dry_run_receipt") or {}).get("task") or {}
    ref = (triage or {}).get("referral") or {}
    receiver = rcpt_task.get("receiver") or ref.get("receiver")
    if not receiver and not ref:
        return None
    consumed = [c for c in (t.get("runtime") or {}).get("consumption") or []
                if c.get("consumer") == receiver and c.get("producer") == cop]
    decided = any(r.get("cop") == receiver for r in (t.get("runtime") or {}).get("records") or [])
    return {"receiver": receiver, "referral_id": rcpt_task.get("referral_id") or ref.get("referral_id"),
            "referral_status": rcpt_task.get("status") or ref.get("status"), "kind": ref.get("kind"),
            "reason": ref.get("reason"), "returns": ref.get("returns"), "receipt_note": rcpt_task.get("created"),
            "receiver_decided_in_run": decided, "receiver_consumed": consumed,
            "handoff_recorded": bool(consumed)}


def cop_detail(rid, cop):
    st = _store(rid)
    if st is None:
        return None
    t = _trace(rid) or {}
    rows = st.decisions(run_id=rid, cop=cop)
    if not rows:
        p = _pending(t).get(cop)
        if p is None:
            return None
        return {"decision": None, "persisted": False, "pending_approval": p,
                "source": "runtime.interrupted: the run stopped at this approval request; no decision is stored"}
    row = rows[-1]
    rec = next((r for r in t.get("runtime", {}).get("records", []) if r["cop"] == cop), {})
    did = row["decision_id"]
    tools = st.select("cop_tool_calls", "decision_id = ?", (did,))
    inv = st.select("cop_llm_invocations", "decision_id = ?", (did,))
    pa = row.get("proposed_action") or {}
    triage = (row.get("finding") or {}).get("triage") or (rec.get("detail") or {}).get("triage")
    approvals = [a for a in (t.get("runtime") or {}).get("approvals") or []
                 if (a.get("request") or {}).get("cop") == cop]
    return {"decision": row, "questions": rec.get("questions"), "vs01": rec.get("vs01"),
            "missing_evidence": rec.get("missing_evidence"), "missing_dependencies": rec.get("missing_dependencies"),
            "upstream_used": rec.get("upstream_used"), "memory_write": rec.get("memory_write"),
            "tool_calls": tools, "llm_invocations": inv, "model": model_mode(row, inv),
            "provenance": provenance(rid, row, tools),
            "triage": triage, "approvals": approvals, "handoff": handoff(t, cop, pa, triage)}


def provenance(rid, row, tools):
    """Resolve each evidence ref down the chain: metric -> observable -> RAW hook line."""
    refs = list(row.get("evidence_refs") or [])
    for c in (row.get("finding") or {}).get("claims") or []:
        refs += c.get("evidence_refs") or []
    seen, out = set(), []
    ms = {m["metric_id"]: m for m in metrics(rid) or []}
    obs = {o["observable_id"]: o for o in observables(rid) or []}
    tl = {t["tool_call_id"]: t for t in tools}
    st = _store(rid)
    # The run's store also holds the tenant history it was seeded with: a cited finding may be an earlier session's.
    findings = {(d.get("finding") or {}).get("finding_id"): {"cop": d["cop"], "decision_id": d["decision_id"],
                                                             "label": d["interpretation"], "run_id": d["run_id"],
                                                             "session_id": d["session_id"],
                                                             "this_run": d["run_id"] == rid}
                for d in (st.select("cop_decisions") if st else [])}
    for ref in refs:
        if ref in seen:
            continue
        seen.add(ref)
        kind, _, key = ref.partition(":")
        node = {"ref": ref, "kind": kind}
        if kind == "metric":
            m = ms.get(key)
            if m is None:
                node["resolved"] = False
                node["reason"] = "metric not computed in this run"
            else:
                node.update(resolved=True, metric_event_id=m["metric_event_id"], value=m["value"],
                            state=m["state"], basis=m.get("basis"), observables=[],
                            observable_refs_recorded=bool(m.get("evidence_refs")))
                if not m.get("evidence_refs"):
                    node["note"] = ("signal_metrics recorded no per-observable refs for this metric; "
                                    "it was computed over the session's observables as a whole")
                for oref in m.get("evidence_refs") or []:
                    oid = oref.split(":", 1)[1] if oref.startswith("observable:") else oref
                    o = obs.get(oid)
                    node["observables"].append(
                        {"observable_id": oid, "observable_type": (o or {}).get("observable_type"),
                         "raw_refs": (o or {}).get("source_refs")} if o else
                        {"observable_id": oid, "resolved": False})
        elif kind == "tool":
            t = tl.get(key)
            node.update(resolved=t is not None, tool_call=t)
        elif kind == "finding":
            f = findings.get(key)
            node.update(resolved=f is not None, **(f or {"reason": "no finding with that id in this run"}))
        else:
            node.update(resolved=None, reason="reference kind is not resolved by this API")
        out.append(node)
    return out


def memory(rid):
    """The run's store starts as a copy of the tenant history, so records are marked by the run that wrote them."""
    st = _store(rid)
    if st is None:
        return None
    recs = st.select("cop_memory_records")
    for r in recs:
        prov = r.get("provenance") or {}
        r["written_by_this_run"] = prov.get("run_id") == rid
    return {"records": recs, "access_log": st.select("cop_memory_access_log", "case_id = ?", (f"scenario:{rid}",))}


def ground_truth(rid):
    t = _trace(rid)
    if t is None:
        return None
    return GT.evaluate(t["scenario_id"].replace("scenario_", ""), t)


def coverage(rid):
    if _trace(rid) is None or _store(rid) is None:
        return None
    return CM.run_cells(run_dir(rid))


def references(rid):
    p = os.path.join(run_dir(rid), "artifacts.json")
    if not os.path.exists(p):
        return None
    with open(p) as f:
        return json.load(f)


def enterprise():
    d = SE.describe()
    if STORE is not None:
        d["history"] = {"history_version": SH.HISTORY_VERSION,
                        "stored": bool(STORE.list(CL.history_key(SE.TENANT, SH.HISTORY_VERSION)))}
    else:
        d["history"] = SH.manifest(SANDBOX_DIR) if SH.exists(SANDBOX_DIR) else None
    return d


def scenarios():
    out = []
    for key in "abcde":
        d = os.path.join(SCENARIOS_DIR, f"scenario_{key}")
        if not os.path.isdir(d):
            continue
        try:
            s = SR.load_scenario(SCENARIOS_DIR, key)
            name, sid, n = s["name"], s["scenario_id"], len(s["plan"]["actions"])
        except Exception as e:  # noqa: BLE001
            name, sid, n = f"unreadable: {e}", f"scenario_{key}", None
        out.append({"key": key, "scenario_id": sid, "name": name, "actions": n, "enabled": key in ENABLED,
                    "variants": list(VARIANTS),
                    "ticket": SE.TICKETS.get(key),
                    "reason": None if key in ENABLED else "not enabled"})
    return out


_ACTIONS_CACHE = {}


def run_actions(rid):
    """One row per COP of a completed run: finding, stored lifecycle stage, requested and final action. A completed
    run's outputs are immutable, so the rows are cached per run."""
    if rid in _ACTIONS_CACHE:
        return _ACTIONS_CACHE[rid]
    rows = cops(rid)
    if rows is None:
        return None
    t = _trace(rid) or {}
    camp = t.get("campaign") or {}
    out = {"run_id": rid, "session_id": t.get("session_id"), "scenario_id": t.get("scenario_id"),
           "variant": t.get("variant"), "run_kind": t.get("run_kind"),
           "campaign_id": camp.get("campaign_id"), "campaign": camp.get("campaign"),
           "episode": camp.get("episode"), "key": camp.get("key"), "action_mode": camp.get("action_mode"),
           "mode": (t.get("runtime") or {}).get("mode"),
           "cops": [{k: r.get(k) for k in ("cop", "order", "label", "decision_status", "verified", "action",
                                          "execution_status", "lifecycle", "persisted")} for r in rows]}
    _ACTIONS_CACHE[rid] = out
    return out


def actions(reg, limit=60):
    """Campaign-level action view: the action rows of the most recent completed runs, oldest first, each tagged
    with the campaign its trace names (stress-test runs) or none (single Sandbox runs)."""
    out = []
    for run in reg.list(limit):
        if run["status"] != "COMPLETED":
            continue
        rid = run["run_id"]
        if STORE is not None and not os.path.exists(os.path.join(run_dir(rid), "trace.json")):
            try:
                CL.download_prefix(STORE, f"runs/{rid}/out", run_dir(rid))
            except Exception:  # noqa: BLE001
                continue
        r = run_actions(rid)
        if r is not None:
            out.append({**r, "created_at": run.get("created_at"), "scenario": run.get("scenario")})
    out.sort(key=lambda r: (r.get("created_at") or "", r["run_id"]))
    return out


# ------------------------------------------------------------------ HTTP

class Handler(BaseHTTPRequestHandler):
    reg = None
    worker = None
    token = None

    def log_message(self, *a):  # quiet
        pass

    def _send(self, code, body):
        data = json.dumps(body, default=str).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(data)

    def _auth(self):
        if not self.token:
            return True
        if self.headers.get("Authorization") == f"Bearer {self.token}":
            return True
        self._send(401, {"error": "unauthorized"})
        return False

    def do_POST(self):
        if not self._auth():
            return
        if urlparse(self.path).path != "/api/runs":
            return self._send(404, {"error": "not found"})
        try:
            body = json.loads(self.rfile.read(int(self.headers.get("Content-Length") or 0)) or b"{}")
        except ValueError:
            return self._send(400, {"error": "body is not JSON"})
        key = str(body.get("scenario", "")).lower().removeprefix("scenario_")
        variant = body.get("variant", "ground_truth_edit")
        if key not in ENABLED:
            return self._send(400, {"error": f"scenario {key!r} is not enabled", "enabled": sorted(ENABLED)})
        if variant not in VARIANTS:
            return self._send(400, {"error": f"variant must be one of {VARIANTS}"})
        run, created = self.reg.create(key, variant, self.headers.get("Idempotency-Key"))
        if created:
            self.worker.submit(run["run_id"])
        self._send(202 if created else 200, run)

    def _static(self, path):
        root = os.path.realpath(STATIC_DIR)
        p = os.path.realpath(os.path.join(root, path.lstrip("/")))
        if not p.startswith(root + os.sep) or not os.path.isfile(p):
            p = os.path.join(root, "index.html")                 # single-page app
        ctype = {".html": "text/html", ".js": "text/javascript", ".css": "text/css", ".svg": "image/svg+xml",
                 ".png": "image/png", ".json": "application/json", ".ico": "image/x-icon",
                 ".woff2": "font/woff2"}.get(os.path.splitext(p)[1], "application/octet-stream")
        with open(p, "rb") as f:
            data = f.read()
        self.send_response(200)
        self.send_header("Content-Type", ctype)
        self.send_header("Cache-Control", "no-cache" if p.endswith(".html") else "public, max-age=3600")
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        u = urlparse(self.path)
        if STATIC_DIR and not u.path.startswith("/api/") and u.path != "/api":
            return self._static(u.path)
        if not self._auth():
            return
        parts = [p for p in u.path.split("/") if p]
        q = parse_qs(u.query)
        if parts == ["api", "health"]:
            return self._send(200, {"ok": True, "scenarios_dir": os.path.isdir(SCENARIOS_DIR),
                                    "run_kind": SR.RUN_KIND, "driver_version": SR.VERSION,
                                    "mode": "cloud" if STORE is not None else "local",
                                    "commit": os.environ.get("SIGNAL_COMMIT")})
        if parts == ["api", "scenarios"]:
            return self._send(200, scenarios())
        if parts == ["api", "enterprise"]:
            return self._send(200, enterprise())
        if parts == ["api", "runs"]:
            return self._send(200, self.reg.list())
        if parts == ["api", "actions"]:
            return self._send(200, actions(self.reg, int((q.get("limit") or ["60"])[0] or 60)))
        if len(parts) < 3 or parts[:2] != ["api", "runs"] or not RUN_ID_RE.match(parts[2]):
            return self._send(404, {"error": "not found"})
        rid = parts[2]
        run = self.reg.get(rid)
        if run is None:
            return self._send(404, {"error": "unknown run"})
        sub = parts[3:]
        if STORE is not None and run["status"] == "COMPLETED" and not os.path.exists(
                os.path.join(run_dir(rid), "trace.json")):
            CL.download_prefix(STORE, f"runs/{rid}/out", run_dir(rid))
        if not sub:
            return self._send(200, run)
        if sub == ["stages"]:
            after = int((q.get("after") or ["0"])[0] or 0)
            return self._send(200, self.reg.stage_events(rid, after))
        readers = {"events": raw_events, "observables": observables, "metrics": metrics, "cops": cops,
                   "memory": memory, "ground_truth": ground_truth, "coverage": coverage, "references": references}
        if len(sub) == 1 and sub[0] in readers:
            data = readers[sub[0]](rid)
        elif len(sub) == 2 and sub[0] == "cops" and COP_RE.match(sub[1]):
            data = cop_detail(rid, sub[1])
            if data is None and run["status"] == "COMPLETED":
                return self._send(404, {"error": "no decision for that COP in this run"})
        elif sub == ["trace"]:
            data = _trace(rid)
        else:
            return self._send(404, {"error": "not found"})
        if data is None:
            # Not produced (yet). Say so instead of returning an empty list that reads as "nothing happened".
            return self._send(409, {"error": "not produced by this run yet", "status": run["status"],
                                    "stages": run["stages"]})
        self._send(200, data)


def make_server(host="127.0.0.1", port=8790, token=None):
    os.makedirs(SANDBOX_DIR, exist_ok=True)
    if STORE is not None:
        reg = CL.CloudRegistry(STORE, STAGES, SR.RUN_KIND, _now, new_run_id)
        if os.environ.get("SIGNAL_RUNNER_JOB") == "local-process":
            worker = CL.ProcessLauncher(reg, os.path.join(REPO, "collector"))
        else:
            worker = CL.JobLauncher(reg, os.environ["SIGNAL_GCP_PROJECT"], os.environ["SIGNAL_GCP_REGION"],
                                    os.environ["SIGNAL_RUNNER_JOB"])
    else:
        reg = Registry(SANDBOX_DIR)
        worker = Worker(reg)
    worker.start()
    H = type("H", (Handler,), {"reg": reg, "worker": worker, "token": token})
    return ThreadingHTTPServer((host, port), H), reg, worker


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--host", default=os.environ.get("SIGNAL_API_HOST", "127.0.0.1"))
    ap.add_argument("--port", type=int, default=int(os.environ.get("PORT") or os.environ.get("SIGNAL_API_PORT", 8790)))
    a = ap.parse_args(argv)
    srv, _, _ = make_server(a.host, a.port, os.environ.get("SIGNAL_API_TOKEN") or None)
    print(f"live sandbox API on http://{a.host}:{a.port}  runs in {SANDBOX_DIR}")
    srv.serve_forever()


if __name__ == "__main__":
    main()
