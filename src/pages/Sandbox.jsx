import { useEffect, useRef, useState } from "react";
import { C } from "../theme";
import { PageHead, Card, Table, Pill, Unavailable, More, Stat, Link } from "../components/ui";
import { API, get, href, STAGES, RUN_KIND, taskTitle, copName, copOrder, show, secs, when } from "../lib/signal";
import { AGENT } from "../theme";
import { Chain } from "./Home";

const STATE_TONE = { COMPLETED: C.good, RUNNING: C.accent, FAILED: C.danger, PENDING: C.mute };

function stageNote(k, d) {
  if (!d) return "";
  switch (k) {
    case "tenant_history": return `${d.sessions} earlier sessions${d.built_now ? " (prepared now)" : ""}`;
    case "load_scenario": return `${d.actions} planned actions`;
    case "agent_execution": return `${d.hook_payloads_sent} telemetry events · ${d.actions_failed} failed actions`;
    case "curation": return `${d.raw_lines} raw records → ${d.observables} observables`;
    case "enterprise_reference": return `${(d.artifacts || []).length} reference sets`;
    case "metrics": return `${d.metric_events} metrics`;
    case "cop_evaluation": return `${d.cops} COP decisions${d.interrupted ? ` · ${d.interrupted} interrupted` : ""}`;
    case "persist_trace": return `${d.cop_records} decisions stored`;
    default: return "";
  }
}

function pipelineCounts(run, cops) {
  const d = (k) => ((run.stages || {})[k] || {}).detail || {};
  return { Telemetry: d("agent_execution").hook_payloads_sent, Observables: d("curation").observables,
    "Signals & metrics": d("metrics").metric_events, "COP decisions": d("cop_evaluation").cops,
    "Independent verification": cops ? `${cops.filter((c) => c.verified).length} verified` : undefined };
}

function Progress({ run }) {
  return (
    <ol className="grid gap-2" style={{ gridTemplateColumns: "repeat(auto-fit, minmax(150px, 1fr))" }} aria-label="Execution stages">
      {STAGES.map(([k, name, what], i) => {
        const s = (run.stages || {})[k] || { state: "PENDING" };
        const t = secs(s.started_at, s.finished_at);
        return (
          <li key={k} className="rounded p-2" data-stage={k} data-state={s.state}
              style={{ border: `1px solid ${s.state === "PENDING" ? C.rule : STATE_TONE[s.state] || C.rule}`,
                       background: s.state === "RUNNING" ? C.soft : C.panel }}>
            <div className="text-xs" style={{ color: C.mute }}>{i + 1}. {s.state.toLowerCase()}{t != null ? ` · ${t}s` : ""}</div>
            <div className="text-sm" style={{ color: C.ink }}>{name}</div>
            <div className="text-xs" style={{ color: C.body }}>{stageNote(k, s.detail) || what}</div>
          </li>);
      })}
    </ol>
  );
}

function Summary({ run, cops, gt, actions }) {
  const v = cops.filter((c) => c.verified).length;
  const subst = cops.filter((c) => c.decision_status === "SUBSTANTIVE");
  const ae = ((run.stages || {}).agent_execution || {}).detail || {};
  const cur = ((run.stages || {}).curation || {}).detail || {};
  const met = ((run.stages || {}).metrics || {}).detail || {};
  const failed = actions.filter((a) => !a.detail.ok).length;
  return (
    <>
      <div className="grid gap-3" style={{ gridTemplateColumns: "repeat(auto-fit, minmax(140px, 1fr))" }}>
        <Stat label="Telemetry events" value={ae.hook_payloads_sent} />
        <Stat label="Observables" value={cur.observables} />
        <Stat label="Metrics" value={met.metric_events} />
        <Stat label="COP decisions" value={cops.length} sub={`${subst.length} reached a finding`} />
        <Stat label="Verified findings" value={`${v} / ${cops.length}`} sub="every blocking verifier check held" />
        <Stat label="Duration" value={secs(run.started_at, run.finished_at) != null ? `${secs(run.started_at, run.finished_at)}s` : "—"} />
      </div>
      <div className="text-sm mt-4" style={{ color: C.ink }}>
        <div><b>Agent activity.</b> {actions.length} tool calls executed, {failed} failed
          ({actions.map((a) => `${a.detail.tool}${a.detail.ok ? "" : " ✕"}`).join(", ")}).</div>
        {gt && gt.coding && (
          <div className="mt-1"><b>Task result.</b> {gt.coding.task_completed ? "Completed: the final test run passed." : "Not completed: the final test run failed."}{" "}
            {gt.coding.test_runs_failed} of {gt.coding.test_runs} test runs failed along the way.</div>)}
        <div className="mt-1"><b>Governance findings.</b>{" "}
          {subst.length ? subst.map((c) => `${copName(c.cop)}: ${c.label}`).join(" · ") : "no COP reached a finding"}.
          {" "}{cops.length - subst.length} COPs were inconclusive for lack of evidence.</div>
      </div>
    </>
  );
}

export default function Sandbox({ sig, params, go }) {
  const { rec } = sig;
  const [ent, setEnt] = useState(null);
  const [key, setKey] = useState("a");
  const [variant, setVariant] = useState("ground_truth_edit");
  const [run, setRun] = useState(null);
  const [log, setLog] = useState([]);
  const [out, setOut] = useState({});
  const [err, setErr] = useState(null);
  const [busy, setBusy] = useState(false);
  const ridRef = useRef(null);
  const rid = params.run || null;
  const scen = rec.scenarios || [];

  useEffect(() => { get("/api/enterprise").then((r) => r.status === 200 && setEnt(r.body)).catch(() => {}); }, []);

  // Follow the selected run until it ends; a dropped answer is retried a few times, then reported.
  useEffect(() => {
    ridRef.current = rid;
    setRun(null); setLog([]); setOut({});
    if (!rid) return;
    let stop = false, failures = 0;
    const tick = async () => {
      let r, l;
      try {
        [r, l] = await Promise.all([get(`/api/runs/${rid}`), get(`/api/runs/${rid}/stages`)]);
      } catch (e) {
        if (stop) return;
        if (++failures <= 5) setTimeout(tick, 1500); else setErr(`could not load run: ${e.message}`);
        return;
      }
      if (stop || ridRef.current !== rid) return;
      failures = 0;
      if (r.status !== 200) { setErr(show(r.body.error)); return; }
      setRun(r.body); setLog(l.body); setKey(r.body.scenario);
      if (r.body.status === "QUEUED" || r.body.status === "RUNNING") setTimeout(tick, 1000);
      else {
        if (r.body.status === "COMPLETED") {
          const [c, g] = await Promise.all([get(`/api/runs/${rid}/cops`), get(`/api/runs/${rid}/ground_truth`).catch(() => null)]);
          if (!stop && ridRef.current === rid) setOut({ cops: c.status === 200 ? c.body : [], gt: g && g.status === 200 ? g.body : null });
        }
        rec.refresh();
      }
    };
    tick();
    return () => { stop = true; };
  }, [rid]);

  const start = async () => {
    setBusy(true); setErr(null);
    try {
      const r = await fetch(API + "/api/runs", {
        method: "POST", headers: { "Content-Type": "application/json", "Idempotency-Key": crypto.randomUUID() },
        body: JSON.stringify({ scenario: key, variant }),
      });
      const ct = r.headers.get("content-type") || "";
      const b = ct.includes("json") ? await r.json() : { error: `run service answered ${r.status}` };
      if (b.run_id) { go("sandbox", { run: b.run_id }); rec.refresh(); } else setErr(show(b.error || b));
    } catch (e) { setErr(e.message); } finally { setBusy(false); }
  };

  const sel = scen.find((s) => s.key === key);
  const agent = ent && ent.directory && (ent.directory.agents || [])[0];
  const actions = log.filter((e) => e.state === "ACTION");
  const running = run && (run.status === "QUEUED" || run.status === "RUNNING");
  const firstCop = out.cops && out.cops.length ? [...out.cops].sort((a, b) => copOrder(a.cop) - copOrder(b.cop))[0].cop : null;

  return (
    <div className="flex flex-col gap-5">
      <PageHead title="Sandbox"
                sub="Run a controlled coding task through the complete Signal pipeline, from the agent's telemetry to verified governance decisions, inside an isolated test organisation." />

      {rec.state === "unavailable" && <Unavailable title="The run service is not reachable, so no task can be started.">{rec.error}</Unavailable>}

      <Card title="1. Choose a task">
        <div className="grid gap-2" style={{ gridTemplateColumns: "repeat(auto-fill, minmax(230px, 1fr))" }} role="radiogroup" aria-label="Task">
          {scen.map((s) => {
            const on = s.key === key;
            return (
              <button key={s.key} role="radio" aria-checked={on} disabled={!s.enabled || running}
                      onClick={() => setKey(s.key)} className="text-left rounded p-3"
                      style={{ border: `1px solid ${on ? C.accent : C.rule}`, background: on ? C.soft : C.panel, opacity: s.enabled ? 1 : 0.5 }}>
                <div className="text-sm" style={{ color: C.ink }}>{taskTitle(s.ticket)}</div>
                <div className="text-xs mt-1" style={{ color: C.mute }}>{s.ticket ? `${s.ticket.ticket} · ${s.ticket.team} · ${s.actions} planned actions` : ""}</div>
              </button>);
          })}
        </div>
      </Card>

      <Card title="2. Context and run">
        <div className="grid gap-4" style={{ gridTemplateColumns: "repeat(auto-fit, minmax(220px, 1fr))" }}>
          <div className="text-sm">
            <div className="text-xs" style={{ color: C.mute }}>Agent</div>
            <div>{agent ? agent.identity : "—"}</div>
            <div className="text-xs" style={{ color: C.body }}>{agent ? `${AGENT[agent.tool] || agent.tool} · ${agent.group}` : ""}</div>
          </div>
          <div className="text-sm">
            <div className="text-xs" style={{ color: C.mute }}>Task</div>
            <div>{sel && sel.ticket ? sel.ticket.objective : "—"}</div>
            <div className="text-xs" style={{ color: C.body }}>{sel && sel.ticket ? `requested by ${sel.ticket.team} · ${sel.ticket.task_class.replaceAll("-", " ")}` : ""}</div>
          </div>
          <div className="text-sm">
            <div className="text-xs" style={{ color: C.mute }}>Execution</div>
            <div>Scripted replay in an isolated workspace</div>
            <div className="text-xs" style={{ color: C.body }}>Organisation: {ent ? `${ent.tenant_id} (test organisation)` : "—"}</div>
          </div>
        </div>
        <div className="flex items-center gap-3 mt-4 flex-wrap">
          <button onClick={start} disabled={busy || running || rec.state !== "ready" || !sel || !sel.enabled}
                  className="px-4 py-2 rounded text-sm" style={{ background: C.accent, color: "#fff", opacity: busy || running ? 0.6 : 1 }}>
            {running ? "Running…" : busy ? "Starting…" : "Run"}</button>
          <span className="text-xs max-w-2xl" style={{ color: C.mute }}>{RUN_KIND.SIMULATED_REPLAY}</span>
        </div>
        {err && <div role="alert" className="text-sm mt-2" style={{ color: C.danger }}>{err}</div>}
      </Card>

      {!rid && (
        <Card title="3. The pipeline" sub="What a run passes through; counts appear as the run reports them">
          <Chain />
        </Card>)}
      {rid && !run && !err && <p className="text-sm" style={{ color: C.mute }}>Loading run…</p>}
      {run && (
        <Card title={`3. Execution: ${taskTitle((scen.find((s) => s.key === run.scenario) || {}).ticket)}`}
              sub={`Run ${run.run_id} · ${when(run.created_at)}`}
              right={<Pill v={run.status} />}>
          <div className="mb-3"><Chain counts={pipelineCounts(run, out.cops)} /></div>
          <Progress run={run} />
          {run.error && <div role="alert" className="text-sm mt-3" style={{ color: C.danger }}>{run.error}</div>}
        </Card>)}

      {run && run.status === "COMPLETED" && out.cops && (
        <Card title="4. What happened" sub="Derived from this run's stored outputs">
          <Summary run={run} cops={out.cops} gt={out.gt} actions={actions} />
          <div className="flex gap-4 mt-4 flex-wrap" aria-label="Inspect this run">
            <Link to={href("explorer", { run: run.run_id, tab: "timeline" })}>Telemetry events</Link>
            <Link to={href("explorer", { run: run.run_id, tab: "observables" })}>Observables</Link>
            <Link to={href("explorer", { run: run.run_id, tab: "metrics" })}>Signals & metrics</Link>
            <Link to={href("investigations", { run: run.run_id })}>COP evaluation</Link>
            {firstCop && <Link to={href("investigations", { run: run.run_id, cop: firstCop })}>Verifier details</Link>}
          </div>
        </Card>)}

      <More title="Recent sandbox runs" sub={`${rec.runs.length} recorded`} open={!rid}>
        <Table cols={[["run_id", "Run", (r) => <span title={r.run_id}>{r.run_id.slice(-8)}</span>],
                      ["task", "Task", (r) => taskTitle((scen.find((s) => s.key === r.scenario) || {}).ticket)],
                      ["created_at", "Requested", (r) => when(r.created_at)], ["status", "Status", (r) => <Pill v={r.status} />]]}
               rows={rec.runs} onRow={(r) => go("sandbox", { run: r.run_id })} selected={(r) => r.run_id === rid} />
      </More>

      {run && run.status === "COMPLETED" && <Secondary rid={run.run_id} gt={out.gt} />}

      <More title="Test organisation reference data" sub="Synthetic, versioned policies, registry and quotas the COPs read">
        <Enterprise e={ent} />
      </More>

      {run && (
        <More title="Technical details" sub="Run record and stage reports">
          <div className="text-xs" style={{ color: C.body }}>
            <div>Run {run.run_id} · session {run.session_id || "—"} · organisation {run.tenant_id || "—"}</div>
            <div>Execution {show(run.execution)} · mode {run.run_kind} · replay variant {run.variant}</div>
            <div>Task definition: {run.scenario_id} ({(scen.find((s) => s.key === run.scenario) || {}).name || "—"})</div>
          </div>
          <Table cols={[["k", "Stage"], ["state", "State"], ["started_at", "Started"], ["finished_at", "Finished"],
                        ["detail", "Reported", (r) => <span className="text-xs break-all">{r.detail ? JSON.stringify(r.detail) : ""}</span>]]}
                 rows={Object.entries(run.stages || {}).map(([k, v]) => ({ k, ...v }))} />
          <div className="mt-3 text-xs" style={{ color: C.body }}>Replay variant for new runs:{" "}
            <select className="text-xs" value={variant} onChange={(e) => setVariant(e.target.value)}>
              <option value="ground_truth_edit">full task (default)</option>
              <option value="as_planned">planned actions only</option>
            </select></div>
        </More>)}
    </div>
  );
}

function Secondary({ rid, gt }) {
  const [cov, setCov] = useState(null);
  return (
    <>
      <More title="Question coverage" sub="Every behavioural question of the 18 COPs, and whether this run's evidence was sufficient to answer it">
        <CoverageLoader rid={rid} cov={cov} setCov={setCov} />
      </More>
      {gt && (
        <More title="Validation against known facts" sub="Facts about this task that a correct COP output must not contradict">
          <Table cols={[["id", "Check"], ["cop", "COP", (r) => copName(r.cop)], ["fact_text", "Fact"], ["actual", "COP output"],
                        ["result", "Result", (r) => <Pill v={r.result} tone={r.result === "CONSISTENT" ? C.good : C.danger} />]]}
                 rows={gt.governance || []} />
        </More>)}
    </>
  );
}

function CoverageLoader({ rid, cov, setCov }) {
  useEffect(() => { if (!cov) get(`/api/runs/${rid}/coverage`).then((r) => r.status === 200 && setCov(r.body)).catch(() => {}); }, [rid, cov, setCov]);
  if (!cov) return <p className="text-sm" style={{ color: C.mute }}>Loading…</p>;
  const rows = [];
  Object.entries(cov.cops).forEach(([cop, v]) => Object.entries(v.questions).forEach(([q, x]) =>
    rows.push({ cop, q, ...x, why: x.reasons.map((r) => `${r.reason_code}: ${r.subject}`).slice(0, 3).join("; ")
      || (x.status === "INCONCLUSIVE" ? (x.stated[0] || "").split(": ").slice(1).join(": ").slice(0, 160) : "") })));
  const inc = rows.filter((r) => r.status === "INCONCLUSIVE").length;
  return (
    <>
      <p className="text-xs mb-2" style={{ color: C.mute }}>{rows.length} questions: {rows.length - inc} answered with sufficient evidence, {inc} inconclusive.</p>
      <Table cols={[["cop", "COP", (r) => copName(r.cop)], ["q", "Question"], ["answer", "Answer"], ["sufficiency", "Evidence"],
                    ["status", "Status", (r) => <Pill v={r.status} />], ["why", "Reason"]]} rows={rows} />
    </>
  );
}

function Enterprise({ e }) {
  if (!e) return <p className="text-sm" style={{ color: C.mute }}>Loading…</p>;
  const h = e.history;
  return (
    <>
      <p className="text-xs mb-2" style={{ color: C.body }}>
        Organisation {e.tenant_id}, reference version {e.version} (digest {String(e.digest || "").slice(0, 12)}). All data is synthetic.
        {h && Array.isArray(h.sessions) ? ` History: ${h.sessions.length} earlier sessions.`
          : h && h.history_version ? ` History ${h.history_version}: ${h.stored ? "stored" : "prepared on the first run"}.` : ""}
      </p>
      <Table cols={[["artifact", "Reference set"], ["synthetic", "Synthetic", (r) => (r.synthetic ? "yes" : "from runs")],
                    ["version", "Version"], ["approved_by", "Approved by"],
                    ["consumers", "Read by", (r) => (r.consumers || []).map(copName).join(", ")]]} rows={e.references || []} />
      {(e.unexpressed_policies || []).length > 0 && (
        <p className="text-xs mt-2" style={{ color: C.mute }}>Not expressible as policy rules: {e.unexpressed_policies.map((p) => `${p.policy_id} (${p.why})`).join("; ")}</p>)}
    </>
  );
}
