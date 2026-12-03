// Opens the built dashboard (served by the cloud-mode API) in headless Chromium, as the staging build is deployed:
// without the estate observables source (Supabase). Visits every section and reports one JSON line.
// usage: node live_sandbox_smoke.cjs <base url>
const { chromium } = require("playwright");
const nav = (p, s) => p.locator(`nav a:has(div:text-is("${s}"))`).click();
const SECTIONS = ["Overview", "Agents & Sessions", "Execution Explorer", "Governance", "Investigations", "Sandbox"];
const FORBIDDEN = /Malhar|GROUND_TRUTH|scenario_[a-e]\b|scenario handoff|handoff scenario|harness|hypothes|Unexpected token/i;
const out = { page_errors: [], legacy_requests: [], sections: {}, forbidden: [] };
(async () => {
  const b = await chromium.launch();
  const p = await b.newPage();
  p.on("pageerror", (e) => out.page_errors.push(e.message));
  p.on("request", (r) => { if (r.url().includes("/rest/v1/")) out.legacy_requests.push(r.url()); });
  await p.goto(process.argv[2]);
  await p.waitForTimeout(1500);
  out.sources = await p.locator("[data-testid=sources]").innerText();
  for (const s of SECTIONS) {
    await nav(p, s);
    await p.waitForTimeout(700);
    const text = await p.locator("main").innerText();
    out.sections[s] = { heading: await p.locator("main h1").first().innerText().catch(() => null), chars: text.length };
    const m = text.match(FORBIDDEN);
    if (m) out.forbidden.push(`${s}: ${m[0]}`);
  }
  out.tasks = await p.locator("[role=radiogroup] [role=radio]").allInnerTexts();
  out.run_enabled = await p.locator("main button", { hasText: /^Run$/ }).isEnabled();
  await nav(p, "Overview"); await p.waitForTimeout(300);
  await nav(p, "Sandbox"); await p.waitForTimeout(500);
  out.sandbox_after_navigation = (await p.locator("main h1").innerText()) === "Sandbox";
  console.log(JSON.stringify(out));
  await b.close();
})().catch((e) => { console.log(JSON.stringify({ ...out, failed: e.message.split("\n")[0] })); process.exit(1); });
