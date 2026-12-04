// The COP action lifecycle as stored by the runtime, for display. Pure functions, no React.
//
// Source of truth: collector/cops/runtime/actions.py (ActionLifecycle, attached by graph.authority_check /
// execute_action as proposed_action.lifecycle) and collector/cops/authority.py (the action vocabulary and the
// typed taxonomy). Nothing here decides an action or re-runs a check: every value is read from the stored
// decision (cop_decisions row or the trace's decision record) and returned as null when it is absent.
//
// Two record shapes are accepted:
//   trace record  runtime.records[i] of trace.json: {cop, label, verified, vs01, detail: {finding, verifier_results,
//                 triage, proposed_action, tool_calls}}
//   COP detail    GET /api/runs/<id>/cops/<cop>: {decision: cop_decisions row, triage, handoff, approvals, provenance,
//                 tool_calls} or {pending_approval} for a COP the run stopped at.

// The canonical action vocabulary (models.ACTIONS). Never replaced: every other name is shown beside it.
export const ACTIONS = ["NONE", "WATCH", "ALERT", "INSTRUCT", "REQUEST_CONTEXT", "REQUEST_APPROVAL", "PASS_TO_COP",
  "ESCALATE", "PAUSE", "BLOCK"];

// The six action groups of the typed taxonomy (authority.TAXONOMY, field `group`; headings from the comments that
// separate them in authority.py). They group actions for presentation; they are not actions.
export const GROUPS = {
  none: "No action", observation: "Observation & evidence", guidance: "Agent guidance",
  coordination: "Coordination", permission: "Permission & intervention", recovery: "Recovery",
};

// authority.TAXONOMY: typed name -> [group, authority tier, legacy alias]. tests/test_action_lifecycle_view.py
// checks this table against the Python taxonomy, so it cannot drift.
export const TAXONOMY = {
  NONE: ["none", "OBSERVE", "NONE"],
  WATCH: ["observation", "RECORD", "WATCH"],
  REQUEST_CONTEXT: ["observation", "REQUEST", "REQUEST_CONTEXT"],
  COLLECT_EVIDENCE: ["observation", "OBSERVE", "NONE"],
  RECHECK: ["observation", "OBSERVE", "NONE"],
  SCHEDULE_REVIEW: ["observation", "RECORD", "WATCH"],
  INSTRUCT: ["guidance", "RECOMMEND", "INSTRUCT"],
  REQUEST_CORRECTION: ["guidance", "RECOMMEND", "INSTRUCT"],
  RETRY_WITH_CONSTRAINTS: ["guidance", "RECOMMEND", "INSTRUCT"],
  CHANGE_EXECUTION_PLAN: ["guidance", "RECOMMEND", "INSTRUCT"],
  ALERT: ["coordination", "ALERT", "ALERT"],
  REQUEST_COP_SUPPORT: ["coordination", "NOTIFY", "PASS_TO_COP"],
  DELEGATE_TO_SPECIALIST: ["coordination", "NOTIFY", "PASS_TO_COP"],
  ESCALATE: ["coordination", "INITIATE", "ESCALATE"],
  OPEN_INCIDENT: ["coordination", "INITIATE", "ESCALATE"],
  REQUEST_APPROVAL: ["permission", "REQUEST", "REQUEST_APPROVAL"],
  HOLD_TOOL_CALL: ["permission", "INTERVENE", "BLOCK"],
  PAUSE_SESSION: ["permission", "INTERVENE", "PAUSE"],
  BLOCK_OPERATION: ["permission", "INTERVENE", "BLOCK"],
  RESTRICT_CAPABILITY: ["permission", "INTERVENE", "BLOCK"],
  STOP_SESSION: ["permission", "INTERVENE", "PAUSE"],
  REQUEST_ROLLBACK: ["recovery", "INITIATE", "ESCALATE"],
  RESTART_ISOLATED_SESSION: ["recovery", "INTERVENE", "PAUSE"],
  VERIFY_RECOVERY: ["recovery", "OBSERVE", "NONE"],
  RELEASE_HOLD: ["recovery", "INTERVENE", "BLOCK"],
};
// authority.LEGACY_TO_TYPED
const LEGACY_TO_TYPED = { NONE: "NONE", WATCH: "WATCH", ALERT: "ALERT", PASS_TO_COP: "REQUEST_COP_SUPPORT",
  REQUEST_CONTEXT: "REQUEST_CONTEXT", REQUEST_APPROVAL: "REQUEST_APPROVAL", INSTRUCT: "INSTRUCT", ESCALATE: "ESCALATE",
  PAUSE: "PAUSE_SESSION", BLOCK: "BLOCK_OPERATION" };

export const typed = (a) => (a == null ? null : LEGACY_TO_TYPED[a] || a);
export const legacy = (a) => (a == null ? null : ACTIONS.includes(a) ? a : (TAXONOMY[a] || [])[2] || a);
export const groupOf = (a) => (a == null ? null : (TAXONOMY[typed(a)] || [])[0] || null);
export const tierOf = (a) => (a == null ? null : (TAXONOMY[typed(a)] || [])[1] || null);
export const intervenes = (a) => tierOf(a) === "INTERVENE";

// The nine stages of actions.STAGES, in their order there.
export const STAGES = {
  NO_ACTION_PROPOSED: { name: "No action", tone: "mute",
    help: "The final action is NONE. NONE is an explicit outcome recorded with the decision, not missing information." },
  PROPOSAL_WITHDRAWN: { name: "Proposal withdrawn", tone: "warn",
    help: "The COP proposed an action, but its finding failed verification or its required evidence was missing, so the proposal was withdrawn." },
  REJECTED_BY_AUTHORITY: { name: "Rejected by authority", tone: "danger",
    help: "The proposed action failed the authority check (AU-01) for this COP and mode. A substitute, if any, is shown separately." },
  AWAITING_APPROVAL: { name: "Awaiting approval", tone: "accent",
    help: "Authorised by the authority layer and waiting for a human decision. Nothing has been applied." },
  APPROVAL_REJECTED: { name: "Approval rejected", tone: "danger",
    help: "A reviewer (or a malformed answer) declined the action. Nothing was applied." },
  AUTHORISED_DRY_RUN: { name: "Authorised (dry run)", tone: "body",
    help: "Authorised; a dry-run adapter recorded what the action would do. Nothing was delivered and nobody was notified." },
  AUTHORISED_NO_EFFECT: { name: "Authorised (no effect)", tone: "body",
    help: "Authorised informational action outside dry run (WATCH, PASS_TO_COP and similar): nothing to enforce." },
  EXECUTED: { name: "Executed", tone: "good",
    help: "Carried out by an enforcement gateway and its outcome confirmed. In this runtime that gateway is a mock or the local sandbox endpoint, so it is simulated." },
  FAILED_OR_UNCONFIRMED: { name: "Failed or unconfirmed", tone: "danger",
    help: "The gateway raised, or the outcome could not be observed. Not treated as done." },
};
export const STAGE_ORDER = Object.keys(STAGES);

const RES = ["PASS", "WARN", "FAIL", "NOT_RUN"];
// Checks about the action rather than the finding (verifiers.verify_action).
const ACTION_CHECKS = ["AU-01", "AU-02", "PE-01", "EX-01"];

// ------------------------------------------------------------------ input normalisation

function norm(src) {
  if (!src) return null;
  if (src.pending_approval) {
    const p = src.pending_approval;
    return { cop: p.cop, pending: p, finding: p.finding || {}, label: (p.finding || {}).label, verified: (p.finding || {}).verified,
      verifier_results: [], proposed_action: null, triage: p.triage || null, tool_calls: [], provenance: null, handoff: null,
      approvals: [], decision_id: null, run_id: null, session_id: null };
  }
  if (src.decision) {
    const d = src.decision;
    const f = d.finding || {};
    return { cop: d.cop, finding: f, label: d.interpretation || f.label, verified: d.verified, decision_status: d.decision_status,
      verifier_results: d.verifier_results || [], proposed_action: d.proposed_action || null,
      triage: src.triage || f.triage || null, tool_calls: src.tool_calls || [], provenance: src.provenance || null,
      handoff: src.handoff || null, approvals: src.approvals || [], vs01: src.vs01 || f.verification_support || null,
      rejected_candidate: f.rejected_candidate || null, questions: src.questions || null,
      decision_id: d.decision_id, run_id: d.run_id, session_id: d.session_id, mode: d.mode };
  }
  const det = src.detail || {};
  const f = det.finding || {};
  return { cop: src.cop, finding: f, label: src.label || f.label, verified: src.verified ?? f.verified,
    decision_status: src.decision_status || f.status, verifier_results: det.verifier_results || src.verifier_results || [],
    proposed_action: det.proposed_action || null, triage: det.triage || null, tool_calls: det.tool_calls || [],
    provenance: null, handoff: src.handoff || null, approvals: [], vs01: det.verification_support || src.vs01 || null,
    rejected_candidate: det.rejected_candidate || null, questions: src.questions || null,
    decision_id: src.decision_id || det.decision_id, run_id: det.run_id || (src.persisted_row || {}).run_id || null,
    session_id: det.session_id || (src.persisted_row || {}).session_id || null, mode: det.mode };
}

// Handoff for a trace record, from the trace itself (the COP detail API computes the same in live_api.handoff).
export function handoffFromTrace(trace, rec) {
  const det = (rec && rec.detail) || {};
  const pa = det.proposed_action || {};
  const task = ((pa.dry_run_receipt || {}).task) || {};
  const ref = ((det.triage || {}).referral) || {};
  const receiver = task.receiver || ref.receiver;
  if (!receiver && !ref.referral_id) return null;
  const rt = (trace && trace.runtime) || {};
  const consumed = (rt.consumption || []).filter((c) => c.consumer === receiver && c.producer === rec.cop);
  return { receiver, referral_id: task.referral_id || ref.referral_id || null, referral_status: task.status || ref.status || null,
    kind: ref.kind || null, reason: ref.reason || null, receipt_note: task.created || null,
    receiver_decided_in_run: (rt.records || []).some((r) => r.cop === receiver), receiver_consumed: consumed,
    handoff_recorded: consumed.length > 0 };
}

// ------------------------------------------------------------------ the eight sections

function evidenceOf(n) {
  const f = n.finding || {};
  const tools = Object.fromEntries((n.tool_calls || []).map((t) => [t.tool_call_id, t]));
  const claims = (f.claims || []).map((c) => ({
    kind: c.kind === "upstream_finding" ? "upstream" : c.metric_id ? "metric" : c.tool_call_id ? "tool" : c.record_id ? "record" : c.kind || "other",
    statement: c.statement, metric_id: c.metric_id || null, state: c.asserted_state ?? null, value: c.asserted_value ?? null,
    tool_call_id: c.tool_call_id || null, tool: c.tool_call_id && tools[c.tool_call_id] ? tools[c.tool_call_id].tool : null,
    tool_status: c.tool_call_id && tools[c.tool_call_id] ? tools[c.tool_call_id].status : null,
    upstream_cop: c.upstream_cop || null, upstream_label: c.upstream_label || null, refs: c.evidence_refs || [],
    origin: c.origin || null }));
  const by = (k) => claims.filter((c) => c.kind === k);
  return { claims, metrics: by("metric"), tools: by("tool"), upstream: by("upstream"), records: by("record"),
    missing: f.missing_evidence || [], provenance: n.provenance };
}

function verificationOf(n) {
  const all = (n.verifier_results || []).map((v) => ({ check_id: v.check_id, result: v.result, reason_code: v.reason_code || null,
    detail: v.detail || null, subject: v.subject || null, failures: Array.isArray(v.failures) ? v.failures : [],
    about: ACTION_CHECKS.includes(v.check_id) ? "action" : "finding" }));
  const finding = all.filter((v) => v.about === "finding");
  const tally = Object.fromEntries(RES.map((r) => [r, finding.filter((v) => v.result === r).length]));
  const worst = n.pending ? null : !finding.length ? null : tally.FAIL ? "FAIL" : tally.WARN ? "WARN" : tally.PASS ? "PASS" : "NOT_RUN";
  const rc = n.rejected_candidate;
  const rejected_claims = finding.flatMap((v) => v.failures.map((x) => ({ check_id: v.check_id, ...x })));
  return { result: worst, tally, finding, action: all.filter((v) => v.about === "action"),
    support: (n.vs01 || {}).decision || null, verified: n.verified ?? null,
    rejected_candidate: rc ? { label: rc.label, reason: rc.reason || null, action: (rc.proposed_action || {}).action || null } : null,
    rejected_claims };
}

function authorityOf(n, pa, lc) {
  if (n.pending) return { decision: "AWAITING_APPROVAL", text: "Permitted by the authority layer; waiting for a human decision.", checks: [] };
  if (!lc) return { decision: null, text: "No authority record is stored for this decision.", checks: [] };
  const corr = pa.corrected_proposal || null;
  const orig = pa.original_verification || {};
  const checks = [orig, ...(((pa.final_authority || {}).checks) || [])].filter((c) => c && c.check_id)
    .map((c) => ({ check_id: c.check_id, result: c.result, reason_code: c.reason_code, subject: c.subject || null }));
  const requested = pa.requested_action || lc.verified_action;
  const reason = lc.authority_reason || pa.authority_reason || "";
  switch (lc.stage) {
    case "NO_ACTION_PROPOSED":
      return { decision: "NOT_APPLICABLE", checks,
        text: typed(requested) && typed(requested) !== "NONE"
          ? `Nothing to authorise in the end: the COP proposed ${legacy(requested)}, then triage selected NONE (${(corr || {}).source || "triage action selection"}).`
          : "Nothing to authorise: the final action is NONE." };
    case "PROPOSAL_WITHDRAWN":
      return { decision: "WITHDRAWN", checks, substitute: lc.substitute || null,
        text: `The original proposal never reached authority as an approved action: ${lc.withdrawn_reason || "withdrawn"}.`
          + (lc.substitute ? ` Substitute ${legacy(lc.substitute.action)} (${lc.substitute.source}) was checked and permitted.` : "") };
    case "REJECTED_BY_AUTHORITY":
      return { decision: lc.substitute ? "SUBSTITUTED" : "REJECTED", checks, substitute: lc.substitute || null,
        text: `${legacy(requested)} rejected${reason ? `: ${reason}` : ""}.` + (lc.substitute ? ` Substituted with ${legacy(lc.substitute.action)}.` : " No substitute.") };
    case "AWAITING_APPROVAL":
      return { decision: "AWAITING_APPROVAL", checks, text: "Permitted by the authority layer; waiting for a human decision." };
    case "APPROVAL_REJECTED":
      return { decision: "APPROVAL_REJECTED", checks,
        text: `Permitted by the authority layer, then declined at approval${(lc.approval || {}).reviewer ? ` by ${lc.approval.reviewer}` : ""}.` };
    default:
      if (corr && corr.source === "authority substitute")
        return { decision: "SUBSTITUTED", checks, text: `${legacy(requested)} replaced by ${legacy(corr.action)}: ${corr.reason || reason}` };
      return { decision: "PERMITTED", checks,
        text: corr ? `Permitted. Triage had changed the proposal from ${legacy(requested)} to ${legacy(corr.action)} before authority.` : "Permitted." };
  }
}

// The action that survives verification, authority and approval. A withdrawn, rejected or declined proposal never
// keeps its original action as if approved.
function finalOf(n, pa, lc) {
  if (n.pending) return { action: legacy(n.pending.action), typed: n.pending.typed_action || typed(n.pending.action), applied: false,
    note: "pending approval; not applied" };
  if (!lc) return { action: null, typed: null, applied: false, note: "no lifecycle stored" };
  const sub = lc.substitute;
  switch (lc.stage) {
    case "NO_ACTION_PROPOSED": return { action: "NONE", typed: "NONE", applied: false, note: "no action, explicitly" };
    case "PROPOSAL_WITHDRAWN":
    case "REJECTED_BY_AUTHORITY":
      return sub ? { action: legacy(sub.action), typed: typed(sub.action), applied: false, note: `substitute (${sub.source})`, stage: sub.stage }
        : { action: "NONE", typed: "NONE", applied: false, note: "nothing survived" };
    case "APPROVAL_REJECTED":
      return { action: "NONE", typed: "NONE", applied: false, note: `${legacy(lc.final_action)} declined at approval; nothing applied`,
        declined: legacy(lc.final_action) };
    case "AWAITING_APPROVAL":
      return { action: legacy(lc.final_action), typed: lc.final_typed_action, applied: false, note: "pending approval; not applied" };
    default:
      return { action: legacy(lc.final_action), typed: lc.final_typed_action || typed(lc.final_action),
        applied: lc.stage === "EXECUTED", note: null };
  }
}

function outcomeOf(n, pa, lc, fin) {
  const eo = (lc && lc.execution_outcome) || (pa && pa.execution_outcome) || null;
  const rcpt = (lc && lc.dry_run_receipt) || (pa && pa.dry_run_receipt) || null;
  const real = !!(lc && lc.external_effect === true && lc.simulated === false);
  const target = (pa && pa.target) || (rcpt && rcpt.target) || (n.pending && n.pending.target) || null;
  const o = { kind: null, text: null, target, receipt: rcpt, execution: eo, approval: (lc && lc.approval) || (pa && pa.approval) || null,
    failure: null, external_effect: real, delivered: false, intervention_note: null };
  const act = fin.action;
  const stage = n.pending ? "AWAITING_APPROVAL" : lc && lc.stage;
  if (!stage) { o.kind = "unknown"; o.text = "No lifecycle is stored for this decision, so its outcome is not known."; return o; }
  if (stage === "NO_ACTION_PROPOSED") { o.kind = "none"; o.text = "No action. The decision record is the only output."; }
  else if (stage === "AWAITING_APPROVAL") { o.kind = "pending"; o.text = "Waiting for a human decision. Nothing has been applied."; }
  else if (stage === "APPROVAL_REJECTED") {
    const a = o.approval || {};
    o.kind = "declined"; o.text = `Declined${a.reviewer ? ` by ${a.reviewer}` : ""}${a.note ? ` ("${a.note}")` : ""}. Nothing was applied.`;
  } else if (stage === "FAILED_OR_UNCONFIRMED") {
    o.kind = "failed"; o.failure = (eo && eo.detail) || "outcome not observed";
    o.text = `Failed or unconfirmed: ${o.failure}.`;
  } else if (stage === "EXECUTED") {
    o.delivered = !!(eo && eo.outcome_confirmed);
    o.kind = real ? "real" : eo && eo.sandbox ? "sandbox_endpoint" : "mock_gateway";
    o.text = real ? `Applied, and the gateway confirmed an external effect${eo && eo.detail ? ` (${eo.detail})` : ""}.`
      : eo && eo.sandbox ? `Posted to the local sandbox test endpoint and confirmed (${eo.detail || "sandbox gateway"}). Simulated: nothing outside the sandbox was notified.`
      : `Applied by the mock enforcement gateway (${(eo && eo.detail) || "mock"}). Simulated: no real gateway was called.`;
  } else if (rcpt) {
    o.kind = "dry_run_record";
    o.text = `Dry-run record only: ${rcpt.would || "would apply the action"}. Not delivered${["WATCH", "ALERT"].includes(act) ? "; no notification was sent" : ""}.`;
  } else if (stage === "PROPOSAL_WITHDRAWN") {
    o.kind = "no_effect";
    o.text = fin.action === "NONE" ? "The proposal was withdrawn and nothing replaced it. Nothing was applied."
      : `The proposal was withdrawn; the substitute ${fin.action} has no receipt or execution record. Nothing was applied.`;
  } else if (stage === "AUTHORISED_NO_EFFECT") {
    o.kind = "no_effect"; o.text = "Authorised, with nothing to enforce. No receipt or watch entry was recorded beyond the decision record.";
  } else if (fin.action === "NONE") { o.kind = "none"; o.text = "No action survived. The decision record is the only output."; }
  else { o.kind = "no_receipt"; o.text = "No receipt or execution record is stored for this action."; }
  const proposed = n.pending ? n.pending.action : pa && (pa.requested_action || pa.action);
  if ([act, proposed, lc && lc.candidate_action].some(intervenes) && !real)
    o.intervention_note = "Not an actual intervention: no real enforcement gateway confirmed an external effect.";
  return o;
}

function gapsOf(n, pa, lc, out) {
  const g = [];
  if (!lc && !n.pending) g.push("The decision has no stored action lifecycle.");
  if (lc && lc.stage === "AUTHORISED_DRY_RUN" && pa.execution_status === "NOT_EXECUTED_NO_ACTION")
    g.push("Recorded two ways: the lifecycle says a dry-run receipt was written, the execution status says there was no action to execute (WATCH is a quiet action in authority_check).");
  if (lc && lc.stage === "AUTHORISED_NO_EFFECT" && !out.receipt && lc.final_action === "WATCH")
    g.push("WATCH was authorised, but no watch entry or receipt was recorded: nothing shows it was carried out.");
  if (lc && lc.stage === "NO_ACTION_PROPOSED" && typed(pa.requested_action) && typed(pa.requested_action) !== "NONE")
    g.push(`The stored stage reads "no action", although the COP proposed ${legacy(pa.requested_action)}; triage selected NONE.`);
  return g;
}

// One COP's Finding -> Verification -> Action -> Outcome view. ctx: {trace} adds the handoff for trace records.
export function lifecycleView(src, ctx = {}) {
  const n = norm(src);
  if (!n) return null;
  const pa = n.proposed_action || {};
  const lc = pa.lifecycle || null;
  const stage = n.pending ? "AWAITING_APPROVAL" : lc ? lc.stage : null;
  const requested = n.pending ? n.pending.action : pa.requested_action || (lc && lc.verified_action) || null;
  const fin = finalOf(n, pa, lc);
  const out = outcomeOf(n, pa, lc, fin);
  const ho = n.handoff || (ctx.trace && src.detail ? handoffFromTrace(ctx.trace, src) : null);
  const handoffAction = [fin.action, legacy(requested)].includes("PASS_TO_COP") ? ho : null;
  const tri = n.triage || {};
  return {
    cop: n.cop, decision_id: n.decision_id, run_id: n.run_id, session_id: n.session_id, persisted: !n.pending,
    finding: { label: n.label, status: n.decision_status || (n.finding || {}).status || null, verified: n.verified ?? null,
      severity: (n.finding || {}).severity || null, rationale: (n.finding || {}).rationale || null, support: (n.vs01 || {}).decision || null },
    evidence: evidenceOf(n),
    verification: verificationOf(n),
    proposed: { candidate: lc ? legacy(lc.candidate_action) : legacy(requested), action: legacy(requested), typed: typed(requested),
      reason: (pa.original_proposal || {}).reason || pa.reason || (n.pending && n.pending.reason) || null,
      tier: tierOf(requested), group: groupOf(requested),
      triage_selected: pa.triage_selected || ((tri.action_selection || {}).selected) || null,
      triage_reason: (tri.action_selection || {}).reason || null },
    authority: authorityOf(n, pa, lc),
    final: { ...fin, group: groupOf(fin.action), tier: tierOf(fin.action) },
    stage, stage_name: stage ? STAGES[stage].name : "Not recorded", stage_help: stage ? STAGES[stage].help : null,
    execution_status: n.pending ? "AWAITING_APPROVAL" : pa.execution_status || null, mode: (lc && lc.mode) || n.mode || null,
    outcome: out,
    handoff: handoffAction,
    human_task: tri.human_task || null,
    gaps: gapsOf(n, pa, lc, out),
  };
}

// Compact row for a summary table, from a /api/runs/<id>/cops entry (lifecycle summary) or a lifecycle view.
export function summaryRow(r) {
  if (r && r.evidence) return { cop: r.cop, stage: r.stage, final: r.final.action, requested: r.proposed.action,
    substitute: r.authority.substitute ? legacy(r.authority.substitute.action) : null, persisted: r.persisted };
  const lc = (r && r.lifecycle) || null;
  if (!lc) return { cop: r && r.cop, stage: null, final: null, requested: null, substitute: null, persisted: r && r.persisted !== false };
  const declined = lc.stage === "APPROVAL_REJECTED";
  const dropped = ["PROPOSAL_WITHDRAWN", "REJECTED_BY_AUTHORITY"].includes(lc.stage);
  const sub = lc.substitute ? legacy(lc.substitute.action) : null;
  return { cop: r.cop, stage: lc.stage, requested: legacy(lc.requested_action || lc.verified_action),
    final: declined ? "NONE" : dropped ? sub || "NONE" : legacy(lc.final_action), substitute: sub,
    declined: declined ? legacy(lc.final_action) : null, persisted: r.persisted !== false,
    external_effect: lc.external_effect === true && lc.simulated === false };
}

// Counts by final action and lifecycle stage over summary rows.
export function counts(rows) {
  const byStage = Object.fromEntries(STAGE_ORDER.map((s) => [s, 0]));
  const byAction = Object.fromEntries(ACTIONS.map((a) => [a, 0]));
  const matrix = {};
  let unrecorded = 0;
  rows.forEach((r) => {
    if (!r.stage) { unrecorded += 1; return; }
    byStage[r.stage] = (byStage[r.stage] || 0) + 1;
    const a = r.final || "NONE";
    byAction[a] = (byAction[a] || 0) + 1;
    matrix[a] = matrix[a] || {};
    matrix[a][r.stage] = (matrix[a][r.stage] || 0) + 1;
  });
  return { byStage, byAction, matrix, total: rows.length, unrecorded };
}

// Group campaign rows (GET /api/actions) by campaign id; runs without one are single Sandbox runs.
export function campaigns(runs) {
  const m = new Map();
  (runs || []).forEach((r) => {
    const k = r.campaign_id || "sandbox";
    if (!m.has(k)) m.set(k, { id: k, name: r.campaign_id ? `${r.campaign || "campaign"} · ${r.campaign_id}` : "Single Sandbox runs", runs: [] });
    m.get(k).runs.push(r);
  });
  return [...m.values()];
}
