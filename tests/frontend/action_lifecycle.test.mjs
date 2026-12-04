// Unit tests for src/lib/actionLifecycle.js (node --test), on real recorded COP outputs:
//   ACTION_FIXTURE  tests/fixtures/action_lifecycle/campaign_records.json (stress-test campaign, sessions C and D2T)
//   ACTION_LC_DIR   run directories written by tests/action_lifecycle_cases.py (runtime + mock gateway, SIMULATED)
// Run by tests/test_action_lifecycle_view.py, which sets both.
import { test } from "node:test";
import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";
import * as L from "../../src/lib/actionLifecycle.js";

const FX = JSON.parse(fs.readFileSync(process.env.ACTION_FIXTURE));
const C = "run_20261204T062440Z_b1beecda", D2T = "run_20261204T062515Z_0db192e3";
const lcRun = (i) => `run_20261204T000000Z_${(0xac000000 + i).toString(16)}`;
const trace = (rid) => (FX.runs[rid] ? { ...FX.runs[rid] } : JSON.parse(fs.readFileSync(path.join(process.env.ACTION_LC_DIR, rid, "trace.json"))));
const view = (rid, cop) => {
  const t = trace(rid);
  const rec = t.runtime.records.find((r) => r.cop === cop);
  return L.lifecycleView(rec, { trace: t });
};
// the same decision through the COP-detail API shape: the stored cop_decisions row
const fromRow = (rid, cop) => {
  const row = { ...FX.runs[rid].cop_decisions_rows[cop] };
  for (const k of ["finding", "verifier_results", "proposed_action"]) row[k] = JSON.parse(row[k]);
  return L.lifecycleView({ decision: row });
};

test("every recorded decision yields a stage from the runtime's list and a final action from the canonical enum", () => {
  for (const rid of [C, D2T]) for (const r of FX.runs[rid].runtime.records) {
    const v = L.lifecycleView(r, { trace: FX.runs[rid] });
    assert.ok(L.STAGE_ORDER.includes(v.stage), `${rid} ${r.cop} ${v.stage}`);
    assert.ok(L.ACTIONS.includes(v.final.action), `${r.cop} final ${v.final.action}`);
    assert.ok(L.ACTIONS.includes(v.proposed.action), `${r.cop} proposed ${v.proposed.action}`);
    // a finding label is never presented as an action or a stage
    assert.notEqual(v.final.action, v.finding.label);
    assert.equal(v.outcome.external_effect, false);
  }
});

test("trace record and stored row give the same lifecycle", () => {
  for (const rid of [C, D2T]) for (const cop of Object.keys(FX.runs[rid].cop_decisions_rows)) {
    const a = view(rid, cop), b = fromRow(rid, cop);
    assert.deepEqual([a.stage, a.final.action, a.proposed.action, a.authority.decision],
                     [b.stage, b.final.action, b.proposed.action, b.authority.decision], `${rid} ${cop}`);
  }
});

test("NONE is an explicit outcome, and SUFFICIENT is a finding, not an action", () => {
  const v = view(C, "context_memory");
  assert.equal(v.stage, "NO_ACTION_PROPOSED");
  assert.equal(v.final.action, "NONE");
  assert.equal(v.authority.decision, "NOT_APPLICABLE");
  assert.equal(v.outcome.kind, "none");
  assert.match(L.STAGES.NO_ACTION_PROPOSED.help, /explicit outcome/);
  const s = L.lifecycleView(trace(lcRun(1)).runtime.records.find((r) => r.cop === "runtime_monitoring"));
  assert.equal(s.finding.label, "SUFFICIENT");
  assert.equal(s.final.action, "NONE");
});

test("dry-run WATCH and ALERT are not presented as delivered notifications", () => {
  for (const cop of ["runtime_monitoring", "governance_intelligence", "policy_enforcement"]) {
    const v = view(C, cop);
    assert.equal(v.stage, "AUTHORISED_DRY_RUN", cop);
    assert.equal(v.outcome.kind, "dry_run_record", cop);
    assert.equal(v.outcome.delivered, false);
    assert.match(v.outcome.text, /Not delivered; no notification was sent/);
  }
  assert.ok(view(C, "governance_intelligence").gaps.some((g) => /Recorded two ways/.test(g)));
});

test("a COP that proposed WATCH and ended with NONE says so", () => {
  const v = view(C, "anomaly_detection");
  assert.equal(v.proposed.action, "WATCH");
  assert.equal(v.final.action, "NONE");
  assert.ok(v.gaps.some((g) => /triage selected NONE/.test(g)));
});

test("PASS_TO_COP names the receiving COP and that no handoff was recorded", () => {
  const v = view(C, "interaction_discovery");
  assert.equal(v.final.action, "PASS_TO_COP");
  assert.equal(v.final.typed, "REQUEST_COP_SUPPORT");
  assert.equal(v.handoff.receiver, "runtime_monitoring");
  assert.equal(v.handoff.referral_status, "PENDING");
  assert.equal(v.handoff.handoff_recorded, false);
  assert.equal(view(C, "runtime_monitoring").handoff, null);
});

test("a withdrawn proposal does not keep its action as if approved", () => {
  const v = view(D2T, "behavior_analytics");
  assert.equal(v.stage, "PROPOSAL_WITHDRAWN");
  assert.equal(v.authority.decision, "WITHDRAWN");
  assert.equal(v.final.action, "PASS_TO_COP");
  assert.match(v.final.note, /substitute/);
  assert.equal(L.summaryRow(v).final, "PASS_TO_COP");
});

test("approval rejected: final action NONE, the declined action and the reviewer are kept", () => {
  const v = view(D2T, "incident_response");
  assert.equal(v.stage, "APPROVAL_REJECTED");
  assert.equal(v.proposed.action, "ESCALATE");
  assert.equal(v.final.action, "NONE");
  assert.equal(v.final.declined, "ESCALATE");
  assert.equal(v.outcome.kind, "declined");
  assert.match(v.outcome.text, /simulated-reviewer@/);
  assert.ok(v.verification.action.some((c) => c.check_id === "AU-02" && c.result === "FAIL"));
  const row = L.summaryRow({ cop: "incident_response", lifecycle: { stage: "APPROVAL_REJECTED", final_action: "ESCALATE", verified_action: "ESCALATE" } });
  assert.equal(row.final, "NONE");
  assert.equal(row.declined, "ESCALATE");
});

test("sandbox ALERT: executed against the local endpoint, no external effect", () => {
  const v = view(D2T, "recovery_resilience");
  assert.equal(v.stage, "EXECUTED");
  assert.equal(v.outcome.kind, "sandbox_endpoint");
  assert.equal(v.outcome.external_effect, false);
  assert.match(v.outcome.text, /local sandbox test endpoint/);
  assert.ok(v.outcome.execution.gateway_action_id);
});

test("authorised WATCH with no receipt is flagged", () => {
  const v = view(D2T, "governance_intelligence");
  assert.equal(v.stage, "AUTHORISED_NO_EFFECT");
  assert.ok(v.gaps.some((g) => /no watch entry/.test(g)));
});

test("rejected by authority with a substitute; BLOCK never shown as an intervention", () => {
  const v = view(lcRun(0), "policy_enforcement");
  assert.equal(v.stage, "REJECTED_BY_AUTHORITY");
  assert.equal(v.proposed.action, "BLOCK");
  assert.equal(v.authority.decision, "SUBSTITUTED");
  assert.equal(v.final.action, "ALERT");
  assert.ok(v.authority.checks.some((c) => c.check_id === "AU-01" && c.result === "FAIL"));
  assert.match(v.outcome.intervention_note, /Not an actual intervention/);
});

test("awaiting approval: built from the stored approval request, marked not stored", () => {
  const p = trace(lcRun(1)).runtime.interrupted[0];
  const v = L.lifecycleView({ pending_approval: p });
  assert.equal(v.stage, "AWAITING_APPROVAL");
  assert.equal(v.persisted, false);
  assert.equal(v.final.applied, false);
  assert.match(v.outcome.intervention_note, /Not an actual intervention/);
});

test("mock-gateway BLOCK executed and failed: simulated, no external effect", () => {
  const e = view(lcRun(2), "policy_enforcement");
  assert.equal(e.stage, "EXECUTED");
  assert.equal(e.outcome.kind, "mock_gateway");
  assert.equal(e.outcome.external_effect, false);
  assert.match(e.outcome.intervention_note, /Not an actual intervention/);
  const f = view(lcRun(3), "policy_enforcement");
  assert.equal(f.stage, "FAILED_OR_UNCONFIRMED");
  assert.match(f.outcome.failure, /could not be observed/);
});

test("counts by action and stage, and campaign grouping", () => {
  const rows = FX.runs[D2T].runtime.records.map((r) => L.summaryRow(L.lifecycleView(r, { trace: FX.runs[D2T] })));
  const c = L.counts(rows);
  assert.equal(c.total, rows.length);
  assert.equal(Object.values(c.byStage).reduce((a, b) => a + b, 0), rows.length);
  assert.equal(c.byStage.EXECUTED, 3);
  assert.equal(c.byStage.APPROVAL_REJECTED, 1);
  const g = L.campaigns([{ run_id: "a", campaign_id: "x", campaign: "c" }, { run_id: "b" }, { run_id: "c", campaign_id: "x" }]);
  assert.deepEqual(g.map((x) => [x.id, x.runs.length]), [["x", 2], ["sandbox", 1]]);
});
