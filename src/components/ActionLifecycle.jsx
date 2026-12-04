// COP action lifecycle: Finding -> Verification -> Action -> Outcome, read from the stored decision
// (src/lib/actionLifecycle.js). Presentation only; reuses the dashboard's existing Pill/Table styling.
import { C } from "../theme";
import { Pill, Table } from "./ui";
import { copName, copOrder, href, metricName, short, words } from "../lib/signal";
import { STAGES, STAGE_ORDER, ACTIONS, GROUPS, counts, summaryRow } from "../lib/actionLifecycle";

const TONE = { mute: C.mute, warn: C.warn, danger: C.danger, accent: C.accent, body: C.body, good: C.good };
const RTONE = { PASS: C.good, WARN: C.warn, FAIL: C.danger, NOT_RUN: C.mute };

export function StagePill({ stage }) {
  if (!stage) return <span className="text-xs" style={{ color: C.mute }}>not recorded</span>;
  const s = STAGES[stage];
  return <span title={s.help} data-stage={stage}><Pill v={s.name} tone={TONE[s.tone]} /></span>;
}

export function ActionName({ a, typed }) {
  if (!a) return <span style={{ color: C.mute }}>—</span>;
  return (
    <span className="whitespace-nowrap" data-action={a}>
      <b style={{ fontWeight: 600 }}>{a}</b>
      {typed && typed !== a && <span className="text-xs" style={{ color: C.mute }}> ({typed})</span>}
    </span>);
}

// One line for a summary row: requested -> final, with the stage.
export function ActionLine({ row }) {
  const r = row.evidence ? summaryRow(row) : row;
  if (!r.stage) return <span className="text-xs" style={{ color: C.mute }}>no lifecycle stored</span>;
  const changed = r.requested && r.final !== r.requested;
  return (
    <span className="flex flex-col items-start gap-1" data-cop={r.cop} data-line-stage={r.stage || ""}>
      <span className="text-xs whitespace-nowrap" title="final action, after verification, authority and approval">
        {changed && <><span style={{ color: C.mute, textDecoration: "line-through" }}>{r.requested}</span> → </>}
        <ActionName a={r.final} />
      </span>
      <StagePill stage={r.stage} />
      {r.persisted === false && <span className="text-xs" style={{ color: C.warn }}>not stored as a decision</span>}
    </span>);
}

const Step = ({ n, title, children, id }) => (
  <div id={id} className="rounded p-3 min-w-0" style={{ border: `1px solid ${C.rule}`, background: C.panel }}>
    <div className="text-xs mb-1" style={{ color: C.mute }}>{n}</div>
    <div className="text-sm font-medium mb-1" style={{ color: C.ink }} data-testid="step-title">{title}</div>
    <div className="text-sm flex flex-col gap-1" style={{ color: C.body }}>{children}</div>
  </div>);
const Row = ({ k, children }) => (
  <div><span className="text-xs" style={{ color: C.mute }}>{k}: </span>{children}</div>);
const Jump = ({ to, onJump, children }) => (
  <button type="button" onClick={() => onJump && onJump(to)} className="text-xs underline text-left" style={{ color: C.accent }}
          data-jump={to}>{children}</button>);

// The Finding -> Verification -> Action -> Outcome sequence for one COP (items 1-8 of the lifecycle view).
export function LifecycleFlow({ v, onJump, rid }) {
  if (!v) return null;
  const ver = v.verification, ev = v.evidence, au = v.authority, fin = v.final, out = v.outcome;
  return (
    <div data-testid="lifecycle-flow" className="flex flex-col gap-2">
      <div className="grid gap-2" style={{ gridTemplateColumns: "repeat(auto-fit, minmax(210px, 1fr))" }}>
        <Step n="1 · 2" title="Finding and evidence">
          <Row k="Finding">{v.finding.label || "—"} <Pill v={v.finding.status} /></Row>
          {v.finding.support && <Row k="Verification support">{words(v.finding.support)}</Row>}
          <Row k="Evidence">{ev.metrics.length} metric, {ev.tools.length} tool, {ev.upstream.length} upstream claim{ev.claims.length === 1 ? "" : "s"}
            {ev.missing.length ? `, ${ev.missing.length} missing` : ""}</Row>
          {ev.upstream.length > 0 && <Row k="Upstream">{ev.upstream.map((u, i) => (
            <span key={i}>{i ? ", " : ""}{rid ? <a className="underline" href={href("investigations", { run: rid, cop: u.upstream_cop })}>{copName(u.upstream_cop)}</a> : copName(u.upstream_cop)} ({u.upstream_label})</span>))}</Row>}
          <Jump to="evidence" onJump={onJump}>Supporting evidence</Jump>
        </Step>
        <Step n="3" title="Verification">
          <Row k="Result">{ver.result ? <Pill v={ver.result} tone={RTONE[ver.result]} /> : "—"}
            <span className="text-xs"> {Object.entries(ver.tally).filter(([, c]) => c).map(([k, c]) => `${c} ${words(k)}`).join(", ")}</span></Row>
          {ver.finding.filter((x) => x.result === "FAIL" || x.result === "WARN").slice(0, 3).map((x) => (
            <div key={x.check_id + x.reason_code} className="text-xs">{x.check_id} {x.result}: {words(x.reason_code)}</div>))}
          {!v.persisted && <div className="text-xs">Verifier results are not stored for a COP that stopped at an approval request; the request records the finding as {ver.verified ? "verified" : "not verified"}.</div>}
          {ver.rejected_candidate && <Row k="Rejected candidate">{ver.rejected_candidate.label}{ver.rejected_candidate.action ? ` (proposed ${ver.rejected_candidate.action})` : ""}</Row>}
          {ver.rejected_claims.length > 0 && <Row k="Rejected claims">{ver.rejected_claims.length}</Row>}
          <Jump to="verification" onJump={onJump}>Verifier results</Jump>
        </Step>
        <Step n="4 · 5 · 6" title="Action">
          <Row k="Proposed"><ActionName a={v.proposed.action} typed={v.proposed.typed} />
            {v.proposed.candidate && v.proposed.candidate !== v.proposed.action && <span className="text-xs"> (candidate {v.proposed.candidate})</span>}</Row>
          <Row k="Authority"><span data-testid="authority">{words(au.decision) || "not recorded"}</span></Row>
          <div className="text-xs">{au.text}</div>
          <Row k="Final"><span data-testid="final-action"><ActionName a={fin.action} typed={fin.typed} /></span>{fin.note && <span className="text-xs"> · {fin.note}</span>}</Row>
          {fin.group && <div className="text-xs" style={{ color: C.mute }}>group: {GROUPS[fin.group]}</div>}
          <Jump to="verification" onJump={onJump}>Authority checks</Jump>
        </Step>
        <Step n="7 · 8" title="Lifecycle and outcome">
          <div data-testid="flow-stage" data-value={v.stage || ""}><StagePill stage={v.stage} /></div>
          <div data-testid="outcome-text">{out.text}</div>
          {out.intervention_note && <div className="text-xs" style={{ color: C.danger }} data-testid="intervention-note">{out.intervention_note}</div>}
          <Row k="External effect">{out.external_effect ? "yes, confirmed by the gateway" : "none"}</Row>
          {out.target && <Row k="Target"><span className="text-xs" title={out.target}>{short(out.target)}</span></Row>}
          {out.execution && out.execution.gateway_action_id && <Row k="Receipt"><span className="text-xs">gateway action {short(out.execution.gateway_action_id)}</span></Row>}
          {out.failure && <Row k="Failure">{out.failure}</Row>}
        </Step>
      </div>
      {v.handoff && (
        <div data-testid="handoff" className="text-sm rounded p-2" style={{ border: `1px solid ${C.rule}`, color: C.body }}>
          Handoff to <b>{copName(v.handoff.receiver)}</b>: referral {short(v.handoff.referral_id)} {v.handoff.referral_status ? `(${words(v.handoff.referral_status)})` : ""}.
          {" "}{v.handoff.handoff_recorded
            ? `Recorded: ${copName(v.handoff.receiver)} consumed this COP's finding in this run.`
            : `Not delivered: no decision of ${copName(v.handoff.receiver)} in this run consumed it${v.handoff.receipt_note ? ` (${v.handoff.receipt_note})` : ""}.`}
        </div>)}
      {v.human_task && <div className="text-xs" style={{ color: C.body }}>Human task recorded: {v.human_task.question} {v.mode === "dry_run" ? "(dry-run record only; nobody was notified)" : ""}</div>}
      {v.gaps.map((g) => <div key={g} className="text-xs" style={{ color: C.warn }} data-testid="gap">Recording gap: {g}</div>)}
    </div>);
}

// Detailed verifier and authority tables with stable anchors that the flow's links jump to.
export function VerificationDetail({ v }) {
  const ver = v.verification;
  return (
    <div id="cop-verification">
      <Table cols={[["check_id", "Check"], ["about", "About", (x) => x.about === "action" ? "action" : "finding"],
                    ["result", "Result", (x) => <Pill v={x.result} tone={RTONE[x.result]} />],
                    ["reason_code", "Reason", (x) => words(x.reason_code)],
                    ["detail", "Detail", (x) => <span className="text-xs">{x.detail || ""}{x.failures.length ? ` · ${x.failures.length} rejected claim${x.failures.length === 1 ? "" : "s"}` : ""}</span>]]}
             rows={[...ver.finding, ...ver.action]} />
      {ver.rejected_claims.length > 0 && (
        <ul className="text-xs mt-2" style={{ color: C.danger }}>
          {ver.rejected_claims.map((c, i) => <li key={i}>{c.check_id}: {c.statement || c.claim || ""} {c.message ? `— ${c.message}` : ""}</li>)}
        </ul>)}
      {ver.rejected_candidate && <p className="text-xs mt-2" style={{ color: C.body }}>Rejected candidate {ver.rejected_candidate.label}
        {ver.rejected_candidate.action ? `, proposing ${ver.rejected_candidate.action}` : ""}: {ver.rejected_candidate.reason || "no reason recorded"}. It was not published and its action was not carried forward.</p>}
    </div>);
}

export function EvidenceList({ v }) {
  const ev = v.evidence;
  return (
    <ul id="cop-evidence-claims" className="text-sm flex flex-col gap-1">
      {ev.claims.map((c, i) => (
        <li key={i} style={{ color: C.body }}>
          <span className="text-xs" style={{ color: C.mute }}>{c.kind} · </span>
          {c.kind === "metric" ? <>{metricName(c.metric_id)} {c.state ? `(${c.state})` : ""} {c.value != null ? `= ${c.value}` : ""}</>
            : c.kind === "tool" ? <>{c.tool || "tool call"} {c.tool_status ? `(${c.tool_status})` : ""}: {c.statement}</>
            : c.kind === "upstream" ? <>{copName(c.upstream_cop)} concluded {c.upstream_label}</>
            : c.statement}
        </li>))}
      {!ev.claims.length && <li style={{ color: C.mute }}>The finding cites no claims.</li>}
      {ev.missing.map((m, i) => <li key={"m" + i} className="text-xs" style={{ color: C.warn }}>missing: {typeof m === "string" ? m : m.item || m.artifact || JSON.stringify(m)}</li>)}
    </ul>);
}

// Counts by final action and stage, for one run or many.
export function ActionCounts({ rows, testid = "action-counts" }) {
  const c = counts(rows);
  const stages = STAGE_ORDER.filter((s) => c.byStage[s]);
  const acts = ACTIONS.filter((a) => c.byAction[a]);
  return (
    <div data-testid={testid}>
      <div className="flex flex-wrap gap-2 mb-2">
        {STAGE_ORDER.map((s) => (
          <span key={s} className="text-xs flex items-center gap-1" data-count-stage={s}>
            <StagePill stage={s} /> <b>{c.byStage[s]}</b></span>))}
      </div>
      {acts.length > 0 && (
        <div className="overflow-x-auto">
          <table className="text-xs" style={{ borderCollapse: "collapse" }}>
            <thead><tr><th className="text-left pr-3 font-normal" style={{ color: C.mute }}>Final action</th>
              {stages.map((s) => <th key={s} className="text-left pr-3 font-normal" style={{ color: C.mute }}>{STAGES[s].name}</th>)}
              <th className="text-left pr-3 font-normal" style={{ color: C.mute }}>Total</th></tr></thead>
            <tbody>{acts.map((a) => (
              <tr key={a} data-count-action={a}><td className="pr-3 py-0.5"><ActionName a={a} /></td>
                {stages.map((s) => <td key={s} className="pr-3" style={{ color: C.ink }}>{(c.matrix[a] || {})[s] || ""}</td>)}
                <td className="pr-3" style={{ color: C.ink }}>{c.byAction[a]}</td></tr>))}</tbody>
          </table>
        </div>)}
      <p className="text-xs mt-1" style={{ color: C.mute }}>{c.total} COP decisions{c.unrecorded ? `, ${c.unrecorded} without a stored lifecycle` : ""}. NONE counts as an explicit outcome.</p>
    </div>);
}

const CELL = { mute: C.ground, warn: "#F6E7D2", danger: "#F3DADA", accent: C.soft, body: "#EEF1F4", good: "#DDEBE3" };
// Campaign timeline: one row per run (oldest first), one cell per COP in evaluation order, showing the final
// action and coloured by lifecycle stage. A cell links to that COP's investigation.
export function ActionTimeline({ runs, cops }) {
  const order = cops || [...new Set(runs.flatMap((r) => r.cops.map((c) => c.cop)))].sort((a, b) => copOrder(a) - copOrder(b));
  return (
    <div className="overflow-x-auto" data-testid="action-timeline">
      <table className="text-xs" style={{ borderCollapse: "separate", borderSpacing: 2 }}>
        <thead><tr><th className="text-left font-normal pr-2" style={{ color: C.mute }}>Run</th>
          {order.map((c) => <th key={c} className="font-normal" title={copName(c)} style={{ color: C.mute, writingMode: "vertical-rl", transform: "rotate(180deg)", height: 120 }}>{copName(c)}</th>)}</tr></thead>
        <tbody>{runs.map((r) => {
          const by = Object.fromEntries(r.cops.map((c) => [c.cop, summaryRow(c)]));
          return (
            <tr key={r.run_id} data-run={r.run_id}>
              <td className="pr-2 whitespace-nowrap" style={{ color: C.body }} title={r.run_id}>
                {r.key ? <b>{r.key}</b> : null} {r.mode || r.variant || ""} <span style={{ color: C.mute }}>{r.run_id.slice(-8)}</span></td>
              {order.map((c) => {
                const x = by[c];
                if (!x) return <td key={c} style={{ background: "transparent" }} />;
                const s = x.stage ? STAGES[x.stage] : null;
                return (
                  <td key={c} data-cell-stage={x.stage || ""} title={`${copName(c)}: ${x.requested || "—"} → ${x.final || "—"} · ${s ? s.name : "not recorded"}`}
                      style={{ background: s ? CELL[s.tone] : C.ground, border: `1px solid ${s ? TONE[s.tone] : C.rule}`, minWidth: 54, padding: "2px 4px", textAlign: "center" }}>
                    <a href={href("investigations", { run: r.run_id, cop: c })} style={{ color: C.ink }}>{x.final === "NONE" ? "·" : x.final === "PASS_TO_COP" ? "→COP" : x.final || "?"}</a>
                  </td>);
              })}
            </tr>);
        })}</tbody>
      </table>
      <div className="flex flex-wrap gap-3 mt-2 text-xs" style={{ color: C.body }}>
        {STAGE_ORDER.map((s) => <span key={s} className="flex items-center gap-1">
          <span style={{ display: "inline-block", width: 12, height: 12, background: CELL[STAGES[s].tone], border: `1px solid ${TONE[STAGES[s].tone]}` }} />{STAGES[s].name}</span>)}
        <span>· = NONE · →COP = PASS_TO_COP</span>
      </div>
    </div>);
}
