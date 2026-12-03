// Opens the built dashboard (served by the cloud-mode API) in headless Chromium and checks that Live sandbox renders
// although the legacy observables source (Supabase) is not configured in the build. Prints one JSON line.
// usage: node live_sandbox_smoke.cjs <base url>
const { chromium } = require("playwright");
const out = { page_errors: [], legacy_requests: [] };
(async () => {
  const b = await chromium.launch();
  const p = await b.newPage();
  p.on("pageerror", (e) => out.page_errors.push(e.message));
  p.on("request", (r) => { if (r.url().includes("/rest/v1/")) out.legacy_requests.push(r.url()); });
  await p.goto(process.argv[2]);
  await p.waitForTimeout(1000);
  out.legacy_status = await p.locator("aside div.mt-auto").innerText();
  const nav = (t) => p.locator("nav button", { hasText: t }).first().click();
  for (const t of ["Session analysis", "Insights", "Overview"]) { await nav(t); await p.waitForTimeout(200); }
  await nav("Live sandbox");
  await p.waitForSelector("text=Run a handoff scenario", { timeout: 10000 });
  await p.waitForSelector("main select option", { state: "attached", timeout: 10000 });
  out.scenarios = await p.locator("main select").first().locator("option").allInnerTexts();
  out.enterprise = (await p.locator("main").innerText()).includes("Sandbox enterprise:");
  out.run_enabled = await p.locator("main button", { hasText: "Run" }).first().isEnabled();
  await nav("Overview"); await nav("Live sandbox");
  out.live_sandbox_after_navigation = (await p.locator("main").innerText()).includes("Run a handoff scenario");
  console.log(JSON.stringify(out));
  await b.close();
})().catch((e) => { console.log(JSON.stringify({ ...out, failed: e.message.split("\n")[0] })); process.exit(1); });
