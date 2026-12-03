import { useCallback, useEffect, useRef, useState } from "react";
import { get, taskOf, taskTitle } from "./signal";

const SB_URL = import.meta.env.VITE_SUPABASE_URL;
const SB_KEY = import.meta.env.VITE_SUPABASE_KEY;
const COLUMNS = [
  "session_id","tool","collector","operator_username","operator_email",
  "observable_type","occurred_at","turn_id","agent_id","total_tokens",
  "input_tokens","cache_read_tokens","cost_usd","cost_is_estimated",
  "tool_name","tool_duration_ms","mcp_server","file_path","file_change_kind",
  "command","exit_code","permission_decision","sensitivity_tier",
  "secret_detected","reverted_to_earlier","outside_workspace","success",
  "hung_seconds","prompt_text","contributing","attribution",
  "policy_rule_matched","is_dependency_manifest","is_lockfile","workspace",
  "model","sandboxed","plan_item",
].join(",");

// Estate telemetry: the observables table of the configured Supabase project. Absent from builds without its
// settings (the GCP staging image); then the state is "unconfigured" and no request is made.
function useEstate() {
  const [s, set] = useState({ state: SB_URL && SB_KEY ? "loading" : "unconfigured", rows: [], note: "" });
  useEffect(() => {
    if (!SB_URL || !SB_KEY) return;
    let dead = false;
    (async () => {
      const all = [];
      try {
        for (let from = 0; from < 90000; from += 1000) {
          const res = await fetch(`${SB_URL}/rest/v1/observables?select=${COLUMNS}&order=occurred_at.asc`,
            { headers: { apikey: SB_KEY, Authorization: `Bearer ${SB_KEY}`, Range: `${from}-${from + 999}` } });
          if (!res.ok) throw new Error(`answered ${res.status}`);
          if (!(res.headers.get("content-type") || "").includes("json")) throw new Error("answered with a non-JSON page");
          const b = await res.json();
          all.push(...b);
          if (!dead) set({ state: "loading", rows: [], note: `${all.length.toLocaleString()} records` });
          if (b.length < 1000) break;
        }
        if (!dead) set({ state: "ready", rows: all, note: `${all.length.toLocaleString()} records` });
      } catch (e) { if (!dead) set({ state: "failed", rows: [], note: e.message }); }
    })();
    return () => { dead = true; };
  }, []);
  return s;
}

// Recorded sessions: runs held by the run service, with the outputs of completed ones (decisions, observables).
function useRecorded() {
  const [s, set] = useState({ state: "loading", health: null, scenarios: [], runs: [], detail: {}, error: "" });
  const cache = useRef({});
  const load = useCallback(async () => {
    try {
      const [h, sc, rs] = await Promise.all([get("/api/health"), get("/api/scenarios"), get("/api/runs")]);
      const runs = rs.body || [];
      const done = runs.filter((r) => r.status === "COMPLETED").slice(0, 20);
      await Promise.all(done.filter((r) => !cache.current[r.run_id]).map(async (r) => {
        const [c, o] = await Promise.all([get(`/api/runs/${r.run_id}/cops`), get(`/api/runs/${r.run_id}/observables`)]);
        if (c.status === 200 && o.status === 200) cache.current[r.run_id] = { cops: c.body, observables: o.body };
      }));
      set({ state: "ready", health: h.body, scenarios: sc.body, runs, detail: { ...cache.current }, error: "" });
    } catch (e) {
      set((p) => ({ ...p, state: p.runs.length ? "ready" : "unavailable", error: e.message }));
    }
  }, []);
  useEffect(() => { load(); }, [load]);
  // While a run is queued or running, keep the shared list current so every section sees it finish.
  const active = s.runs.some((r) => r.status === "QUEUED" || r.status === "RUNNING");
  useEffect(() => {
    if (!active) return;
    const t = setInterval(load, 3000);
    return () => clearInterval(t);
  }, [active, load]);
  return { ...s, refresh: load };
}

export function useSignal() {
  const estate = useEstate();
  const rec = useRecorded();
  const task = (r) => taskTitle(taskOf(rec.scenarios, r.scenario));
  return { estate, rec, task };
}

// One row per recorded session, every value read from the run record, its stages and its stored outputs.
export function sessionRows(rec) {
  return rec.runs.map((r) => {
    const d = rec.detail[r.run_id];
    const obs = d ? d.observables : [];
    const declared = obs.map((o) => (o.extra || {}).declared_operator).find(Boolean);
    const ae = ((r.stages || {}).agent_execution || {}).detail || {};
    const cur = ((r.stages || {}).curation || {}).detail || {};
    const met = ((r.stages || {}).metrics || {}).detail || {};
    const cops = d ? d.cops : [];
    return {
      ...r,
      ticket: taskOf(rec.scenarios, r.scenario),
      agent: declared ? declared.value : null,
      agent_attested: declared ? declared.attributable : null,
      coding_tool: obs.length ? obs[0].tool : null,
      collector: obs.length ? obs[0].collector : null,
      events: ae.hook_payloads_sent ?? cur.raw_lines ?? null,
      actions_failed: ae.actions_failed ?? null,
      observables: cur.observables ?? (d ? obs.length : null),
      metrics: met.metric_events ?? null,
      decisions: d ? cops.length : null,
      verified: d ? cops.filter((c) => c.verified).length : null,
      substantive: d ? cops.filter((c) => c.decision_status === "SUBSTANTIVE").length : null,
      inconclusive: d ? cops.filter((c) => c.decision_status === "INCONCLUSIVE").length : null,
    };
  });
}
