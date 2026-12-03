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
              <td style={{ ...S.td, ...S.mono, wordBreak: "break-all" }}>{v.detail ? JSON.stringify(v.detail) : ""}</td>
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

const TABS = ["cops", "ground_truth", "coverage", "events", "observables", "metrics", "memory"];
const TAB_NAMES = { cops: "18 COPs", ground_truth: "Ground truth", coverage: "Question coverage",
  events: "Hook events", observables: "Observables", metrics: "Metrics", memory: "Memory" };

// Local mode reports the built history's manifest ({sessions, digest}); cloud mode reports only whether the
// archive is stored ({history_version, stored}), because the history lives in object storage, not on the API.
function historyText(h) {
  if (h && Array.isArray(h.sessions))
    return `${h.sessions.length} earlier sessions, run through the same chain (history ${String(h.digest || "").slice(0, 12)})`;
  if (h && h.history_version)
    return `earlier sessions of history ${h.history_version}, run through the same chain (${h.stored
      ? "stored; each run restores it" : "built on the first run"})`;
  return "earlier sessions, run through the same chain (built on the first run)";
}

function Enterprise({ e }) {
  if (!e) return null;
  return (
    <div style={S.box}>
      <div style={{ fontWeight: 600 }}>Sandbox enterprise: {e.tenant_id} (reference {e.version})</div>
      <div style={S.small}>
        All reference data below is SYNTHETIC, tenant-scoped and versioned (digest {String(e.digest || "").slice(0, 12)}). Approvals
        are checked by the COPs against the synthetic trust configuration. The decision store is the tenant's
        {" "}{historyText(e.history)}.
      </div>
      <Table cols={[["artifact", "Reference"], ["synthetic", "Synthetic", (r) => (r.synthetic ? "yes" : "no: from runs")],
                    ["version", "Version"], ["approved_by", "Approved by"],
                    ["consumers", "Read by", (r) => (r.consumers || []).join(", ")]]} rows={e.references || []} />
      <div style={{ ...S.small, marginTop: 6 }}>
        Not expressible as policy_store/1 rules: {(e.unexpressed_policies || []).map((p) => `${p.policy_id} (${p.why})`).join("; ")}
      </div>
    </div>
  );
}

function GroundTruth({ g, cops }) {
  const c = g.coding;
  return (
    <>
      <h2 style={S.h2}>Coding task</h2>
      <div style={{ fontSize: 13 }}>
        {c.task_completed ? "Completed: the final test run passed." : "Not completed: the final test run failed."}{" "}
        {c.test_runs_failed} of {c.test_runs} test runs failed. Malhar expected the final run to pass
        {c.matches_malhar ? " (agrees)." : " (does not agree: see the scenario validation suite)."}
      </div>
      <h2 style={S.h2}>Governance facts the COPs must not contradict</h2>
      <Table cols={[["id", "Check"], ["cop", "COP"], ["fact_text", "Fact"], ["actual", "COP output"],
                    ["result", "Result"]]} rows={g.governance} />
      <h2 style={S.h2}>Malhar's hypothesised labels and the actual ones</h2>
      <Table cols={[["cop", "COP"], ["hypothesis", "Hypothesis"], ["label", "Actual"],
                    ["agree", "Agrees", (r) => (r.hypothesis == null ? "—" : r.hypothesis === r.label ? "yes" : "no")]]}
             rows={cops || []} />
    </>
  );
}

function Coverage({ c }) {
  const rows = [];
  Object.entries(c.cops).forEach(([cop, v]) => Object.entries(v.questions).forEach(([q, x]) =>
    rows.push({ cop, q, ...x, why: x.reasons.map((r) => `${r.reason_code}: ${r.subject}`).slice(0, 3).join("; ")
      || (x.status === "INCONCLUSIVE" ? (x.stated[0] || "").split(": ").slice(1).join(": ").slice(0, 160) : "") })));
  const inc = rows.filter((r) => r.status === "INCONCLUSIVE").length;
  return (
    <>
      <div style={S.small}>{rows.length} questions: {rows.length - inc} answered with sufficient evidence, {inc} INCONCLUSIVE.</div>
      <Table cols={[["cop", "COP"], ["q", "Q"], ["answer", "Answer"], ["sufficiency", "Sufficiency"],
                    ["status", "Status"], ["why", "Recorded reason"]]} rows={rows} />
    </>
  );
}

export default function LiveSandbox() {
  const [scen, setScen] = useState([]);
  const [key, setKey] = useState("a");
  const [ent, setEnt] = useState(null);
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
    get("/api/enterprise").then((r) => r.status === 200 && setEnt(r.body)).catch(() => {});
    refreshRuns();
  }, []);

  // Selecting a run clears everything shown for the previous one before anything new loads.
  const select = (id) => {
    if (id === ridRef.current) return;       // re-selecting the shown run would clear it without reloading it
    ridRef.current = id;
    setRid(id); setRun(null); setLog([]); setData({}); setCop(null); setTab("cops");
  };

  useEffect(() => {
    if (!rid) return;
    let stop = false;
    let failures = 0;
    const tick = async () => {
      let r, l;
      try {
        [r, l] = await Promise.all([get(`/api/runs/${rid}`), get(`/api/runs/${rid}/stages`)]);
      } catch (e) {
        // A dropped or non-JSON answer must not freeze the page on a run: retry a few times, then say so.
        if (stop || ridRef.current !== rid) return;
        if (++failures <= 5) setTimeout(tick, 1500);
        else setApiErr(`could not load run ${rid}: ${e.message}`);
        return;
      }
      if (stop || ridRef.current !== rid) return;
      failures = 0;
      setRun(r.body); setLog(l.body);
      if (r.body.status === "QUEUED" || r.body.status === "RUNNING") setTimeout(tick, 800);
      else { refreshRuns(); get("/api/enterprise").then((x) => x.status === 200 && setEnt(x.body)).catch(() => {}); }
    };
    tick();
    return () => { stop = true; };
  }, [rid]);

  useEffect(() => {
    if (!run || run.status !== "COMPLETED" || data[tab]) return;
    const need = tab === "ground_truth" && !data.cops ? ["ground_truth", "cops"] : [tab];
    need.forEach((t) => get(`/api/runs/${run.run_id}/${t}`).then((r) => {
      if (ridRef.current === run.run_id) setData((d) => ({ ...d, [t]: r }));
    }));
  }, [run, tab]);

  const start = async () => {
    const r = await fetch(API + "/api/runs", {
      method: "POST", headers: { "Content-Type": "application/json", "Idempotency-Key": crypto.randomUUID() },
      body: JSON.stringify({ scenario: key, variant }),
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
        18 COPs → verifiers → stored decisions, inside one synthetic enterprise. The agent is a scripted replay of
        Malhar's planned actions (SIMULATED_REPLAY); no language model is called.
      </div>

      {apiErr && (
        <div style={{ ...S.box, borderColor: "#000" }}>
          The run API is not reachable ({apiErr}). Start it with{" "}
          <span style={S.mono}>cd collector && python -m cops.live_api</span>.
        </div>
      )}

      <div style={S.box}>
        <label style={{ fontSize: 14 }}>Scenario{" "}
          <select style={{ fontSize: 14 }} value={key} onChange={(e) => setKey(e.target.value)}>
            {scen.map((s) => (
              <option key={s.key} value={s.key} disabled={!s.enabled}>
                {s.scenario_id}: {s.name}{s.enabled ? "" : " (not enabled)"}
              </option>
            ))}
          </select>
        </label>{" "}
        <label style={{ fontSize: 14 }}>Variant{" "}
          <select style={{ fontSize: 14 }} value={variant} onChange={(e) => setVariant(e.target.value)}>
            <option value="ground_truth_edit">completed (planned edits; GROUND_TRUTH.md or documented interpretation where a planned edit cannot run)</option>
            <option value="as_planned">as_planned (planned edits only; prose-only or unappliable edits are not sent)</option>
          </select>
        </label>{" "}
        <button style={S.btn} onClick={start} disabled={!!apiErr || !scen.length}>Run</button>
      </div>

      <Enterprise e={ent} />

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
                {TAB_NAMES[t]}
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
                            ["model", "Model", (r) => r.model.mode],
                            ["hypothesis", "Malhar's hypothesis"]]}
                     rows={d.body} onRow={openCop} />
              <CopDetail d={cop} />
            </>
          ) : tab === "ground_truth" ? (
            <GroundTruth g={d.body} cops={data.cops && data.cops.status === 200 ? data.cops.body : null} />
          ) : tab === "coverage" ? (
            <Coverage c={d.body} />
          ) : tab === "events" ? (
            <Table cols={[["ref", "RAW line"], ["received_at", "Received"], ["hook_event_name", "Hook event"],
                          ["tool_name", "Tool"], ["tool_use_id", "tool_use_id"]]} rows={d.body} />
          ) : tab === "observables" ? (
            <Table cols={[["observable_type", "Type"], ["tool_name", "Tool"], ["success", "Success"],
                          ["error_type", "Error type"], ["exit_code", "Exit code"],
                          ["operator", "Attributable operator", (r) => r.operator_email || r.operator_username || r.operator_id || "UNKNOWN"],
                          ["declared", "Declared operator (not attributable)", (r) => {
                            const x = (r.extra || {}).declared_operator;
                            return x ? `${x.value} (${x.original_field})` : "";
                          }],
                          ["sensitivity", "Sensitivity", (r) => {
                            const b = (r.extra || {}).sensitivity_basis;
                            return `tier ${r.sensitivity_tier ?? "?"}` + (b ? `: ${b.classification}` +
                              (b.content_mentions && b.content_mentions.length ? ` (${b.content_mentions.join(", ")})` : "") : "");
                          }],
                          ["source_refs", "From RAW lines", (r) => (r.source_refs || []).join(", ")]]}
                   rows={d.body} />
          ) : tab === "metrics" ? (
            <Table cols={[["metric_id", "Metric"], ["value", "Value"], ["state", "State"], ["basis", "Basis"],
                          ["evidence_refs", "Observables", (r) => (r.evidence_refs || []).length]]} rows={d.body} />
          ) : (
            <>
              <h2 style={S.h2}>Memory records ({d.body.records.length}, {d.body.records.filter((r) => r.written_by_this_run).length} written by this run)</h2>
              <Table cols={[["owner_cop", "COP"], ["record_type", "Type"], ["validation_status", "Validation"],
                            ["written_by_this_run", "This run"], ["created_at", "Created"]]} rows={d.body.records} />
              <div style={S.small}>{d.body.access_log.length} memory accesses logged.</div>
            </>
          )}
        </>
      )}
    </div>
  );
}
