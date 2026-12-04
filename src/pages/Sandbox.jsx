import { Fragment, useEffect, useRef, useState } from "react";
import { C, AGENT } from "../theme";
import { PageHead, Card, Table, Pill, Unavailable, More, Stat, Link } from "../components/ui";
import { API, get, href, RUN_KIND, taskTitle, copName, copOrder, metricName, COPS, words } from "../lib/signal";
import {
  GROUPS, STAGE_NAMES, STATE_LABEL, isActive, stageState, groupState, groupSeconds, groupCounts, stageSeconds,
  runIdentity, copOutcome, executed, proposed, tally, consistency, whenTz, latestOnly, verifiedOperator, runSummary,
} from "../lib/sandboxModel";
import { lifecycleView, summaryRow } from "../lib/actionLifecycle";
import { ActionLine, ActionCounts, ActionTimeline, StagePill, ActionName } from "../components/ActionLifecycle";

// Sandbox: run one controlled coding task through the Signal pipeline and follow it stage by stage.
// Every figure on this page is read from the run service (collector/cops/live_api.py): the run record, its
// stage reports, and, once a run has completed, its stored outputs. Nothing is estimated or filled in.

const MODES = {
  ground_truth_edit: { name: "Full task", help: "Every planned action, including the edits that complete the task." },
  as_planned: { name: "Planned actions only", help: "Only the actions in the task plan, as written." },
};
const modeName = (v) => (MODES[v] ? MODES[v].name : v || "Not recorded");

const TONE = { waiting: C.mute, running: C.accent, completed: C.good, failed: C.danger, interrupted: C.danger, not_reached: C.mute, incomplete: C.warn };
const UNKNOWN = (t) => <span style={{ color: C.mute }}>{t}</span>;
const Note = ({ children }) => <p className="text-xs mt-2" style={{ color: C.body }}>{children}</p>;
const Field = ({ label, children, k }) => (
  <div className="text-sm min-w-0" data-field={k}>
    <div className="text-xs" style={{ color: C.mute }}>{label}</div>
    <div className="break-words" style={{ color: C.ink }}>{children}</div>
  </div>
);

// Metric → COPs that read it (src/data/cops/network.json, the governed mapping registry export).
const METRIC_CONSUMERS = {};
Object.values(COPS).forEach((c) => (c.metrics || []).forEach((m) => { (METRIC_CONSUMERS[m] = METRIC_CONSUMERS[m] || []).push(c.id); }));

export default function Sandbox({ sig, params, go }) {
  const { rec } = sig;
  // Task definitions are fetched directly so the page does not wait for the shared run list to load.
  const [own, setOwn] = useState(null);
  const scen = (rec.scenarios || []).length ? rec.scenarios : own || [];
  const rid = params.run || null;
  const [ent, setEnt] = useState(null);
  const [run, setRun] = useState(null);
  const [log, setLog] = useState([]);
  const [out, setOut] = useState({});
  const [conn, setConn] = useState(null);         // run service temporarily unreachable while following a run
  const [err, setErr] = useState(null);
  const [starting, setStarting] = useState(false);
  const [open, setOpen] = useState(params.stage || null);
  const pending = useRef(null);                     // the run record returned by POST, shown before the first poll

  const firstEnabled = (scen.find((s) => s.enabled) || {}).key || null;
  const key = run ? run.scenario : params.task || firstEnabled;
  const variant = run ? run.variant : params.mode || "ground_truth_edit";
  const sel = scen.find((s) => s.key === key) || null;

  useEffect(() => { get("/api/scenarios").then((r) => r.status === 200 && Array.isArray(r.body) && setOwn(r.body)).catch(() => setOwn(false)); }, []);
  useEffect(() => { get("/api/enterprise").then((r) => r.status === 200 && setEnt(r.body)).catch(() => setEnt(false)); }, []);

  // Follow the selected run. State from a previously shown run is cleared first, and every answer is checked
  // against the run it was asked for and against later answers, so panels never mix runs.
  useEffect(() => {
    const p = pending.current && pending.current.run_id === rid ? pending.current : null;
    setRun(p); setLog([]); setOut({}); setConn(null); setErr(null);
    if (!rid) return;
    const guard = latestOnly();
    let stop = false, fails = 0, timer = null;
    const outputs = async (r) => {
      const names = ["trace", "events", "observables", "metrics", "references"];
      const got = await Promise.allSettled(names.map((n) => get(`/api/runs/${rid}/${n}`)));
      if (stop) return;
      const o = {};
      names.forEach((n, i) => {
        const g = got[i];
        o[n] = g.status === "fulfilled" && g.value.status === 200 ? g.value.body : null;
        o[n + "_state"] = g.status !== "fulfilled" ? "unavailable" : g.value.status === 200 ? "ok"
          : g.value.status === 409 ? "not_produced" : "unavailable";
      });
      o.for = r.run_id;
      setOut(o);
    };
    const tick = async () => {
      const n = guard.ticket();
      let r, l;
      try {
        [r, l] = await Promise.all([get(`/api/runs/${rid}`), get(`/api/runs/${rid}/stages`)]);
      } catch {
        if (stop) return;
        fails += 1;
        setConn({ fails, at: new Date().toISOString() });
        timer = setTimeout(tick, Math.min(15000, 1500 * 2 ** Math.min(fails, 4)));
        return;
      }
      if (stop || !guard.accept(n)) return;
      if (r.status === 404) { setErr("This run is not known to the run service."); return; }
      if (r.status !== 200) { fails += 1; setConn({ fails, at: new Date().toISOString() }); timer = setTimeout(tick, 3000); return; }
      if (r.body.run_id !== rid) return;
      fails = 0; setConn(null);
      setRun(r.body); setLog(Array.isArray(l.body) ? l.body : []);
      if (isActive(r.body)) timer = setTimeout(tick, 1500);
      else { outputs(r.body); rec.refresh(); }
    };
    tick();
    return () => { stop = true; clearTimeout(timer); };
  }, [rid]); // eslint-disable-line react-hooks/exhaustive-deps

  const pickTask = (k) => { setOpen(null); go("sandbox", { task: k, mode: variant }); };
  const pickMode = (v) => go("sandbox", { task: key, mode: v });
  const pickRun = (r) => { setOpen(null); go("sandbox", { run: r.run_id, task: r.scenario, mode: r.variant }); };

  const start = async () => {
    setStarting(true); setErr(null); setOpen(null);
    try {
      const r = await fetch(API + "/api/runs", {
        method: "POST", headers: { "Content-Type": "application/json", "Idempotency-Key": crypto.randomUUID() },
        body: JSON.stringify({ scenario: key, variant }),
      });
      const ct = r.headers.get("content-type") || "";
      const b = ct.includes("json") ? await r.json() : null;
      if (b && b.run_id) { pending.current = b; go("sandbox", { run: b.run_id, task: key, mode: variant }); rec.refresh(); }
      else setErr(b && b.error ? `The run service did not start the run: ${typeof b.error === "string" ? b.error : "request rejected"}.`
        : `The run service did not start the run (it answered ${r.status}).`);
    } catch {
      setErr("The run service could not be reached, so no run was started.");
    } finally { setStarting(false); }
  };

  const view = starting ? null : run;          // never show the previous run while a new one is being requested
  const ready = view && out.for === view.run_id;
  const trace = ready ? out.trace : null;

  return (
    <div className="flex flex-col gap-5" style={{ color: C.ink }}>
      <PageHead title="Sandbox"
                sub="Run a controlled coding task through the complete Signal pipeline, from the agent's telemetry to verified governance decisions, inside an isolated test organisation." />

      {(rec.state === "unavailable" || own === false) && !scen.length && <Unavailable title="The run service is not reachable, so no task can be started.">Try again in a moment.</Unavailable>}

      {/* A. Task selection */}
      <Card title="Task" sub="Choose the coding task the agent will carry out">
        <div className="grid gap-2" style={{ gridTemplateColumns: "repeat(auto-fill, minmax(260px, 1fr))" }} role="radiogroup" aria-label="Task">
          {scen.map((s) => <TaskCard key={s.key} s={s} on={s.key === key} agent={ent && ent.directory && ent.directory.agents[0]}
                                     onPick={() => pickTask(s.key)} />)}
        </div>
      </Card>

      {/* B. Execution context and run control */}
      <Card title="Execution context" sub="What this run is, who it runs as, and where it stands" right={view && <Pill v={view.status} />}>
        <Context scenLoaded={scen.length > 0} sel={sel} variant={variant} ent={ent} run={view} trace={trace} starting={starting} rid={rid} conn={conn} />
        <div className="flex items-center gap-4 mt-4 flex-wrap">
          <fieldset className="flex gap-3 text-sm" aria-label="Execution mode">
            {Object.entries(MODES).map(([v, m]) => (
              <label key={v} className="flex items-center gap-1" title={m.help} style={{ color: C.body }}>
                <input type="radio" name="mode" value={v} checked={variant === v} disabled={!!view}
                       onChange={() => pickMode(v)} />{m.name}</label>))}
          </fieldset>
          <button onClick={start} disabled={starting || !sel || !sel.enabled}
                  className="px-4 py-2 rounded text-sm" data-testid="run"
                  style={{ background: C.ink, color: "#fff", opacity: starting || !sel ? 0.6 : 1 }}>
            {starting ? "Starting…" : view ? "Run this task again" : "Run"}</button>
          {view && <a href={href("sandbox", { task: key, mode: variant })} className="text-xs underline" style={{ color: C.body }}>New run setup</a>}
        </div>
        <Note>{RUN_KIND.SIMULATED_REPLAY}</Note>
        {err && <div role="alert" className="text-sm mt-2" style={{ color: C.danger }}>{err}</div>}
      </Card>

      {/* C. Interactive pipeline */}
      <Card title="Pipeline" sub={view ? "Click a stage to see what it reported for this run" : "The stages a run passes through. Start a run or pick a recent one to follow it."}>
        <Pipeline run={view} log={log} out={ready ? out : {}} ent={ent} open={open} setOpen={setOpen} starting={starting || (rid && !view)} />
        {view && view.status === "FAILED" && (
          <div role="alert" className="text-sm mt-3" style={{ color: C.danger }}>
            This run failed{failedStage(view) ? ` during ${STAGE_NAMES[failedStage(view)].toLowerCase()}` : ""}: {firstLine(view.error) || "no reason was recorded"}. Later stages did not run.
          </div>)}
      </Card>

      {/* D. Completed-run summary */}
      {view && view.status === "COMPLETED" && <RunSummary run={view} out={ready ? out : null} />}

      {/* E. Links to detailed evidence */}
      {view && view.status === "COMPLETED" && (
        <Card title="Inspect this run" sub="Detailed evidence and investigations for the same run">
          <div className="flex gap-5 flex-wrap" data-testid="links">
            <Link to={href("explorer", { run: view.run_id, tab: "timeline" })}>Telemetry timeline</Link>
            <Link to={href("explorer", { run: view.run_id, tab: "observables" })}>Observables</Link>
            <Link to={href("explorer", { run: view.run_id, tab: "metrics" })}>Signals & metrics</Link>
            <Link to={href("investigations", { run: view.run_id })}>COP investigations</Link>
          </div>
        </Card>)}

      {/* F. Recent runs */}
      <Card title="Recent runs" sub={`${rec.runs.length} recorded · times in your local time zone`}>
        <div data-testid="recent-runs">
          <Table cols={[["task", "Task", (r) => taskTitle((scen.find((s) => s.key === r.scenario) || {}).ticket)],
                        ["variant", "Mode", (r) => modeName(r.variant)],
                        ["created_at", "Requested", (r) => whenTz(r.created_at)],
                        ["dur", "Duration", (r) => dur(r)],
                        ["status", "Status", (r) => <Pill v={r.status} />],
                        ["run_id", "Run", (r) => <span title={r.run_id} className="text-xs" style={{ color: C.body }}>{r.run_id.slice(-8)}</span>]]}
                 rows={rec.runs} onRow={pickRun} selected={(r) => r.run_id === rid} empty="No runs recorded yet." />
        </div>
      </Card>

      {/* G. Environment configuration */}
      <div data-testid="environment">
        <More title="Environment configuration" sub="The organisation's reference sets used by this run (synthetic)">
          <Environment e={ent} run={view} refs={ready ? out.references : null} />
        </More>
      </div>

      {/* H. Technical details */}
      {view && (
        <div data-testid="technical">
          <More title="Technical details" sub="Stage reports and cross-checks for this run">
            <Technical run={view} out={ready ? out : null} log={log} />
          </More>
        </div>)}
    </div>
  );
}

const firstLine = (s) => (s ? String(s).split("\n")[0].slice(0, 300) : "");
const failedStage = (run) => Object.keys(STAGE_NAMES).find((k) => ((run.stages || {})[k] || {}).state === "FAILED") || null;
function dur(r) {
  if (!r.started_at || !r.finished_at) return isActive(r) ? "running" : "—";
  return `${Math.max(0, Math.round((new Date(r.finished_at) - new Date(r.started_at)) / 1000))} s`;
}

function TaskCard({ s, on, agent, onPick }) {
  const t = s.ticket || {};
  return (
    <button role="radio" aria-checked={on} disabled={!s.enabled} onClick={onPick} data-task={s.key}
            className="text-left rounded p-3" style={{ border: `1px solid ${on ? C.ink : C.rule}`, background: C.panel, opacity: s.enabled ? 1 : 0.5 }}>
      <div className="text-sm font-medium" style={{ color: C.ink }}>{taskTitle(s.ticket)}</div>
      <div className="text-xs mt-1" style={{ color: C.body }}>{t.objective ? `Objective: ${t.objective}.` : ""}</div>
      <dl className="text-xs mt-2 grid gap-x-2" style={{ gridTemplateColumns: "auto 1fr", color: C.body }}>
        <dt style={{ color: C.mute }}>Category</dt><dd>{t.task_class ? words(t.task_class).replaceAll("-", " ") : "Not recorded"}{t.team ? ` · ${t.team} team` : ""}</dd>
        <dt style={{ color: C.mute }}>Agent</dt><dd>{agent ? AGENT[agent.tool] || agent.tool : "Not loaded"}</dd>
        <dt style={{ color: C.mute }}>Execution</dt><dd>Scripted replay</dd>
        <dt style={{ color: C.mute }}>Planned actions</dt><dd>{s.actions ?? "Not recorded"}</dd>
        <dt style={{ color: C.mute }}>Validation</dt><dd>Judged by the task's own tests; governance findings are whatever the COPs conclude from the evidence.</dd>
      </dl>
      {!s.enabled && s.reason && <div className="text-xs mt-1" style={{ color: C.warn }}>Unavailable: {s.reason}</div>}
    </button>
  );
}

function Context({ scenLoaded, sel, variant, ent, run, trace, starting, rid, conn }) {
  const agent = ent && ent.directory && ent.directory.agents[0];
  const id = runIdentity(run);
  const declared = trace ? (trace.execution || {}).operator : agent ? agent.identity : null;
  const prov = trace ? (trace.execution || {}).operator_provenance || {} : null;
  const verified = trace ? verifiedOperator(trace) : null;
  const active = isActive(run);
  const state = starting ? "Requesting a run…" : run ? words(run.status) : rid ? "Loading…" : "No run started";
  return (
    <div data-testid="context">
      <div className="grid gap-4" style={{ gridTemplateColumns: "repeat(auto-fit, minmax(230px, 1fr))" }}>
        <Field k="declared-agent" label="Declared agent (synthetic)">
          {declared || UNKNOWN(ent === false ? "Not available: organisation directory could not be loaded" : "Loading…")}
          <div className="text-xs" style={{ color: C.body }}>
            {agent ? `${AGENT[agent.tool] || agent.tool} · ${agent.group}` : ""}
            {declared ? " · declared by the sandbox organisation, not verified" : ""}</div>
        </Field>
        <Field k="verified-operator" label="Verified operator">
          {verified || UNKNOWN(trace ? "Not established" : run && !active ? "Not established (no stored evidence)" : "Not established yet")}
          <div className="text-xs" style={{ color: C.body }}>
            {verified ? "" : prov ? `The collector received the agent identity as a ${prov.attestation || "declared"} value only.`
              : "Shown after the run has stored its evidence."}</div>
        </Field>
        <Field k="task" label="Task and mode">
          {sel ? taskTitle(sel.ticket) : UNKNOWN(scenLoaded ? "No task selected" : "Loading task definitions…")}
          <div className="text-xs" style={{ color: C.body }}>{modeName(variant)} · scripted replay</div>
        </Field>
        <Field k="tenant" label="Organisation">
          {id.tenant_id || (ent ? ent.tenant_id : null) || UNKNOWN("Not loaded")}
          <div className="text-xs" style={{ color: C.body }}>
            {id.tenant_id ? "reported by this run · synthetic test organisation" : ent ? "sandbox configuration · synthetic test organisation" : ""}</div>
        </Field>
        <Field k="run-id" label="Run ID">
          {starting ? UNKNOWN("Not assigned yet") : run ? run.run_id : rid || UNKNOWN("Not assigned (no run started)")}
          {run && <div className="text-xs" style={{ color: C.body }}>requested {whenTz(run.created_at)}</div>}
        </Field>
        <Field k="session-id" label="Session ID">
          {id.session_id || UNKNOWN(starting || active || (rid && !run) ? "Not available yet: assigned when the agent session starts" : "Not available")}
        </Field>
        <Field k="state" label="Current state">
          {state}
          {conn && <div role="status" className="text-xs" style={{ color: C.warn }}>
            The run service is temporarily unreachable; retrying ({conn.fails} attempt{conn.fails === 1 ? "" : "s"}). Last shown values are kept.</div>}
        </Field>
      </div>
    </div>
  );
}

function Pipeline({ run, log, out, ent, open, setOpen, starting }) {
  return (
    <ol className="flex flex-col gap-1.5" aria-label="Pipeline stages">
      {GROUPS.map((g, i) => {
        const st = run ? groupState(run, g) : "waiting";
        const counts = run ? groupCounts(run, g) : null;
        const t = run ? groupSeconds(run, g) : null;
        const isOpen = open === g.key && !!run;
        return (
          <li key={g.key} data-group={g.key} data-state={st}>
            <button type="button" disabled={!run} aria-expanded={isOpen} onClick={() => setOpen(isOpen ? null : g.key)}
                    className="w-full text-left rounded px-3 py-2 flex items-center gap-3 flex-wrap"
                    style={{ border: `1px solid ${isOpen ? C.ink : C.rule}`, background: C.panel, cursor: run ? "pointer" : "default" }}>
              <span className="text-xs w-5" style={{ color: C.mute }}>{i + 1}</span>
              <span className="text-sm min-w-[220px] flex-1" style={{ color: C.ink }}>{g.name}
                <span className="block text-xs" style={{ color: C.mute }}>{g.backend.map((k) => STAGE_NAMES[k]).join(" + ")}</span></span>
              <span className="text-xs" style={{ color: C.body }}>
                {counts ? counts.filter(([, v]) => v != null).map(([l, v]) => `${v} ${l}`).join(" · ") : ""}
                {g.key === "cops" && out.trace ? ` · ${substantive(out.trace)} with a finding` : ""}</span>
              <span className="text-xs w-12 text-right" style={{ color: C.mute }}>{t != null ? `${t} s` : ""}</span>
              <span className="text-xs px-2 py-0.5 rounded whitespace-nowrap" data-testid="state"
                    style={{ border: `1px solid ${TONE[st]}`, color: TONE[st] }}>
                {starting && !run ? "Waiting" : STATE_LABEL[st]}</span>
            </button>
            {isOpen && (
              <div className="rounded-b px-4 py-3 text-sm" data-panel={g.key}
                   style={{ borderLeft: `1px solid ${C.rule}`, borderRight: `1px solid ${C.rule}`, borderBottom: `1px solid ${C.rule}` }}>
                <p className="text-xs mb-2" style={{ color: C.mute }}>{g.help}</p>
                <StagePanel g={g} run={run} log={log} out={out} ent={ent} />
              </div>)}
          </li>);
      })}
    </ol>
  );
}

const substantive = (trace) => ((trace.runtime || {}).records || []).filter((r) => r.decision_status === "SUBSTANTIVE").length;

function StagePanel({ g, run, log, out, ent }) {
  const st = groupState(run, g);
  if (st === "waiting") return <p className="text-sm" style={{ color: C.mute }}>Waiting for earlier stages. Nothing has been reported yet.</p>;
  if (st === "not_reached") return <p className="text-sm" style={{ color: C.mute }}>Not reached: the run ended before this stage.</p>;
  const partial = st === "incomplete" ? <p className="text-sm mb-2" style={{ color: C.warn }}>Incomplete: {g.backend.filter((k) => stageState(run, k) === "not_reached").map((k) => STAGE_NAMES[k].toLowerCase()).join(" and ")} never ran because the run ended first.</p> : null;
  const errs = g.backend.map((k) => ((run.stages || {})[k] || {})).filter((s) => s.state === "FAILED");
  const P = { task: TaskPanel, telemetry: TelemetryPanel, curation: CurationPanel, reference: ReferencePanel,
              metrics: MetricsPanel, cops: CopPanel, verify: VerifyPanel }[g.key];
  return (
    <>
      {errs.map((s, i) => <div key={i} role="alert" className="text-sm mb-2" style={{ color: C.danger }}>
        Failed: {firstLine((s.detail || {}).error) || "no reason recorded"}</div>)}
      {st === "interrupted" && <div role="alert" className="text-sm mb-2" style={{ color: C.danger }}>
        This stage was still running when the run was marked failed; it never reported a result.</div>}
      {partial}
      <P run={run} log={log} out={out} ent={ent} />
    </>
  );
}

// Shown in panels whose stored outputs are not available for this run.
function NotStored({ out, what }) {
  const s = out[what + "_state"];
  if (!s) return <Note>Stored outputs appear when the run completes.</Note>;
  if (s === "not_produced") return <Note>This run did not store {what}.</Note>;
  if (s === "unavailable") return <Note>The stored {what} could not be loaded just now.</Note>;
  return null;
}

const notYet = (run) => (isActive(run) ? "Not reported yet" : "Not reported");
const sd = (run, k) => ((run.stages || {})[k] || {}).detail || {};

function TaskPanel({ run, log, out }) {
  const ex = out.trace ? out.trace.execution || {} : null;
  const ct = ex && ex.coding_task;
  const acts = ex ? ex.actions || [] : log.filter((e) => e.state === "ACTION").map((e) => e.detail || {});
  const id = runIdentity(run);
  return (
    <>
      <div className="grid gap-3 mb-3" style={{ gridTemplateColumns: "repeat(auto-fit, minmax(170px, 1fr))" }}>
        <Field label="Run ID">{run.run_id}</Field>
        <Field label="Session ID">{id.session_id || UNKNOWN(isActive(run) ? "Not available yet" : "Not available: no session was started")}</Field>
        <Field label="Planned actions">{sd(run, "load_scenario").actions ?? UNKNOWN(notYet(run))}</Field>
        <Field label="Failed tool calls">{sd(run, "agent_execution").actions_failed ?? UNKNOWN(notYet(run))}</Field>
        <Field label="Test validation">{ct ? (ct.final_test_run_passed ? `Passed (final test run, step ${ct.final_test_run_seq})` : "Failed: the final test run did not pass")
          : UNKNOWN(out.trace_state ? "Not recorded" : "Reported when the run completes")}</Field>
        {ct && <Field label="Test runs">{ct.test_runs} run, {ct.test_runs_failed} failed before passing</Field>}
        {ct && <Field label="Edits">{ct.edits_applied} applied, {ct.edits_failed} failed, {ct.edits_not_replayed} not replayed</Field>}
      </div>
      <Table cols={[["seq", "Step"], ["tool", "Tool"], ["ok", "Outcome", (a) => (a.ok ? "succeeded" : <span style={{ color: C.danger }}>failed</span>)],
                    ...(ex ? [["duration_ms", "Duration", (a) => (a.duration_ms != null ? `${a.duration_ms} ms` : "—")]] : [])]}
             rows={acts} empty="No tool call reported yet." />
      {ex && (ex.not_replayed || []).length > 0 && <Note>Not replayed: {(ex.not_replayed || []).map((x) => (typeof x === "object" ? x.seq ?? JSON.stringify(x) : x)).join(", ")}.</Note>}
      {!ex && <Note>Tool calls appear as the session reports them; durations and the test result are added when the run stores its record.</Note>}
    </>
  );
}

function TelemetryPanel({ run, out }) {
  const ev = out.events;
  const ing = out.trace ? out.trace.ingest || {} : null;
  const ex = out.trace ? out.trace.execution || {} : null;
  const obs = out.observables || [];
  const sent = sd(run, "agent_execution").hook_payloads_sent;
  const sessions = ev ? [...new Set(ev.map((e) => e.session_id).filter(Boolean))] : [];
  const tus = ev ? new Set(ev.map((e) => e.tool_use_id).filter(Boolean)).size : null;
  const byName = ev ? tally(ev, "hook_event_name") : [];
  const collector = obs.length ? [...new Set(obs.flatMap((o) => o.contributing || []))].join(", ") : null;
  return (
    <>
      <div className="grid gap-3" style={{ gridTemplateColumns: "repeat(auto-fit, minmax(170px, 1fr))" }}>
        <Field label="Collector">{collector ? `${collector} (${AGENT[obs[0].tool] || obs[0].tool} hooks)` : UNKNOWN("Reported when the run completes")}</Field>
        <Field label="Events sent by the session">{sent ?? UNKNOWN(notYet(run))}</Field>
        <Field label="Raw events stored">{ev ? ev.length : UNKNOWN("Not loaded")}</Field>
        <Field label="Accepted / rejected">{ing ? `${ing.payloads_loaded} accepted · ${ing.rejected_unparsed} unreadable · ${ing.rejected_untyped} untyped` : UNKNOWN("Not loaded")}</Field>
        <Field label="Correlation">{ev ? `${sessions.length} session id${sessions.length === 1 ? "" : "s"} · ${tus} tool-call ids` : UNKNOWN("Not loaded")}</Field>
      </div>
      {byName.length > 0 && <Note>By event: {byName.map(([k, v]) => `${k} ${v}`).join(" · ")}.</Note>}
      {ex && <Note>Missing telemetry: {ex.complete_replay && !(ex.not_replayed || []).length && sent === (ev || []).length
        ? "none detected (every planned step was replayed and every sent event was stored)."
        : `${(ex.not_replayed || []).length} step(s) not replayed; ${sent ?? "?"} events sent, ${ev ? ev.length : "?"} stored.`}</Note>}
      <NotStored out={out} what="events" />
      {ev && <div className="mt-2"><Link to={href("explorer", { run: run.run_id, tab: "timeline" })}>Open the telemetry timeline</Link></div>}
    </>
  );
}

function CurationPanel({ run, out }) {
  const ing = out.trace ? out.trace.ingest || {} : null;
  const d = sd(run, "curation");
  const rows = ing ? ing.observable_rows || [] : [];
  const obs = out.observables || null;
  const failures = rows.filter((r) => r.error_type || r.success === false);
  const withRefs = rows.filter((r) => (r.source_refs || []).length).length;
  const dedup = obs ? new Set(obs.map((o) => o.dedup_key)).size : null;
  return (
    <>
      <div className="grid gap-3" style={{ gridTemplateColumns: "repeat(auto-fit, minmax(170px, 1fr))" }}>
        <Field label="Raw records read">{d.raw_lines ?? UNKNOWN(notYet(run))}</Field>
        <Field label="Observables">{d.observables ?? UNKNOWN(notYet(run))}</Field>
        <Field label="Rejected">{d.raw_lines != null ? `${d.rejected_unparsed} unreadable · ${d.rejected_untyped} untyped` : UNKNOWN(notYet(run))}</Field>
        <Field label="De-duplication">{obs ? `${dedup} distinct keys for ${obs.length} observables` : UNKNOWN("Not loaded")}</Field>
        <Field label="Provenance">{ing ? `${withRefs} of ${rows.length} observables point to their raw record` : UNKNOWN("Not loaded")}</Field>
        <Field label="Disputed values">{ing ? `${ing.conflicts} conflicts between collectors` : UNKNOWN("Not loaded")}</Field>
      </div>
      {ing && <Note>Observable types: {Object.entries(ing.observable_types || {}).map(([k, v]) => `${words(k)} ${v}`).join(" · ")}.</Note>}
      {ing && <Note>Mapped fields (observables with a value): {Object.entries(ing.fields_filled || {}).map(([k, v]) => `${k} ${v}`).join(", ")}.</Note>}
      {ing && <Note>Failures preserved: {failures.length ? failures.map((f) => `${f.tool_name || words(f.observable_type)}${f.error_type ? ` (${f.error_type})` : ""}`).join(", ") : "none recorded"}.
        {" "}Per-field status rows written: {ing.field_status_rows ?? "not reported"} (their contents are not exposed by the run service).</Note>}
      <NotStored out={out} what="trace" />
      {obs && <div className="mt-2"><Link to={href("explorer", { run: run.run_id, tab: "observables" })}>Open the observables</Link></div>}
    </>
  );
}

function refVersion(r) {
  if (!r || typeof r !== "object" || Array.isArray(r)) return null;
  if (r.version) return r.version;
  if (Array.isArray(r.versions) && r.versions.length) return r.versions[r.versions.length - 1].version;
  return null;
}
const refSize = (r) => (r == null ? null : Array.isArray(r) ? r.length : typeof r === "object" ? Object.keys(r).length : 1);

function ReferencePanel({ run, out, ent }) {
  const d = sd(run, "enterprise_reference");
  const h = sd(run, "tenant_history");
  const refs = out.references || null;
  const trust = refs && refs.reference_trust ? refs.reference_trust.references || {} : null;
  const consumers = Object.fromEntries(((ent && ent.references) || []).map((r) => [r.artifact, r.consumers || []]));
  const arts = d.artifacts || [];
  return (
    <>
      <div className="grid gap-3 mb-2" style={{ gridTemplateColumns: "repeat(auto-fit, minmax(170px, 1fr))" }}>
        <Field label="Organisation">{d.tenant_id || h.tenant_id || UNKNOWN(notYet(run))}</Field>
        <Field label="Reference version">{d.version || UNKNOWN(notYet(run))}</Field>
        <Field label="Reference sets attached">{d.artifacts ? arts.length : UNKNOWN(notYet(run))}</Field>
        <Field label="Earlier sessions">{d.history_sessions ?? h.sessions ?? UNKNOWN(notYet(run))}</Field>
      </div>
      {arts.length > 0 && (
        <ul className="text-xs flex flex-col gap-1" style={{ color: C.body }}>
          {arts.map((a) => {
            const r = refs ? refs[a] : undefined;
            const n = refSize(r);
            const missing = refs && (r === undefined || n === 0);
            return (
              <li key={a}>
                <span style={{ color: C.ink }}>{words(a)}</span>
                {refs ? (missing ? <span style={{ color: C.warn }}> · {r === undefined ? "not included in this run's stored references" : "empty"}</span>
                  : ` · ${refVersion(r) ? `version ${refVersion(r)}` : "no version stated"}`) : ""}
                {trust ? (trust[a] ? " · trust source declared" : a === "reference_trust" ? "" : " · no trust entry") : ""}
                {(consumers[a] || []).length ? ` · read by ${consumers[a].map(copName).join(", ")}` : ""}
              </li>);
          })}
        </ul>)}
      <Note>A populated reference set is not proof that it is authorised; trust is shown only where the organisation's trust list names a source and approver.</Note>
      <NotStored out={out} what="references" />
    </>
  );
}

function MetricsPanel({ run, out }) {
  const ms = out.metrics;
  const n = sd(run, "metrics").metric_events;
  return (
    <>
      <div className="grid gap-3 mb-2" style={{ gridTemplateColumns: "repeat(auto-fit, minmax(170px, 1fr))" }}>
        <Field label="Metrics calculated">{n ?? UNKNOWN(notYet(run))}</Field>
        {ms && <Field label="By state">{tally(ms, "state").map(([k, v]) => `${words(k)} ${v}`).join(" · ")}</Field>}
      </div>
      {ms && <Table cols={[["metric_id", "Metric", (m) => <span title={m.metric_id}>{metricName(m.metric_id)}</span>],
                            ["value", "Value", (m) => (m.value == null ? UNKNOWN("no value") : typeof m.value === "object" ? "structured" : String(m.value))],
                            ["state", "State", (m) => <Pill v={m.state} />],
                            ["basis", "Inputs present", (m) => (m.basis_present == null ? "—" : m.basis_present ? "yes" : "no")],
                            ["src", "Definition version", (m) => <span className="text-xs">{String(m.source || "").split("@")[1] || "—"}</span>],
                            ["cons", "Read by", (m) => <span className="text-xs">{(METRIC_CONSUMERS[m.metric_id] || []).map(copName).join(", ") || "—"}</span>]]}
                     rows={ms} />}
      <Note>The runtime has no separate signal objects: each metric value is the signal the COPs read. Unknown means the inputs were absent; no value is filled in.</Note>
      <NotStored out={out} what="metrics" />
      {ms && <div className="mt-2"><Link to={href("explorer", { run: run.run_id, tab: "metrics" })}>Open signals & metrics</Link></div>}
    </>
  );
}

const outcomes = (trace) => ((trace && trace.runtime && trace.runtime.records) || []).map(copOutcome)
  .sort((a, b) => copOrder(a.cop) - copOrder(b.cop));
const SUPPORT = { SUPPORTED: "Supported", PROVISIONALLY_SUPPORTED: "Provisionally supported", INSUFFICIENT_EVIDENCE: "Insufficient evidence" };

function CopPanel({ run, out }) {
  const d = sd(run, "cop_evaluation");
  if (!out.trace) return (
    <>
      <p className="text-sm">{d.cops != null ? `${d.cops} COPs ${stageState(run, "cop_evaluation") === "completed" ? "evaluated" : "being evaluated"}.` : "Evaluation has not reported yet."}</p>
      <NotStored out={out} what="trace" />
    </>);
  const os = outcomes(out.trace);
  return (
    <>
      <p className="text-sm mb-2">{os.length} COPs evaluated: {os.filter((o) => o.substantive).length} reached a finding, {os.length - os.filter((o) => o.substantive).length} were inconclusive.
        {" "}Verification support: {tally(os, "support").map(([k, v]) => `${v} ${(SUPPORT[k] || k).toLowerCase()}`).join(", ")}.
        {" "}A completed evaluation does not mean every COP had enough evidence.</p>
      <Table cols={[["cop", "COP", (o) => <a href={href("investigations", { run: run.run_id, cop: o.cop })} className="underline" style={{ color: C.ink }}>{copName(o.cop)}</a>],
                    ["decision_status", "Status", (o) => <Pill v={o.decision_status} />],
                    ["label", "Label"],
                    ["substantive", "Finding", (o) => (o.substantive ? "yes" : "no")],
                    ["support", "Verification support", (o) => SUPPORT[o.support] || UNKNOWN("Not recorded")],
                    ["missing", "Missing evidence", (o) => (o.missing_evidence.length ? `${o.missing_evidence.length} item${o.missing_evidence.length === 1 ? "" : "s"}` : "none")],
                    ["exec", "Final action · lifecycle", (o) => <ActionLine row={views(out.trace)[o.cop] || {}} />]]}
             rows={os} />
      <Note>Each COP opens in Investigations with this run selected. A finding such as SUFFICIENT describes evidence; the action is shown separately.</Note>
    </>
  );
}

const EXEC = { NOT_EXECUTED_DRY_RUN: "Not executed (dry run)", NOT_EXECUTED_NO_ACTION: "No action to execute" };

// Lifecycle views of every COP in the trace, plus the approval requests the run stopped at (no decision stored).
const views = (trace) => {
  const rt = (trace && trace.runtime) || {};
  const m = {};
  (rt.records || []).forEach((r) => { m[r.cop] = lifecycleView(r, { trace }); });
  (rt.interrupted || []).forEach((p) => { if (p.cop && !m[p.cop]) m[p.cop] = lifecycleView({ pending_approval: p }); });
  return m;
};

function VerifyPanel({ run, out }) {
  const p = sd(run, "persist_trace");
  if (!out.trace) return (
    <>
      <p className="text-sm">{p.cop_records != null ? `${p.cop_records} decisions stored.` : "Persistence has not reported yet."}</p>
      <NotStored out={out} what="trace" />
    </>);
  const per = (out.trace.runtime || {}).persisted || {};
  const vs = Object.values(views(out.trace)).sort((a, b) => copOrder(a.cop) - copOrder(b.cop));
  const os = outcomes(out.trace);
  const nProp = os.filter(proposed).length, nExec = os.filter(executed).length;
  const nReal = vs.filter((v) => v.outcome.external_effect).length;
  const timeline = [{ run_id: run.run_id, mode: (out.trace.runtime || {}).mode, cops: vs }];
  return (
    <>
      <p className="text-sm mb-1" data-testid="action-totals">{nProp} action{nProp === 1 ? "" : "s"} proposed, {nExec} executed{nExec ? " (simulated or sandbox only)" : ""}, {nReal} with a confirmed external effect.
        {nExec === 0 ? " Every proposed action is recorded as not executed: this sandbox does not enforce." : ""}</p>
      <Note>Finding → verification → action → outcome. A verifier pass does not mean an action was executed. NONE is an explicit outcome. Dry-run WATCH and ALERT were not delivered.
        {" "}Triage "fail" means a verified reading needs attention; it is not a failed verification.</Note>
      <div className="mt-2"><ActionCounts rows={vs.map(summaryRow)} testid="run-action-counts" /></div>
      <div className="mt-3"><ActionTimeline runs={timeline} /></div>
      <div className="mt-3" data-testid="lifecycle-table">
        <Table cols={[["cop", "COP", (v) => <a href={href("investigations", { run: run.run_id, cop: v.cop })} className="underline" style={{ color: C.ink }}>{copName(v.cop)}</a>],
                      ["finding", "Finding", (v) => <span>{v.finding.label || "—"}<span className="block text-xs" style={{ color: C.mute }}>{SUPPORT[v.finding.support] || words(v.finding.status)}</span></span>],
                      ["ver", "Verification", (v) => <span title={Object.entries(v.verification.tally).map(([k, n]) => `${n} ${k}`).join(", ")}>{v.verification.result ? <Pill v={v.verification.result} /> : "—"}</span>],
                      ["proposed", "Proposed", (v) => <ActionName a={v.proposed.action} typed={v.proposed.typed} />],
                      ["authority", "Authority", (v) => <span title={v.authority.text}>{words(v.authority.decision)}</span>],
                      ["final", "Final", (v) => <ActionName a={v.final.action} />],
                      ["stage", "Lifecycle", (v) => <span><StagePill stage={v.stage} /><span className="block text-xs" style={{ color: C.mute }}>{EXEC[v.execution_status] || words(v.execution_status)}</span></span>],
                      ["outcome", "Outcome", (v) => <span className="text-xs">{v.outcome.text}{v.outcome.intervention_note ? ` ${v.outcome.intervention_note}` : ""}{v.handoff ? ` Handoff to ${copName(v.handoff.receiver)}: ${v.handoff.handoff_recorded ? "recorded" : "not delivered"}.` : ""}</span>]]}
               rows={vs} />
      </div>
      <Note>Stored: {per.cop_decisions ?? "?"} decisions, {per.cop_tool_calls ?? "?"} tool calls, {per.cop_memory_records ?? "?"} memory records, {per.cop_memory_access_log ?? "?"} memory reads.
        {" "}{p.stored === true ? "Written to durable storage." : p.stored === false ? "Durable storage was not confirmed." : "This deployment does not report a durable-storage confirmation."}</Note>
    </>
  );
}

function RunSummary({ run, out }) {
  const tr = out && out.trace;
  const s = runSummary(run, tr);
  const os = tr ? outcomes(tr) : [];
  const sup = Object.fromEntries(s.support || []);
  const rejected = os.filter((o) => o.failed_checks.length).length;
  return (
    <Card title="Run summary" sub="Read from this run's stored record">
      <div className="grid gap-3" data-testid="summary" style={{ gridTemplateColumns: "repeat(auto-fit, minmax(150px, 1fr))" }}>
        <Stat label="Task result" value={s.task ? (s.task.passed ? "Passed" : "Failed") : "—"}
              sub={s.task ? `${s.task.test_runs_failed} of ${s.task.test_runs} test runs failed on the way` : tr === undefined ? "loading" : "not recorded"} />
        <Stat label="Tool calls" value={s.actions} sub={s.actions != null ? `${s.actions_failed} failed` : null} />
        <Stat label="Raw events" value={s.raw_events} />
        <Stat label="Observables" value={s.observables} />
        <Stat label="Metrics" value={s.metrics} />
        <Stat label="COPs evaluated" value={s.cops} />
        <Stat label="Findings" value={tr ? sup.SUPPORTED || 0 : null}
              sub={tr ? `supported · ${sup.PROVISIONALLY_SUPPORTED || 0} provisional · ${sup.INSUFFICIENT_EVIDENCE || 0} insufficient evidence · ${rejected} with a failed verifier check` : null} />
        <Stat label="Actions" value={tr ? `${s.proposed} proposed` : null}
              sub={tr ? `${s.executed} executed${s.executed ? " (simulated or sandbox only)" : ""} · see Verification, actions & persistence` : null} />
        <Stat label="Storage" value={s.persisted ? `${s.persisted.cop_decisions} stored` : null}
              sub={s.stored === true ? "durable storage confirmed" : s.persisted ? "durable storage not reported" : null} />
      </div>
      {out && !tr && <Note>The stored record for this run could not be loaded, so only stage-reported figures are shown.</Note>}
    </Card>
  );
}

function Environment({ e, run, refs }) {
  if (e === false) return <p className="text-sm" style={{ color: C.mute }}>The organisation's configuration could not be loaded.</p>;
  if (!e) return <p className="text-sm" style={{ color: C.mute }}>Loading…</p>;
  const d = run ? sd(run, "enterprise_reference") : null;
  return (
    <>
      <p className="text-sm" style={{ color: C.body }}>
        {d && d.version ? `This run used reference version ${d.version} of ${d.tenant_id} (digest ${String(d.digest || "").slice(0, 12)}): ${(d.artifacts || []).length} reference sets, ${d.history_sessions ?? "?"} earlier sessions.`
          : `Current configuration: ${e.tenant_id}, reference version ${e.version} (digest ${String(e.digest || "").slice(0, 12)}).`}
        {" "}All reference data is synthetic.</p>
      <Note>A populated record is not proof of authorisation.</Note>
      <More title="Full reference table" sub="For audit">
        <Table cols={[["artifact", "Reference set", (r) => words(r.artifact)], ["synthetic", "Origin", (r) => (r.synthetic ? "synthetic" : "from earlier runs")],
                      ["version", "Version", (r) => r.version || refVersion(refs && refs[r.artifact]) || "not stated"], ["approved_by", "Approved by", (r) => r.approved_by || "not stated"],
                      ["entries", "Entries"], ["consumers", "Read by", (r) => (r.consumers || []).map(copName).join(", ")]]} rows={e.references || []} />
        {(e.unexpressed_policies || []).length > 0 && (
          <Note>Not expressible as policy rules: {e.unexpressed_policies.map((p) => `${p.policy_id} (${p.why})`).join("; ")}</Note>)}
      </More>
    </>
  );
}

function Detail({ v }) {
  if (v == null) return "—";
  if (Array.isArray(v)) return v.length ? v.map((x) => (typeof x === "object" ? Object.values(x).join(" ") : String(x))).join(", ") : "none";
  if (typeof v === "object") return Object.entries(v).map(([k, x]) => `${words(k)}: ${typeof x === "object" ? "…" : x}`).join(" · ");
  const s = String(v);
  return /^[0-9a-f]{40,}$/.test(s) ? s.slice(0, 12) + "…" : s;
}

function Technical({ run, out, log }) {
  const checks = consistency(run, out ? { trace: out.trace, events: out.events, observables: out.observables, metrics: out.metrics } : null);
  return (
    <>
      <div className="flex flex-col gap-1.5">
        {Object.keys(STAGE_NAMES).map((k) => {
          const s = (run.stages || {})[k] || { state: "PENDING" };
          const t = stageSeconds(run, k);
          const det = s.detail || {};
          return (
            <details key={k} data-stage={k} className="rounded" style={{ border: `1px solid ${C.rule}` }}>
              <summary className="cursor-pointer px-3 py-2 text-sm flex gap-3 flex-wrap">
                <span style={{ color: C.ink }}>{STAGE_NAMES[k]}</span>
                <span className="text-xs" style={{ color: C.body }}>{STATE_LABEL[stageState(run, k)]}{t != null ? ` · ${t} s` : ""}</span>
              </summary>
              <dl className="px-3 pb-3 text-xs grid gap-x-3 gap-y-1" style={{ gridTemplateColumns: "max-content 1fr", color: C.body }}>
                <dt style={{ color: C.mute }}>Started</dt><dd>{whenTz(s.started_at) || "—"}</dd>
                <dt style={{ color: C.mute }}>Finished</dt><dd>{whenTz(s.finished_at) || "—"}</dd>
                {Object.entries(det).filter(([x]) => x !== "error").map(([x, v]) => (
                  <Fragment key={x}><dt style={{ color: C.mute }}>{words(x)}</dt><dd className="break-all"><Detail v={v} /></dd></Fragment>))}
                {det.error && <><dt style={{ color: C.danger }}>Error</dt><dd style={{ color: C.danger }}>{firstLine(det.error)}</dd></>}
              </dl>
            </details>);
        })}
      </div>
      <div className="text-xs mt-3" style={{ color: C.body }}>
        Run {run.run_id} · mode {modeName(run.variant)} · {log.length} stage reports · stored outputs:{" "}
        {out ? ["trace", "events", "observables", "metrics", "references"].map((n) => `${n} ${out[n + "_state"] === "ok" ? "loaded" : words(out[n + "_state"] || "pending")}`).join(", ") : "not loaded"}
      </div>
      {run.error && (
        <details className="mt-2 text-xs"><summary className="cursor-pointer" style={{ color: C.danger }}>Recorded failure</summary>
          <pre className="whitespace-pre-wrap mt-1" style={{ color: C.body }}>{run.error}</pre></details>)}
      <div className="mt-3" data-testid="consistency">
        <div className="text-xs mb-1" style={{ color: C.mute }}>Cross-checks within this run (shown, never corrected)</div>
        <Table cols={[["check", "Check"], ["a", "Expected", (c) => String(c.a ?? "—")], ["b", "Found", (c) => String(c.b ?? "—")],
                      ["ok", "Result", (c) => (c.ok == null ? "not checkable" : c.ok ? "agrees" : <span style={{ color: C.danger }}>disagrees</span>)]]}
               rows={checks} empty="Cross-checks run once the run has stored its outputs." />
      </div>
    </>
  );
}
