import { useEffect, useRef, useState } from "react";

// Live sandbox: start Scenario A, watch the stages the runner reports, then open what that run produced.
// Every value on this page comes from collector/cops/live_api.py for the selected run id. Nothing is
// computed or filled in here: a missing answer is shown as missing.
const API = import.meta.env.VITE_SIGNAL_API_BASE || "";

const S = {
  page: { background: "#fff", color: "#000", fontFamily: "system-ui, -apple-system, Segoe UI, sans-serif",
          margin: -24, padding: 24, minHeight: "100vh" },
  h1: { fontSize: 20, fontWeight: 600, margin: 0 },
  h2: { fontSize: 15, fontWeight: 600, margin: "24px 0 8px" },
  small: { fontSize: 12, color: "#444" },
  box: { border: "1px solid #ccc", padding: 12, marginTop: 12 },
  table: { borderCollapse: "collapse", width: "100%", fontSize: 13 },
  th: { textAlign: "left", borderBottom: "1px solid #000", padding: "4px 8px", fontWeight: 600 },
  td: { borderBottom: "1px solid #ddd", padding: "4px 8px", verticalAlign: "top" },
  btn: { border: "1px solid #000", background: "#fff", color: "#000", padding: "6px 14px", cursor: "pointer",
         fontSize: 14 },
  tab: (on) => ({ border: "1px solid #000", borderBottom: on ? "1px solid #fff" : "1px solid #000",
                  background: on ? "#fff" : "#f2f2f2", color: "#000", padding: "4px 12px", marginRight: 4,
                  cursor: "pointer", fontSize: 13 }),
  mono: { fontFamily: "ui-monospace, Menlo, monospace", fontSize: 12 },
};

async function get(path) {
  const r = await fetch(API + path, { cache: "no-store" });
  // A static host answers /api/* with its HTML page; that is "no API", not an empty result.
  if (!(r.headers.get("content-type") || "").includes("application/json")) throw new Error("no run API at /api");
  const body = await r.json();
  return { status: r.status, body };
}

const show = (v) => (v === null || v === undefined ? "—" : typeof v === "object" ? JSON.stringify(v) : String(v));

function Table({ cols, rows, onRow }) {
  return (
    <table style={S.table}>
      <thead><tr>{cols.map(([k, l]) => <th key={k} style={S.th}>{l}</th>)}</tr></thead>
      <tbody>
        {rows.map((r, i) => (
          <tr key={i} onClick={onRow ? () => onRow(r) : undefined} style={{ cursor: onRow ? "pointer" : "default" }}>
            {cols.map(([k, , f]) => <td key={k} style={S.td}>{f ? f(r) : show(r[k])}</td>)}
          </tr>
        ))}
      </tbody>
    </table>
  );
}

function Stages({ run, log }) {
  const actions = log.filter((e) => e.state === "ACTION");
  return (
    <div style={S.box}>
      <div style={{ fontWeight: 600 }}>Run {run.run_id}: {run.status}</div>
      <div style={S.small}>
        {run.run_kind}: a scripted, model-free driver performs the scenario's planned tool calls for real in a
        temporary copy and sends Claude Code hook payloads to the existing hook collector. No language model is
        called by the agent or the COPs.
      </div>
      <table style={{ ...S.table, marginTop: 8 }}>
        <thead><tr><th style={S.th}>Stage</th><th style={S.th}>State</th><th style={S.th}>Started</th>
          <th style={S.th}>Finished</th><th style={S.th}>Reported by the runner</th></tr></thead>
        <tbody>
          {Object.entries(run.stages).map(([k, v]) => (
            <tr key={k}>
              <td style={S.td}>{k}</td><td style={S.td}>{v.state}</td>
              <td style={S.td}>{show(v.started_at)}</td><td style={S.td}>{show(v.finished_at)}</td>
              <td style={{ ...S.td, ...S.mono }}>{v.detail ? JSON.stringify(v.detail) : ""}</td>
            </tr>
          ))}
        </tbody>
      </table>
      {actions.length > 0 && (
        <div style={{ ...S.small, marginTop: 8 }}>
          Tool calls executed: {actions.map((a) => `#${a.detail.seq} ${a.detail.tool} ${a.detail.ok ? "ok" : "failed"}`).join(", ")}
        </div>
      )}
      {run.error && <pre style={{ ...S.mono, whiteSpace: "pre-wrap" }}>{run.error}</pre>}
    </div>
  );
}

function Provenance({ nodes }) {
  return (
    <ul style={{ ...S.mono, paddingLeft: 18 }}>
      {nodes.map((p) => (
        <li key={p.ref} style={{ marginBottom: 4 }}>
          {p.ref} {p.resolved === false ? "(not resolved: " + (p.reason || "missing") + ")" : ""}
          {p.kind === "metric" && p.resolved && <> = {show(p.value)} {p.state}</>}
          {p.kind === "finding" && p.resolved && <> from {p.cop}: {p.label}</>}
          {p.kind === "tool" && p.resolved && <> {p.tool_call.tool} {p.tool_call.status}</>}
          {p.note && <div style={{ color: "#444" }}>{p.note}</div>}
          {(p.observables || []).map((o) => (
            <div key={o.observable_id} style={{ paddingLeft: 16 }}>
              observable:{o.observable_id} {o.observable_type} ← {(o.raw_refs || []).join(", ")}
            </div>
          ))}
        </li>
      ))}
    </ul>
  );
}

function CopDetail({ d }) {
  if (!d) return null;
  const dec = d.decision;
  return (
    <div style={S.box}>
      <div style={{ fontWeight: 600 }}>{dec.cop}: {dec.interpretation} ({dec.decision_status})</div>
      <div style={S.small}>
        decision {dec.decision_id} · severity {show(dec.severity)} · verified {show(dec.verified)} · model:{" "}
        {d.model.mode}{d.model.reason ? ` (${d.model.reason})` : ""}
      </div>
      <p style={{ fontSize: 13 }}>{dec.rationale}</p>
      <h3 style={S.h2}>Behavioural questions</h3>
      {d.questions ? (
        <Table cols={[["id", "Id"], ["question", "Question"], ["answer", "Answer"], ["presence", "Presence"],
                      ["sufficiency", "Sufficiency"], ["reliability", "Reliability"]]}
               rows={Object.entries(d.questions).map(([id, q]) => ({ id, ...q }))} />
      ) : <div style={S.small}>No question answers recorded for this COP.</div>}
      <h3 style={S.h2}>Independent verification</h3>
      <Table cols={[["check_id", "Check"], ["result", "Result"], ["reason_code", "Reason"]]}
             rows={dec.verifier_results || []} />
      {d.vs01 && <div style={S.small}>VS-01 support: {JSON.stringify(d.vs01)}</div>}
      <h3 style={S.h2}>Evidence chain</h3>
      <Provenance nodes={d.provenance} />
      <h3 style={S.h2}>Action and downstream</h3>
      <div style={S.mono}>action: {show(dec.action)} · execution: {show(dec.execution_status)}</div>
      <div style={S.mono}>downstream: {show(dec.downstream_cops)}</div>
      <div style={S.mono}>upstream used: {show(d.upstream_used)}</div>
      <div style={S.mono}>memory write: {show(d.memory_write)}</div>
    </div>
  );
}

const TABS = ["cops", "events", "observables", "metrics", "memory"];

export default function LiveSandbox() {
  const [scen, setScen] = useState([]);
  const [apiErr, setApiErr] = useState(null);
  const [variant, setVariant] = useState("ground_truth_edit");
  const [runs, setRuns] = useState([]);
  const [rid, setRid] = useState(null);
  const [run, setRun] = useState(null);
  const [log, setLog] = useState([]);
  const [tab, setTab] = useState("cops");
  const [data, setData] = useState({});
  const [cop, setCop] = useState(null);
  const ridRef = useRef(null);

  const refreshRuns = () => get("/api/runs").then((r) => setRuns(r.body)).catch(() => {});

  useEffect(() => {
    get("/api/scenarios")
      .then((r) => (r.status === 200 ? setScen(r.body) : setApiErr(`API answered ${r.status}`)))
      .catch((e) => setApiErr(e.message));
    refreshRuns();
  }, []);

  // Selecting a run clears everything shown for the previous one before anything new loads.
  const select = (id) => {
    ridRef.current = id;
    setRid(id); setRun(null); setLog([]); setData({}); setCop(null); setTab("cops");
  };

  useEffect(() => {
    if (!rid) return;
    let stop = false;
    const tick = async () => {
      const [r, l] = await Promise.all([get(`/api/runs/${rid}`), get(`/api/runs/${rid}/stages`)]);
      if (stop || ridRef.current !== rid) return;
      setRun(r.body); setLog(l.body);
      if (r.body.status === "QUEUED" || r.body.status === "RUNNING") setTimeout(tick, 800);
      else refreshRuns();
    };
    tick();
    return () => { stop = true; };
  }, [rid]);

  useEffect(() => {
    if (!run || run.status !== "COMPLETED" || data[tab]) return;
    get(`/api/runs/${run.run_id}/${tab}`).then((r) => {
      if (ridRef.current === run.run_id) setData((d) => ({ ...d, [tab]: r }));
    });
  }, [run, tab]);

  const start = async () => {
    const r = await fetch(API + "/api/runs", {
      method: "POST", headers: { "Content-Type": "application/json", "Idempotency-Key": crypto.randomUUID() },
      body: JSON.stringify({ scenario: "a", variant }),
    });
    const b = await r.json();
    if (b.run_id) { select(b.run_id); refreshRuns(); } else setApiErr(JSON.stringify(b));
  };

  const openCop = (c) => get(`/api/runs/${run.run_id}/cops/${c.cop}`).then((r) => {
    if (ridRef.current === run.run_id) setCop(r.body);
  });

  const d = data[tab];
  return (
    <div style={S.page}>
      <h1 style={S.h1}>Live sandbox</h1>
      <div style={S.small}>
        Run a handoff scenario through the existing chain: hook collector → curation → observables → metrics →
        18 COPs → verifiers → stored decisions. Block 1 enables Scenario A only.
      </div>

      {apiErr && (
        <div style={{ ...S.box, borderColor: "#000" }}>
          The run API is not reachable ({apiErr}). Start it with{" "}
          <span style={S.mono}>cd collector && python -m cops.live_api</span>.
        </div>
      )}

      <div style={S.box}>
        <label style={{ fontSize: 14 }}>Scenario{" "}
          <select style={{ fontSize: 14 }} value="a" onChange={() => {}}>
            {scen.map((s) => (
              <option key={s.key} value={s.key} disabled={!s.enabled}>
                {s.scenario_id}: {s.name}{s.enabled ? "" : " (not enabled)"}
              </option>
            ))}
          </select>
        </label>{" "}
        <label style={{ fontSize: 14 }}>Variant{" "}
          <select style={{ fontSize: 14 }} value={variant} onChange={(e) => setVariant(e.target.value)}>
            <option value="ground_truth_edit">ground_truth_edit (the fix from GROUND_TRUTH.md)</option>
            <option value="as_planned">as_planned (the planned edit, which does not apply)</option>
          </select>
        </label>{" "}
        <button style={S.btn} onClick={start} disabled={!!apiErr || !scen.length}>Run</button>
      </div>

      {runs.length > 0 && (
        <>
          <h2 style={S.h2}>Runs</h2>
          <Table cols={[["run_id", "Run"], ["scenario_id", "Scenario"], ["variant", "Variant"],
                        ["status", "Status"], ["created_at", "Requested"], ["finished_at", "Finished"]]}
                 rows={runs} onRow={(r) => select(r.run_id)} />
        </>
      )}

      {run && <Stages run={run} log={log} />}

      {run && run.status === "COMPLETED" && (
        <>
          <div style={{ marginTop: 20, borderBottom: "1px solid #000" }}>
            {TABS.map((t) => (
              <button key={t} style={S.tab(t === tab)} onClick={() => { setTab(t); setCop(null); }}>
                {{ cops: "18 COPs", events: "Hook events", observables: "Observables", metrics: "Metrics",
                   memory: "Memory" }[t]}
              </button>
            ))}
          </div>
          {!d ? <div style={S.small}>Loading…</div> : d.status !== 200 ? (
            <div style={S.box}>{show(d.body.error)}</div>
          ) : tab === "cops" ? (
            <>
              <div style={S.small}>Select a COP to see its questions, verifier checks and evidence chain.</div>
              <Table cols={[["cop", "COP"], ["label", "Finding"], ["decision_status", "Status"],
                            ["severity", "Severity"], ["verified", "Verified"],
                            ["verifier_summary", "Verifier checks", (r) => Object.entries(r.verifier_summary).map(([k, v]) => `${k} ${v}`).join(", ")],
                            ["model", "Model", (r) => r.model.mode]]}
                     rows={d.body} onRow={openCop} />
              <CopDetail d={cop} />
            </>
          ) : tab === "events" ? (
            <Table cols={[["ref", "RAW line"], ["received_at", "Received"], ["hook_event_name", "Hook event"],
                          ["tool_name", "Tool"], ["tool_use_id", "tool_use_id"]]} rows={d.body} />
          ) : tab === "observables" ? (
            <Table cols={[["observable_type", "Type"], ["tool_name", "Tool"], ["success", "Success"],
                          ["error_type", "Error type"], ["exit_code", "Exit code"], ["operator_id", "Operator"],
                          ["source_refs", "From RAW lines", (r) => (r.source_refs || []).join(", ")]]}
                   rows={d.body} />
          ) : tab === "metrics" ? (
            <Table cols={[["metric_id", "Metric"], ["value", "Value"], ["state", "State"], ["basis", "Basis"],
                          ["evidence_refs", "Observables", (r) => (r.evidence_refs || []).length]]} rows={d.body} />
          ) : (
            <>
              <h2 style={S.h2}>Memory records ({d.body.records.length})</h2>
              <Table cols={[["owner_cop", "COP"], ["record_type", "Type"], ["validation_status", "Validation"],
                            ["created_at", "Created"]]} rows={d.body.records} />
              <div style={S.small}>{d.body.access_log.length} memory accesses logged.</div>
            </>
          )}
        </>
      )}
    </div>
  );
}
