// Browser check of the action lifecycle in Investigations and Sandbox (run by tests/test_action_lifecycle_view.py).
// Usage: node action_lifecycle_ui.cjs <base url> [screenshot dir]. Prints one JSON line with what the page shows.
const { chromium } = require("playwright");
const [base, shots] = process.argv.slice(2);
const C = "run_20261204T062440Z_b1beecda", D2T = "run_20261204T062515Z_0db192e3";
const lc = (i) => `run_20261204T000000Z_${(0xac000000 + i).toString(16)}`;
const DETAILS = [[lc(0), "policy_enforcement", "rejected_by_authority_substituted"], [lc(1), "policy_enforcement", "awaiting_approval"],
  [lc(2), "policy_enforcement", "executed_mock_block"], [lc(3), "policy_enforcement", "failed_or_unconfirmed"],
  [D2T, "incident_response", "approval_rejected"], [D2T, "recovery_resilience", "executed_sandbox_alert"],
  [D2T, "behavior_analytics", "proposal_withdrawn_substitute"], [D2T, "governance_intelligence", "authorised_no_effect_watch"],
  [C, "interaction_discovery", "dry_run_pass_to_cop"], [C, "runtime_monitoring", "dry_run_alert"], [C, "context_memory", "no_action"]];

(async () => {
  const b = await chromium.launch();
  const p = await b.newPage({ viewport: { width: 1440, height: 1000 }, deviceScaleFactor: shots ? 2 : 1 });
  const errors = [];
  p.on("pageerror", (e) => errors.push(String(e)));
  p.on("console", (m) => { if (m.type() === "error" && !/409|404/.test(m.text())) errors.push(m.text()); });
  const out = { base, details: [], lists: [], campaigns: [], jumps: {}, sandbox: {} };
  let n = 0;
  const shot = async (name, sel) => {
    if (!shots) return;
    if (sel) { const el = await p.$(sel); if (el) await el.scrollIntoViewIfNeeded(); }
    await p.screenshot({ path: `${shots}/${String(++n).padStart(2, "0")}_${name}.png` });
  };
  // a fresh document per view: a hash change alone keeps the previous COP's view on screen until the new one loads
  const open = async (h, sel) => { await p.goto("about:blank"); await p.goto(`${base}/#/${h}`); await p.waitForSelector(sel, { timeout: 30000 }); };
  for (const [run, cop, name] of DETAILS) {
    await open(`investigations?run=${run}&cop=${cop}`, '[data-testid="lifecycle-flow"] [data-testid="flow-stage"]');
    const flow = '[data-testid="lifecycle-flow"]';
    const t = (sel) => p.$eval(`${flow} ${sel}`, (e) => e.textContent.trim()).catch(() => "");
    out.details.push({ run, cop,
      stage: await p.$eval(`${flow} [data-testid="flow-stage"]`, (e) => e.dataset.value),
      authority: await t('[data-testid="authority"]'),
      final: await p.$eval(`${flow} [data-testid="final-action"] [data-action]`, (e) => e.dataset.action).catch(() => null),
      outcome: await t('[data-testid="outcome-text"]'), intervention: await t('[data-testid="intervention-note"]'),
      handoff: await t('[data-testid="handoff"]'),
      gaps: await p.$$eval(`${flow} [data-testid="gap"]`, (es) => es.map((e) => e.textContent)),
      sections: await p.$$eval(`${flow} [data-testid="step-title"]`, (es) => es.map((e) => e.textContent)) });
    await shot(`investigation_${name}`, flow);
  }
  for (const run of [C, D2T, lc(0), lc(1)]) {
    await open(`investigations?run=${run}`, "[data-cop]");
    out.lists.push({ run, stages: Object.fromEntries(await p.$$eval("[data-cop]", (es) => es.map((e) => [e.dataset.cop, e.dataset.lineStage]))) });
  }
  // the flow's links jump to the evidence chain and the verifier table
  await open(`investigations?run=${D2T}&cop=incident_response`, '[data-testid="lifecycle-flow"]');
  for (const [k, id] of [["evidence", "cop-evidence"], ["verification", "cop-verification"]]) {
    await p.evaluate(() => window.scrollTo(0, 0));
    await p.click(`[data-jump="${k}"]`);
    await p.waitForTimeout(900);
    out.jumps[k] = await p.$eval(`#${id}`, (e) => { const r = e.getBoundingClientRect(); return r.top >= -2 && r.top < window.innerHeight; });
  }
  // campaign-level counts and timeline
  await open(`investigations?run=${C}`, '[data-testid="campaign-select"]');
  const ids = await p.$$eval('[data-testid="campaign-select"] option', (os) => os.map((o) => o.value));
  for (const id of ids) {
    await open(`investigations?run=${C}&campaign=${id}`, '[data-testid="action-timeline"]');
    await p.waitForTimeout(300);
    out.campaigns.push({ id,
      rows: await p.$$eval('[data-testid="action-timeline"] tbody tr', (es) => es.length),
      cells: await p.$$eval('[data-testid="action-timeline"] td[data-cell-stage]', (es) => es.length),
      stage_counts: Object.fromEntries(await p.$$eval('[data-testid="action-counts"] [data-count-stage]',
        (es) => es.map((e) => [e.dataset.countStage, Number(e.querySelector("b").textContent)]))) });
    await shot(`campaign_${id}`, '[data-testid="campaign-actions"]');
  }
  // Sandbox: verification, actions & persistence panel of a completed run
  await open(`sandbox?run=${C}&stage=verify`, '[data-testid="lifecycle-table"]');
  out.sandbox = { rows: await p.$$eval('[data-testid="lifecycle-table"] tbody tr', (es) => es.length),
    text: await p.$eval('[data-panel="verify"]', (e) => e.textContent) };
  await shot("sandbox_verify_panel_dry_run", '[data-panel="verify"]');
  await open(`sandbox?run=${D2T}&stage=verify`, '[data-testid="lifecycle-table"]');
  await shot("sandbox_verify_panel_supervised", '[data-panel="verify"]');
  out.sandbox.errors = errors;
  console.log(JSON.stringify(out));
  await b.close();
})().catch((e) => { console.error(e); process.exit(1); });
