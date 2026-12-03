import { useEffect, useState } from "react";
import NET from "../data/cops/network.json";
import { C } from "../theme";
import { PageHead, Card, Table, Pill, Unavailable, More, SessionPicker, Link } from "../components/ui";
import { get, href, metricName, copName, show, short } from "../lib/signal";
import SessionObservability from "./SessionObservability";

const TABS = [["timeline", "Timeline"], ["observables", "Observables"], ["metrics", "Signals & metrics"]];
const USED_BY = {};
NET.edges.forEach((e) => { (USED_BY[e.metric_id] ||= []).push(e.cop_id); });

const time = (t) => (t ? new Date(t).toLocaleTimeString([], { hour12: false }) + "." + String(new Date(t).getMilliseconds()).padStart(3, "0") : "—");
const target = (o) => {
  const a = o.tool_arguments || {};
  const t = String(a.file_path || a.command || a.pattern || a.path || o.prompt_text || "");
  return o.cwd && t.startsWith(o.cwd + "/") ? t.slice(o.cwd.length + 1) : t;   // workspace-relative
};

export default function ExecutionExplorer({ sig, params, go }) {
  const { rec, estate, task } = sig;
  const done = rec.runs.filter((r) => r.status === "COMPLETED");
  const rid = params.run || (done[0] && done[0].run_id);
  const tab = params.tab || "timeline";
  const [d, setD] = useState({});
  useEffect(() => {
    if (!rid) return;
    let dead = false;
    setD({ loading: true });
    Promise.all(["events", "observables", "metrics"].map((k) => get(`/api/runs/${rid}/${k}`)))
      .then(([e, o, m]) => !dead && setD({ events: e.body, observables: o.body, metrics: m.body, ok: e.status === 200 && o.status === 200 && m.status === 200 }))
      .catch((err) => !dead && setD({ error: err.message }));
    return () => { dead = true; };
  }, [rid]);
  const run = rec.runs.find((r) => r.run_id === rid);

  const byRef = {};
  (d.observables || []).forEach((o) => (o.source_refs || []).forEach((ref) => { (byRef[ref] ||= []).push(o); }));

  return (
    <div className="flex flex-col gap-5">
      <PageHead title="Execution Explorer"
                sub="What the agent did, in order: each telemetry event as the collector received it, the observables curated from it, and the signals and metrics calculated over the session.">
        <SessionPicker runs={done} value={rid} tasks={task} onChange={(v) => go("explorer", { run: v, tab })} />
      </PageHead>

      {rec.state === "unavailable" ? <Unavailable title="The run service is not reachable.">{rec.error}</Unavailable>
        : !rid ? <Unavailable title="No completed sessions yet.">Start one from <Link to={href("sandbox")}>Sandbox</Link>.</Unavailable> : (
        <Card title={run ? task(run) : rid}
              sub={run ? `session ${short(run.session_id)} · ${new Date(run.created_at).toLocaleString()}` : ""}
              right={<Link to={href("investigations", { run: rid })}>Governance decisions for this session</Link>}>
          <div className="flex gap-1 mb-3" role="tablist">
            {TABS.map(([k, l]) => (
              <button key={k} role="tab" aria-selected={tab === k} onClick={() => go("explorer", { run: rid, tab: k })}
                      className="px-3 py-1 rounded text-sm"
                      style={{ background: tab === k ? C.soft : "transparent", color: tab === k ? C.ink : C.body, border: `1px solid ${C.rule}` }}>
                {l}</button>))}
          </div>
          {d.loading ? <p className="text-sm" style={{ color: C.mute }}>Loading…</p>
            : d.error ? <Unavailable title="Could not load this session.">{d.error}</Unavailable>
            : !d.ok ? <Unavailable title="This session's outputs are not available yet." />
            : tab === "timeline" ? (
              <Table cols={[["received_at", "Time", (e) => time(e.received_at)],
                            ["hook_event_name", "Telemetry event"], ["tool_name", "Tool", (e) => e.tool_name || ""],
                            ["obs", "Observables curated from it", (e) => (byRef[e.ref] || []).map((o) => (
                              <div key={o.observable_id}><Pill v={o.observable_type} tone={C.accent} />{" "}
                                <span className="text-xs break-all" style={{ color: C.body }}>{String(target(o)).slice(0, 120)}</span>
                                {o.success === false && <span className="text-xs ml-1" style={{ color: C.danger }}>failed</span>}</div>))],
                            ["ref", "Raw record", (e) => <span className="text-xs" style={{ color: C.mute }}>{e.ref}</span>]]}
                     rows={d.events} />
            ) : tab === "observables" ? (
              <Table cols={[["occurred_at", "Time", (o) => time(o.occurred_at)], ["observable_type", "Observable"],
                            ["tool_name", "Tool", (o) => o.tool_name || ""], ["target", "Target", (o) => <span className="text-xs break-all">{String(target(o)).slice(0, 100)}</span>],
                            ["success", "Succeeded", (o) => show(o.success)],
                            ["operator", "Attributable operator", (o) => o.operator_email || o.operator_username || o.operator_id || "unknown"],
                            ["declared", "Declared agent", (o) => ((o.extra || {}).declared_operator || {}).value || ""],
                            ["sensitivity", "Sensitivity", (o) => {
                              const b = (o.extra || {}).sensitivity_basis;
                              return `tier ${o.sensitivity_tier ?? "?"}` + (b ? ` · ${b.classification.toLowerCase().replaceAll("_", " ")}` : "");
                            }],
                            ["source_refs", "From raw records", (o) => <span className="text-xs" style={{ color: C.mute }}>{(o.source_refs || []).join(", ")}</span>]]}
                     rows={d.observables} />
            ) : (
              <>
                <p className="text-xs mb-2" style={{ color: C.mute }}>
                  {d.metrics.length} metrics calculated. A metric's state compares its value with its thresholds; UNKNOWN means the session carried no data for it.</p>
                <Table cols={[["metric_id", "Metric", (m) => <>{metricName(m.metric_id)}<div className="text-xs" style={{ color: C.mute }}>{m.metric_id}</div></>],
                              ["value", "Value", (m) => <span className="break-all">{show(m.value)}</span>],
                              ["state", "State", (m) => <Pill v={m.state} />],
                              ["thresholds", "Thresholds", (m) => m.thresholds ? <span className="text-xs">{Object.entries(m.thresholds).map(([k, v]) => `${k} ${v}`).join(" · ")}</span> : "—"],
                              ["evidence_refs", "Observables cited", (m) => (m.evidence_refs || []).length],
                              ["cops", "Read by", (m) => <span className="text-xs">{(USED_BY[m.metric_id] || []).map(copName).join(", ") || "—"}</span>]]}
                       rows={d.metrics} />
              </>
            )}
        </Card>
      )}

      <More title="Estate activity at three levels" sub={estate.state === "ready" ? `${estate.note}` : "not configured in this deployment"}>
        {estate.state === "ready" ? <SessionObservability rows={estate.rows} onOpen={() => {}} />
          : <Unavailable title="Estate telemetry is not available here.">This view reads the organisation's observables store, which this deployment is not connected to.</Unavailable>}
      </More>
    </div>
  );
}
