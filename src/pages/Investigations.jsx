import { useEffect, useState } from "react";
import { C } from "../theme";
import { PageHead, Card, Table, Pill, Unavailable, More, SessionPicker, Link } from "../components/ui";
import { get, href, COPS, copName, copOrder, metricName, modelText, show, short, verifierText, verification, words } from "../lib/signal";
import CopsDecisions from "./CopsDecisions";
import { LifecycleFlow, VerificationDetail, EvidenceList, ActionLine, ActionCounts, ActionTimeline } from "../components/ActionLifecycle";
import { lifecycleView, summaryRow, campaigns } from "../lib/actionLifecycle";

const jump = (id) => { const el = document.getElementById(`cop-${id}`); if (el) { el.scrollIntoView({ behavior: "smooth", block: "start" }); el.dataset.flash = "1"; } };

function Evidence({ nodes }) {
  if (!nodes || !nodes.length) return <p className="text-sm" style={{ color: C.mute }}>This decision cites no evidence references.</p>;
  return (
    <ul className="text-sm flex flex-col gap-2">
      {nodes.map((p) => (
        <li key={p.ref} className="rounded p-2" style={{ border: `1px solid ${C.rule}` }}>
          {p.kind === "metric" ? <>Metric <b>{metricName(p.ref.split(":")[1])}</b>{p.resolved ? <> = {show(p.value)} <Pill v={p.state} /></> : null}</>
            : p.kind === "finding" ? <>Decision of <b>{copName(p.cop)}</b>{p.resolved ? <>: {p.label} {p.this_run ? "(this session)" : "(an earlier session of the organisation)"}</> : null}</>
            : p.kind === "tool" ? <>Governance tool call{p.resolved ? <>: <b>{p.tool_call.tool}</b> {p.tool_call.status}</> : null}</>
            : <>{p.ref}</>}
          {p.resolved === false && <span style={{ color: C.danger }}> not resolved ({p.reason || "missing"})</span>}
          {p.note && <div className="text-xs" style={{ color: C.mute }}>{p.note}</div>}
          {(p.observables || []).map((o) => (
            <div key={o.observable_id} className="text-xs pl-4" style={{ color: C.body }}>
              ← observable {o.observable_type || short(o.observable_id)} ← raw {(o.raw_refs || []).join(", ")}</div>))}
          <div className="text-xs" style={{ color: C.mute }}>{p.ref}</div>
        </li>))}
    </ul>
  );
}

function Pending({ d, rid }) {
  const v = lifecycleView(d);
  return (
    <Card title={`${copName(v.cop)}: ${v.finding.label || "—"}`} sub="The run stopped at this COP's approval request. No decision is stored for it yet.">
      <LifecycleFlow v={v} rid={rid} />
      <p className="text-xs mt-3" style={{ color: C.mute }}>Source: {d.source}</p>
    </Card>);
}

function Detail({ d, consumers, rid }) {
  if (!d) return null;
  if (!d.decision && d.pending_approval) return <Pending d={d} rid={rid} />;
  const dec = d.decision;
  const v = lifecycleView(d);
  const qs = d.questions ? Object.entries(d.questions).map(([id, q]) => ({ id, ...q })) : [];
  return (
    <Card title={`${copName(dec.cop)}: ${dec.interpretation}`} sub={(COPS[dec.cop] || {}).question}
          right={<Link to={href("explorer", { run: rid })}>Session events</Link>}>
      <div className="flex flex-wrap gap-2 mb-3 text-xs items-center" style={{ color: C.body }}>
        <Pill v={dec.decision_status} /> <span>severity {show(dec.severity)}</span>
        <span>· {verification({ ...dec, verifier_summary: Object.fromEntries((dec.verifier_results || []).map((v) => [v.result, 1])) })}</span><span>· {modelText(d.model)}</span>
        <span>· decision {short(dec.decision_id)}</span>
        <span>· final action</span><ActionLine row={v} />
      </div>
      {dec.rationale && <p className="text-sm mb-3" style={{ color: C.ink }}>{dec.rationale}</p>}

      <div className="text-sm font-medium mt-2 mb-1">Finding → Verification → Action → Outcome</div>
      <LifecycleFlow v={v} onJump={jump} rid={rid} />

      <div className="text-sm font-medium mt-4 mb-1">Behavioural questions</div>
      <Table cols={[["id", "Id"], ["question", "Question"], ["answer", "Answer", (q) => show(q.answer)],
                    ["sufficiency", "Evidence", (q) => <Pill v={q.sufficiency} tone={q.sufficiency === "SUFFICIENT" ? C.good : C.warn} />]]}
             rows={qs} empty="No question answers recorded for this COP." />
      <p className="text-xs mt-1" style={{ color: C.mute }}>Evidence sufficiency describes the finding's inputs. It is not an action.</p>

      <div className="text-sm font-medium mt-4 mb-1">Independent verification and authority checks</div>
      <VerificationDetail v={v} />

      <div id="cop-evidence" className="text-sm font-medium mt-4 mb-1">Evidence chain</div>
      <EvidenceList v={v} />
      <div className="mt-2"><Evidence nodes={d.provenance} /></div>

      <div className="text-sm font-medium mt-4 mb-1">Influence</div>
      <div className="text-sm" style={{ color: C.body }}>
        <div>Uses: {(d.upstream_used || []).length ? d.upstream_used.map((u) => `${copName(u.cop)} (${u.label}, as ${u.counted_as})`).join("; ") : "no other COP's decision"}</div>
        <div>Read by: {consumers && consumers.length ? consumers.map((c) => `${copName(c.consumer)} (as ${words(c.consumed_as)})`).join("; ") : "no other COP in this session"}</div>
        <div>Memory: {!d.memory_write ? "nothing written" : d.memory_write.written === false
          ? `not written (${d.memory_write.reason || "no reason recorded"})`
          : `written${d.memory_write.record_type ? `: ${words(d.memory_write.record_type)}` : ""}`}</div>
      </div>
    </Card>
  );
}

// Campaign-level action view: every completed run's COP actions, grouped by the campaign the run's trace names.
function CampaignActions({ params, go }) {
  const [runs, setRuns] = useState(null);
  useEffect(() => {
    get("/api/actions").then((r) => setRuns(r.status === 200 && Array.isArray(r.body) ? r.body : [])).catch(() => setRuns([]));
  }, []);
  if (!runs) return <p className="text-sm" style={{ color: C.mute }}>Loading…</p>;
  if (!runs.length) return <p className="text-sm" style={{ color: C.mute }}>No completed run has stored COP actions yet.</p>;
  const cs = campaigns(runs);
  const sel = cs.find((c) => c.id === params.campaign) || cs[0];
  const rows = sel.runs.flatMap((r) => r.cops.map(summaryRow));
  return (
    <div data-testid="campaign-actions">
      <label className="text-sm flex items-center gap-2 mb-3" style={{ color: C.body }}>Campaign
        <select data-testid="campaign-select" className="text-sm rounded px-2 py-1" style={{ border: `1px solid ${C.rule}`, background: C.panel, color: C.ink }}
                value={sel.id} onChange={(e) => go("investigations", { ...params, campaign: e.target.value })}>
          {cs.map((c) => <option key={c.id} value={c.id}>{c.name} ({c.runs.length} run{c.runs.length === 1 ? "" : "s"})</option>)}
        </select>
      </label>
      <ActionCounts rows={rows} />
      <div className="text-sm font-medium mt-4 mb-1">Action timeline</div>
      <p className="text-xs mb-1" style={{ color: C.mute }}>One row per run, oldest first; one cell per COP in evaluation order showing its final action. Click a cell for its investigation.</p>
      <ActionTimeline runs={sel.runs} />
    </div>);
}

export default function Investigations({ sig, params, go }) {
  const { rec, task } = sig;
  const done = rec.runs.filter((r) => r.status === "COMPLETED");
  const rid = params.run || (done[0] && done[0].run_id);
  const cop = params.cop;
  const [cops, setCops] = useState(null);
  const [flow, setFlow] = useState([]);
  const [d, setD] = useState(null);
  const [mem, setMem] = useState(null);

  useEffect(() => {
    if (!rid) return;
    let dead = false;
    setCops(null); setFlow([]); setMem(null);
    get(`/api/runs/${rid}/cops`).then((r) => !dead && setCops(r.status === 200 ? r.body : [])).catch(() => !dead && setCops([]));
    get(`/api/runs/${rid}/trace`).then((r) => !dead && r.status === 200 && setFlow(r.body.runtime.consumption || [])).catch(() => {});
    return () => { dead = true; };
  }, [rid]);
  useEffect(() => {
    if (!rid || !cop) { setD(null); return; }
    let dead = false;
    setD(null);
    get(`/api/runs/${rid}/cops/${cop}`).then((r) => !dead && r.status === 200 && setD(r.body)).catch(() => {});
    return () => { dead = true; };
  }, [rid, cop]);
  const run = rec.runs.find((r) => r.run_id === rid);
  const sorted = (cops || []).slice().sort((a, b) => copOrder(a.cop) - copOrder(b.cop));

  return (
    <div className="flex flex-col gap-5">
      <PageHead title="Investigations"
                sub="What each COP concluded about a session, why, on what evidence, whether the independent verifier accepted it, and which other decisions it shaped.">
        <SessionPicker runs={done} value={rid} tasks={task} onChange={(v) => go("investigations", { run: v })} />
      </PageHead>

      {rec.state === "unavailable" ? <Unavailable title="The run service is not reachable.">{rec.error}</Unavailable>
        : !rid ? <Unavailable title="No completed sessions yet.">Start one from <Link to={href("sandbox")}>Sandbox</Link>.</Unavailable> : (
        <div className="grid gap-4" style={{ gridTemplateColumns: "minmax(0, 1.1fr) minmax(0, 1fr)" }}>
          <Card title={`COP decisions${cops ? ` (${cops.length})` : ""}`}
                sub={run ? `${task(run)} · session ${short(run.session_id)}` : ""}>
            {!cops ? <p className="text-sm" style={{ color: C.mute }}>Loading…</p> : (
              <Table cols={[["cop", "COP", (r) => `${copOrder(r.cop)}. ${copName(r.cop)}`], ["label", "Finding"],
                            ["decision_status", "Outcome", (r) => <Pill v={r.decision_status} />],
                            ["verifier_summary", "Verifier checks", (r) => <span className="text-xs">{verifierText(r.verifier_summary)}</span>],
                            ["lifecycle", "Final action · lifecycle", (r) => <ActionLine row={summaryRow(r)} />]]}
                     rows={sorted} selected={(r) => r.cop === cop}
                     onRow={(r) => go("investigations", { run: rid, cop: r.cop })} />)}
          </Card>
          <div className="min-w-0">
            {cop ? (d ? <Detail d={d} rid={rid} consumers={flow.filter((f) => f.producer === cop)} />
                      : <p className="text-sm" style={{ color: C.mute }}>Loading decision…</p>)
              : <Unavailable title="Select a COP decision to see its questions, verification, evidence and influence." />}
          </div>
        </div>
      )}

      <More title="Actions across runs" sub="Final action and lifecycle stage of every COP decision, by campaign" open>
        <CampaignActions params={params} go={go} />
      </More>

      {rid && (
        <More title="Governance memory" sub="Records COPs keep and read across sessions">
          <MemoryView rid={rid} mem={mem} setMem={setMem} />
        </More>)}
      <More title="COP evaluation library" sub="Synthetic cases used to validate each COP's decision rules">
        <CopsDecisions />
      </More>
    </div>
  );
}

function MemoryView({ rid, mem, setMem }) {
  useEffect(() => {
    if (mem) return;
    get(`/api/runs/${rid}/memory`).then((r) => setMem(r.status === 200 ? r.body : { records: [], access_log: [] })).catch(() => {});
  }, [rid, mem, setMem]);
  if (!mem) return <p className="text-sm" style={{ color: C.mute }}>Loading…</p>;
  return (
    <>
      <p className="text-xs mb-2" style={{ color: C.mute }}>
        {mem.records.length} records, {mem.records.filter((r) => r.written_by_this_run).length} written in this session · {mem.access_log.length} reads logged</p>
      <Table cols={[["owner_cop", "COP", (r) => copName(r.owner_cop)], ["record_type", "Record"], ["validation_status", "Validation"],
                    ["written_by_this_run", "This session", (r) => (r.written_by_this_run ? "yes" : "earlier")], ["created_at", "Created"]]}
             rows={mem.records} />
    </>
  );
}
