// Pure helpers for the Sandbox page: how the run service's stage reports (collector/cops/live_api.py STAGES,
// written by cops.live_api.execute and cops.runtime.scenario_replay) are grouped and labelled, and what the
// stored trace says about verification, triage, actions and persistence. No value is invented here: every
// function reads a field the backend wrote, and returns null when it is absent.

// Backend stage order (live_api.STAGES): tenant_history, load_scenario, agent_execution, curation,
// enterprise_reference, metrics, cop_evaluation, persist_trace.
export const GROUPS = [
  { key: "task", name: "Task execution", backend: ["load_scenario", "agent_execution"],
    help: "The task plan is loaded and the agent's tool calls run in an isolated workspace (scripted replay)." },
  { key: "telemetry", name: "Collector telemetry", backend: ["agent_execution"],
    help: "Hooks send every agent event to the collector while the session runs; the collector writes them unmodified." },
  { key: "curation", name: "Curation & observables", backend: ["curation"],
    help: "Raw events are parsed, typed and normalised into observables, each keeping a pointer to its raw record." },
  { key: "reference", name: "Enterprise reference context", backend: ["tenant_history", "enterprise_reference"],
    help: "The organisation's earlier sessions and reference sets (policies, registry, quotas) are attached." },
  { key: "metrics", name: "Signals & metrics", backend: ["metrics"],
    help: "Metrics are calculated from the observables; each carries a state against its thresholds." },
  { key: "cops", name: "COP evaluation", backend: ["cop_evaluation"],
    help: "The 18 COPs answer their behavioural questions. Completing this stage does not mean each COP had enough evidence." },
  { key: "verify", name: "Verification, actions & persistence", backend: ["cop_evaluation", "persist_trace"],
    help: "Independent verifiers check each decision inside its COP evaluation; actions are proposed and authorised; everything is stored." },
];

export const STAGE_NAMES = {
  tenant_history: "Organisation history", load_scenario: "Task plan", agent_execution: "Agent session",
  curation: "Curation", enterprise_reference: "Reference sets", metrics: "Metric calculation",
  cop_evaluation: "COP evaluation", persist_trace: "Persistence",
};

export const isActive = (run) => !!run && (run.status === "QUEUED" || run.status === "RUNNING");

const stage = (run, k) => ((run && run.stages) || {})[k] || { state: "PENDING" };

// Display state of one backend stage, given the run it belongs to.
export function stageState(run, k) {
  const s = stage(run, k).state;
  if (s === "FAILED") return "failed";
  if (s === "COMPLETED") return "completed";
  if (s === "RUNNING") return run.status === "FAILED" ? "interrupted" : "running";
  return run.status === "FAILED" || run.status === "COMPLETED" ? "not_reached" : "waiting";
}

// A group is only as far along as its least advanced backend stage; a failure anywhere shows.
export function groupState(run, g) {
  const st = g.backend.map((k) => stageState(run, k));
  if (st.includes("failed")) return "failed";
  if (st.includes("interrupted")) return "interrupted";
  if (st.every((s) => s === "completed")) return "completed";
  if (st.includes("running") || (st.includes("completed") && st.includes("waiting"))) return "running";
  if (st.includes("completed") && st.includes("not_reached")) return "incomplete";
  if (st.includes("not_reached")) return "not_reached";
  return "waiting";
}

export const STATE_LABEL = { waiting: "Waiting", running: "Running", completed: "Completed", failed: "Failed",
  interrupted: "Stopped while running", not_reached: "Not reached", incomplete: "Incomplete" };

const ms = (t) => (t ? new Date(t).getTime() : null);
export function stageSeconds(run, k) {
  const s = stage(run, k);
  return s.started_at && s.finished_at ? Math.max(0, Math.round((ms(s.finished_at) - ms(s.started_at)) / 1000)) : null;
}
// Wall time from the first start to the last finish of the group's backend stages, when all have both.
export function groupSeconds(run, g) {
  const ss = g.backend.map((k) => stage(run, k));
  if (ss.some((s) => !s.started_at || !s.finished_at)) return null;
  return Math.max(0, Math.round((Math.max(...ss.map((s) => ms(s.finished_at))) - Math.min(...ss.map((s) => ms(s.started_at)))) / 1000));
}

// The one or two figures each stage reported itself (stage detail); null when not reported.
export function groupCounts(run, g) {
  const d = (k) => stage(run, k).detail || null;
  switch (g.key) {
    case "task": return d("load_scenario") || d("agent_execution") ? [
      d("load_scenario") && ["planned actions", d("load_scenario").actions],
      d("agent_execution") && ["failed actions", d("agent_execution").actions_failed]].filter(Boolean) : null;
    case "telemetry": return d("agent_execution") && d("agent_execution").hook_payloads_sent != null
      ? [["events sent", d("agent_execution").hook_payloads_sent]] : null;
    case "curation": return d("curation") && d("curation").observables != null
      ? [["raw records", d("curation").raw_lines], ["observables", d("curation").observables]] : null;
    case "reference": return d("enterprise_reference") ? [["reference sets", (d("enterprise_reference").artifacts || []).length],
      ["earlier sessions", d("enterprise_reference").history_sessions]] : d("tenant_history") ? [["earlier sessions", d("tenant_history").sessions]] : null;
    case "metrics": return d("metrics") && d("metrics").metric_events != null ? [["metrics", d("metrics").metric_events]] : null;
    case "cops": return d("cop_evaluation") && stage(run, "cop_evaluation").state === "COMPLETED"
      ? [["COPs evaluated", d("cop_evaluation").cops], ["interrupted", d("cop_evaluation").interrupted]] : null;
    case "verify": return d("persist_trace") && d("persist_trace").cop_records != null ? [["decisions stored", d("persist_trace").cop_records]] : null;
    default: return null;
  }
}

// Session and organisation are written to the run record only when the run completes; until then they are
// reported by the stages that produce them.
export function runIdentity(run) {
  if (!run) return { session_id: null, tenant_id: null };
  return {
    session_id: run.session_id || (stage(run, "agent_execution").detail || {}).session_id || null,
    tenant_id: run.tenant_id || (stage(run, "enterprise_reference").detail || {}).tenant_id
      || (stage(run, "tenant_history").detail || {}).tenant_id || null,
  };
}

// Per-COP governance outcome from a stored trace record (decision-record-1): the finding, how strongly the
// verifier supports it, the triage outcome, and the proposed action with its authority and execution state.
export function copOutcome(rec) {
  const d = rec.detail || {};
  const f = d.finding || {};
  const vs = d.verification_support || rec.vs01 || {};
  const tr = d.triage || {};
  const pa = d.proposed_action || rec.proposed_action || {};
  const vr = rec.verifier_results || d.verifier_results || [];
  const tally = {};
  vr.forEach((v) => { tally[v.result] = (tally[v.result] || 0) + 1; });
  return {
    cop: rec.cop, label: rec.label, decision_status: rec.decision_status,
    substantive: rec.decision_status === "SUBSTANTIVE",
    candidate: !!f.finding_id, published: !!rec.verified,
    candidate_verification: (tr.evidence_support || {}).candidate_verification || null,
    support: vs.decision || null, support_basis: vs.basis || null,
    triage: tr.outcome || null, triage_reason: tr.outcome_reason || null,
    checks: tally, failed_checks: vr.filter((v) => v.result === "FAIL").map((v) => v.check_id),
    missing_evidence: f.missing_evidence || rec.missing_evidence || [],
    action: pa.action || pa.typed_action || null, requires_approval: pa.requires_approval ?? null,
    authorised: pa.authorised ?? null, authority_tier: pa.authority_tier || null, approval: pa.approval || null,
    execution_status: pa.execution_status || null, execution_outcome: pa.execution_outcome || null,
  };
}

// An action counts as executed only when the backend says so (EXECUTED_MOCK, EXECUTED_SANDBOX). NOT_EXECUTED_*,
// AWAITING_APPROVAL, APPROVAL_REJECTED and EXECUTION_FAILED never do.
export const executed = (o) => !!o.execution_status && String(o.execution_status).startsWith("EXECUTED_");
export const proposed = (o) => !!o.action && o.action !== "NONE";

export function tally(list, key) {
  const t = {};
  list.forEach((o) => { const v = o[key] ?? "not recorded"; t[v] = (t[v] || 0) + 1; });
  return Object.entries(t).sort((a, b) => b[1] - a[1]);
}

// Cross-checks between the run record, its stage reports and its stored outputs. Each item says what was
// compared and whether the values agree; a mismatch is shown, never corrected.
export function consistency(run, out) {
  const out_ = out || {};
  const t = out_.trace || null;
  const sid = runIdentity(run).session_id;
  const d = (k) => (((run || {}).stages || {})[k] || {}).detail || {};
  const c = [];
  const add = (check, a, b) => c.push({ check, a, b, ok: a == null || b == null ? null : JSON.stringify(a) === JSON.stringify(b) });
  if (t) {
    add("Run id: run record vs stored trace", run.run_id, t.run_id);
    add("Session id: run record vs stored trace", sid, t.session_id);
    add("Telemetry events: stage report vs stored trace", d("agent_execution").hook_payloads_sent, (t.execution || {}).hook_payloads_sent);
    add("COP decisions: stage report vs stored trace", d("cop_evaluation").cops, ((t.runtime || {}).records || []).length);
    add("Decisions stored: persistence report vs stored trace", d("persist_trace").cop_records, ((t.runtime || {}).persisted || {}).cop_decisions);
  }
  if (out_.events) add("Raw events: stage report vs stored raw records", d("curation").raw_lines, out_.events.length);
  if (out_.observables) add("Observables: stage report vs stored observables", d("curation").observables, out_.observables.length);
  if (out_.metrics) add("Metrics: stage report vs stored metrics", d("metrics").metric_events, out_.metrics.length);
  if (out_.observables && sid) add("Session id on every observable", true, out_.observables.every((o) => o.session_id === sid));
  if (run && run.started_at && run.finished_at) add("Run finished after it started", true, new Date(run.finished_at) >= new Date(run.started_at));
  return c;
}

// Local time with the viewer's time zone named, e.g. "03/12/2026, 14:51:12 GMT+5:30".
export const whenTz = (t) => (t ? new Date(t).toLocaleString(undefined, { timeZoneName: "short" }) : null);

// Polling guard: answers can arrive out of order (a slow earlier request after a faster later one). Each
// request takes a ticket; an answer is applied only if no later-ticketed answer was applied before it and it
// still belongs to the run being shown.
export function latestOnly() {
  let issued = 0, applied = 0;
  return {
    ticket: () => ++issued,
    accept: (n) => { if (n <= applied) return false; applied = n; return true; },
  };
}

// The operator identity the collector could establish independently of the declared value. The hook payloads
// carry no user field, so this is null unless a curated observable holds a non-declared operator id.
export function verifiedOperator(trace) {
  const rows = (((trace || {}).ingest || {}).observable_rows) || [];
  const v = rows.map((r) => r.operator_id).find((x) => x);
  return v || null;
}

// Per-run summary counts read from the stored trace; null where the trace has no such value.
export function runSummary(run, trace) {
  const d = (k) => stage(run, k).detail || {};
  const ex = (trace || {}).execution || {};
  const ct = ex.coding_task || null;
  const rt = (trace || {}).runtime || {};
  const outs = (rt.records || []).map(copOutcome);
  return {
    task: ct ? { passed: ct.final_test_run_passed, test_runs: ct.test_runs, test_runs_failed: ct.test_runs_failed,
      edits_applied: ct.edits_applied, edits_failed: ct.edits_failed } : null,
    actions: (ex.actions || []).length || null, actions_failed: (ex.actions || []).filter((a) => !a.ok).length,
    raw_events: d("curation").raw_lines ?? null, observables: d("curation").observables ?? null,
    metrics: d("metrics").metric_events ?? null,
    cops: trace ? outs.length : null,
    support: trace ? tally(outs, "support") : null,
    proposed: trace ? outs.filter(proposed).length : null,
    executed: trace ? outs.filter(executed).length : null,
    persisted: rt.persisted || null, stored: d("persist_trace").stored ?? null,
  };
}
