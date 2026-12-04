// Browser checks for the Sandbox page against real runs held by two cloud-mode run services:
//   A: healthy; holds a fresh queued run Q (no job) and a stale, half-finished run S, and starts a real run via the UI.
//   B: its stored organisation history is corrupt, so a run started there genuinely fails at the first stage.
// usage: node sandbox_refinement.cjs <baseA> <baseB> <Q run id> <S run id> <screenshot dir or "">
// Prints one JSON line with everything observed; the pytest wrapper makes the assertions.
const { chromium } = require("playwright");
const [baseA, baseB, Q, S, shots] = process.argv.slice(2);
const FORBIDDEN = /Malhar|GROUND_TRUTH|scenario_[a-e]\b|scenario handoff|handoff scenario|harness|hypothes|Unexpected token|SyntaxError|Traceback/i;
const out = { page_errors: [], forbidden: [] };
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
const GROUPS = ["task", "telemetry", "curation", "reference", "metrics", "cops", "verify"];

(async () => {
  const b = await chromium.launch();
  const p = await b.newPage({ viewport: { width: 1440, height: 1000 } });
  p.on("pageerror", (e) => out.page_errors.push(e.message));
  const shot = (n) => shots ? p.screenshot({ path: `${shots}/${n}.png`, fullPage: true }) : null;
  const field = (k) => p.locator(`[data-field=${k}]`).innerText().then((t) => t.replace(/\n/g, " | "));
  const states = () => p.locator("[data-group]").evaluateAll((els) => Object.fromEntries(els.map((e) => [e.dataset.group, e.dataset.state])));
  const scan = async (where) => { const m = (await p.locator("main").innerText()).match(FORBIDDEN); if (m) out.forbidden.push(`${where}: ${m[0]}`); };
  const hash = () => decodeURIComponent(new URL(p.url()).hash);
  const api = (base, path) => p.evaluate(([u]) => fetch(u).then((r) => r.json()), [base + path]);

  // 1. Task selection and context preservation
  await p.goto(`${baseA}/#/sandbox`);
  await p.waitForSelector("[data-task]");
  await p.waitForTimeout(800);
  out.cards = await p.locator("[data-task]").allInnerTexts();
  out.collapsed = { environment: await p.locator("[data-testid=environment] details").first().evaluate((d) => d.open),
                    technical: await p.locator("[data-testid=technical]").count() };
  out.idle = { run_id: await field("run-id"), session: await field("session-id"), state: await field("state"), groups: await states() };
  await p.locator("[data-task=b]").click(); await p.waitForTimeout(300);
  out.pick_b = { hash: hash(), task: await field("task"), checked: await p.locator("[data-task=b]").getAttribute("aria-checked") };
  await p.locator("input[name=mode][value=as_planned]").click(); await p.waitForTimeout(300);
  out.pick_mode = { hash: hash(), task: await field("task") };
  await p.reload(); await p.waitForSelector("[data-task]"); await p.waitForTimeout(800);
  out.after_reload = { task: await field("task"), mode_checked: await p.locator("input[name=mode][value=as_planned]").isChecked() };
  await shot("01_task_selected");

  // 2. Start a real run (task a, full task) and follow it by polling
  await p.locator("[data-task=a]").click(); await p.locator("input[name=mode][value=ground_truth_edit]").click();
  await p.waitForTimeout(300);
  const before = new Set((await api(baseA, "/api/runs")).map((r) => r.run_id));
  await p.locator("[data-testid=run]").click();
  await p.waitForFunction(() => location.hash.includes("run="), null, { timeout: 30000 });
  const A = new URLSearchParams(hash().split("?")[1]).get("run");
  out.started = { rid: A, new: !before.has(A), run_id_field: await field("run-id"), session: await field("session-id"),
                  agent: await field("declared-agent"), tenant: await field("tenant"), task: await field("task") };
  const samples = [];
  for (let i = 0; i < 2400; i++) {
    const st = await states();
    const tele = await p.locator("[data-group=telemetry] > button").innerText();
    samples.push({ st, tele: tele.replace(/\n/g, " | "), session: await field("session-id") });
    if (Object.values(st).every((s) => s === "completed")) break;
    if (Object.values(st).some((s) => s === "failed")) break;
    if (i === 6) await shot("02_running");
    await sleep(250);
  }
  out.samples = samples;
  await p.waitForSelector("[data-testid=summary]", { timeout: 60000 });
  await p.waitForTimeout(1000);
  await shot("03_completed");
  out.summary = await p.locator("[data-testid=summary]").innerText().then((t) => t.replace(/\n/g, " | "));
  out.completed_context = { session: await field("session-id"), verified: await field("verified-operator"), agent: await field("declared-agent") };
  out.links = await p.locator("[data-testid=links] a").evaluateAll((as) => as.map((a) => a.getAttribute("href")));
  out.api = { events: (await api(baseA, `/api/runs/${A}/events`)).length, observables: (await api(baseA, `/api/runs/${A}/observables`)).length,
              metrics: (await api(baseA, `/api/runs/${A}/metrics`)).length, run: await api(baseA, `/api/runs/${A}`) };
  const tr = await api(baseA, `/api/runs/${A}/trace`);
  out.api.records = tr.runtime.records.map((r) => ({ cop: r.cop, decision_status: r.decision_status,
    support: ((r.detail || {}).verification_support || r.vs01 || {}).decision || null,
    exec: ((r.detail || {}).proposed_action || r.proposed_action || {}).execution_status || null,
    action: ((r.detail || {}).proposed_action || r.proposed_action || {}).action || null }));
  out.api.coding = tr.execution.coding_task;
  await scan("completed run");

  // 3. Stage detail panels open beneath their stage
  out.panels = {};
  for (const g of GROUPS) {
    await p.locator(`[data-group=${g}] > button`).click(); await p.waitForTimeout(250);
    const panel = p.locator(`[data-group=${g}] > [data-panel=${g}]`);
    out.panels[g] = { beneath: await panel.count(), open_count: await p.locator("[data-panel]").count(),
                      text: (await panel.innerText()).replace(/\n/g, " | ") };
    await shot(`04_panel_${g}`);
  }
  // COP rows of the per-COP lifecycle table (the timeline above it also links each COP)
  out.cop_links = await p.locator("[data-panel=verify] [data-testid=lifecycle-table] a").evaluateAll((as) => as.map((a) => a.getAttribute("href")));
  await p.locator("[data-group=cops] > button").click(); await p.waitForTimeout(200);
  const firstCop = p.locator("[data-panel=cops] tbody tr a").first();
  out.cop_click = { label: await firstCop.innerText(), href: await firstCop.getAttribute("href") };
  await firstCop.click(); await p.waitForTimeout(1500);
  out.cop_click.hash = hash();
  out.cop_click.heading = await p.locator("main h1").first().innerText();
  out.cop_click.shows = (await p.locator("main").innerText()).includes(out.cop_click.label);
  await p.goBack(); await p.waitForSelector("[data-testid=summary]");

  // 4. Technical details: structured, collapsed
  await p.locator("[data-testid=technical] > details > summary").click(); await p.waitForTimeout(300);
  out.technical = { stages: await p.locator("[data-testid=technical] [data-stage]").count(),
                    json_like: /\{"/.test(await p.locator("[data-testid=technical]").innerText()),
                    consistency: (await p.locator("[data-testid=consistency]").innerText()).replace(/\n/g, " | ") };
  await p.locator("[data-testid=environment] > details > summary").click(); await p.waitForTimeout(200);
  out.environment = (await p.locator("[data-testid=environment]").innerText()).slice(0, 600).replace(/\n/g, " | ");
  await shot("05_technical_and_environment");

  // 5. Historical selection: queued run Q (variant as_planned), then back to A; nothing from A leaks into Q
  const row = (rid) => p.locator("[data-testid=recent-runs] tbody tr", { hasText: rid.slice(-8) });
  await row(Q).click(); await p.waitForTimeout(1500);
  out.q = { hash: hash(), run_id: await field("run-id"), task: await field("task"), session: await field("session-id"),
            summary: await p.locator("[data-testid=summary]").count(), groups: await states(),
            mode_checked: await p.locator("input[name=mode][value=as_planned]").isChecked() };
  await shot("06_queued_run");
  await row(A).click(); await p.waitForSelector("[data-testid=summary]");
  out.back_to_a = { run_id: await field("run-id"), task: await field("task") };

  // 6. Out-of-order: A's answers are slowed; the user moves to Q before they arrive
  await p.route(`**/api/runs/${A}**`, async (r) => { await sleep(2500); await r.continue().catch(() => {}); });
  await p.goto(`${baseA}/#/sandbox?task=a`); await p.waitForTimeout(300);
  await p.goto(`${baseA}/#/sandbox?run=${A}`); await p.waitForTimeout(200);
  await p.goto(`${baseA}/#/sandbox?run=${Q}&task=b&mode=as_planned`);
  const seen = [];
  for (let i = 0; i < 20; i++) { seen.push({ id: await field("run-id"), summary: await p.locator("[data-testid=summary]").count() }); await sleep(200); }
  out.out_of_order = { seen, final: await field("run-id") };
  await p.unroute(`**/api/runs/${A}**`);

  // 7. Temporary outage while following the queued run, then recovery
  await p.route(`**/api/runs/${Q}**`, (r) => r.fulfill({ status: 503, contentType: "text/html", body: "<html>unavailable</html>" }));
  await p.waitForTimeout(4500);
  out.outage = { state: await field("state"), run_id: await field("run-id") };
  await shot("07_outage");
  await p.unroute(`**/api/runs/${Q}**`);
  await p.waitForTimeout(16000);
  out.recovered = { state: await field("state") };
  await scan("outage");

  // 8. Deep link to the stale, half-finished run S
  await p.goto(`${baseA}/#/sandbox?run=${S}`); await p.waitForTimeout(2000);
  out.s = { groups: await states(), state: await field("state"), alert: await p.locator("[role=alert]").allInnerTexts(),
            summary: await p.locator("[data-testid=summary]").count() };
  await p.locator("[data-group=task] > button").click(); await p.waitForTimeout(200);
  out.s.task_panel = (await p.locator("[data-panel=task]").innerText()).replace(/\n/g, " | ");
  await p.locator("[data-group=reference] > button").click(); await p.waitForTimeout(200);
  out.s.reference_panel = (await p.locator("[data-panel=reference]").innerText()).replace(/\n/g, " | ");
  await shot("08_incomplete_run");
  await scan("incomplete run");

  // 9. A genuinely failed run on service B
  await p.goto(`${baseB}/#/sandbox?task=a`); await p.waitForSelector("[data-task]"); await p.waitForTimeout(800);
  await p.locator("[data-testid=run]").click();
  await p.waitForFunction(() => location.hash.includes("run="), null, { timeout: 30000 });
  for (let i = 0; i < 240; i++) { if ((await field("state")).includes("failed")) break; await sleep(500); }
  await p.waitForTimeout(800);
  out.failed = { state: await field("state"), groups: await states(), alert: await p.locator("[role=alert]").allInnerTexts(),
                 summary: await p.locator("[data-testid=summary]").count(), links: await p.locator("[data-testid=links]").count() };
  await p.locator("[data-group=reference] > button").click(); await p.waitForTimeout(200);
  out.failed.panel = (await p.locator("[data-panel=reference]").innerText()).replace(/\n/g, " | ");
  await shot("09_failed_run");
  await scan("failed run");

  console.log(JSON.stringify(out));
  await b.close();
})().catch((e) => { console.log(JSON.stringify({ ...out, failed_script: e.message.split("\n")[0] })); process.exit(1); });
