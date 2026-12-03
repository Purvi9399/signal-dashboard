// Unit tests for src/lib/sandboxModel.js (node --test). Run records here are shaped exactly as the run service
// returns them (cops.cloud.CloudRegistry.get): {status, stages: {<stage>: {state, started_at, finished_at, detail}}}.
// Governance outcomes are read from a real stored trace when SANDBOX_TRACE points at one (set by the pytest wrapper).
import { test } from "node:test";
import assert from "node:assert/strict";
import fs from "node:fs";
import * as M from "../../src/lib/sandboxModel.js";

const ORDER = ["tenant_history", "load_scenario", "agent_execution", "curation", "enterprise_reference", "metrics", "cop_evaluation", "persist_trace"];
const run = (status, states, details = {}) => ({
  run_id: "run_x", status,
  stages: Object.fromEntries(ORDER.map((k, i) => [k, { state: states[i] || "PENDING",
    ...(states[i] && states[i] !== "PENDING" ? { started_at: `2026-12-03T10:00:${String(i * 2).padStart(2, "0")}Z` } : {}),
    ...(["COMPLETED", "FAILED"].includes(states[i]) ? { finished_at: `2026-12-03T10:00:${String(i * 2 + 1).padStart(2, "0")}Z` } : {}),
    ...(details[k] ? { detail: details[k] } : {}) }])),
});
const G = Object.fromEntries(M.GROUPS.map((g) => [g.key, g]));

test("seven conceptual stages cover every backend stage", () => {
  assert.equal(M.GROUPS.length, 7);
  assert.deepEqual(new Set(M.GROUPS.flatMap((g) => g.backend)), new Set(ORDER));
});

test("queued run: every stage waiting, no counts, no durations", () => {
  const r = run("QUEUED", []);
  for (const g of M.GROUPS) {
    assert.equal(M.groupState(r, g), "waiting");
    assert.equal(M.groupCounts(r, g), null);
    assert.equal(M.groupSeconds(r, g), null);
  }
});

test("running run: earlier stages completed, current running, later waiting", () => {
  const r = run("RUNNING", ["COMPLETED", "COMPLETED", "RUNNING"], { tenant_history: { tenant_id: "t1", sessions: 6 }, load_scenario: { actions: 5 } });
  assert.equal(M.groupState(r, G.task), "running");
  assert.equal(M.groupState(r, G.telemetry), "running");
  assert.equal(M.groupState(r, G.reference), "running");       // history done, reference sets still to come
  assert.equal(M.groupState(r, G.metrics), "waiting");
  assert.deepEqual(M.groupCounts(r, G.task), [["planned actions", 5]]);
  assert.equal(M.groupCounts(r, G.telemetry), null);              // nothing invented before the stage reports
  assert.equal(M.runIdentity(r).tenant_id, "t1");                 // organisation known before the run record has it
  assert.equal(M.runIdentity(r).session_id, null);
});

test("session id comes from the agent stage before the run record has it", () => {
  const r = run("RUNNING", ["COMPLETED", "COMPLETED", "COMPLETED", "RUNNING"], { agent_execution: { session_id: "s-1", hook_payloads_sent: 28, actions_failed: 3 } });
  assert.equal(r.session_id, undefined);
  assert.equal(M.runIdentity(r).session_id, "s-1");
  assert.deepEqual(M.groupCounts(r, G.telemetry), [["events sent", 28]]);
});

test("COP stage running reports no evaluated count until it completes", () => {
  const r = run("RUNNING", ["COMPLETED", "COMPLETED", "COMPLETED", "COMPLETED", "COMPLETED", "COMPLETED", "RUNNING"], { cop_evaluation: { cops: 18 } });
  assert.equal(M.groupCounts(r, G.cops), null);
  assert.equal(M.groupState(r, G.verify), "running");
});

test("failed run: failing stage shows failed, later stages not reached, partial groups incomplete", () => {
  const r = run("FAILED", ["COMPLETED", "COMPLETED", "FAILED"], { agent_execution: { error: "boom" } });
  assert.equal(M.groupState(r, G.task), "failed");
  assert.equal(M.groupState(r, G.telemetry), "failed");
  assert.equal(M.groupState(r, G.curation), "not_reached");
  assert.equal(M.groupState(r, G.reference), "incomplete");       // history loaded, reference sets never attached
  assert.equal(M.groupState(r, G.cops), "not_reached");
});

test("stale run marked failed while a stage was running shows that stage as interrupted", () => {
  const r = run("FAILED", ["COMPLETED", "RUNNING"]);
  assert.equal(M.stageState(r, "load_scenario"), "interrupted");
  assert.equal(M.groupState(r, G.task), "interrupted");
});

test("durations come only from recorded timestamps", () => {
  const r = run("COMPLETED", ORDER.map(() => "COMPLETED"));
  assert.equal(M.stageSeconds(r, "tenant_history"), 1);
  assert.equal(M.groupSeconds(r, G.reference), 9);                // 10:00:00 → 10:00:09 across both stages
});

test("latestOnly drops answers that arrive after a later one", () => {
  const g = M.latestOnly();
  const a = g.ticket(), b = g.ticket();
  assert.equal(g.accept(b), true);
  assert.equal(g.accept(a), false);
  assert.equal(g.accept(g.ticket()), true);
});

test("an action counts as executed only when the backend says so", () => {
  assert.equal(M.executed({ execution_status: "NOT_EXECUTED_DRY_RUN" }), false);
  assert.equal(M.executed({ execution_status: "NOT_EXECUTED_NO_ACTION" }), false);
  assert.equal(M.executed({ execution_status: null }), false);
  assert.equal(M.proposed({ action: "NONE" }), false);
  assert.equal(M.proposed({ action: "ALERT" }), true);
});

test("missing attribution: no verified operator unless an observable carries one", () => {
  assert.equal(M.verifiedOperator({ ingest: { observable_rows: [{ operator_id: null }] } }), null);
  assert.equal(M.verifiedOperator(null), null);
});

const TRACE = process.env.SANDBOX_TRACE;
test("real stored trace: verifier support, triage and execution are read separately", { skip: !TRACE && "SANDBOX_TRACE not set" }, () => {
  const t = JSON.parse(fs.readFileSync(TRACE, "utf8"));
  const os = t.runtime.records.map(M.copOutcome);
  assert.equal(os.length, 18);
  for (const o of os) {
    const rec = t.runtime.records.find((r) => r.cop === o.cop);
    assert.equal(o.support, (rec.detail.verification_support || rec.vs01 || {}).decision || null);
    assert.equal(o.triage, (rec.detail.triage || {}).outcome || null);
    assert.equal(o.execution_status, (rec.detail.proposed_action || rec.proposed_action || {}).execution_status || null);
    // a verified (published) finding with an unexecuted action stays unexecuted
    if (o.published && o.execution_status && o.execution_status.startsWith("NOT_EXECUTED")) assert.equal(M.executed(o), false);
  }
  const s = M.runSummary({ stages: {} }, t);
  assert.equal(s.cops, 18);
  assert.equal(s.executed, os.filter(M.executed).length);
  assert.equal(M.verifiedOperator(t), null);                        // hooks carry no user; the identity is declared only
});
