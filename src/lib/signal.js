// Shared data access and display vocabulary for the Signal app. Every value shown comes from the run API
// (collector/cops/live_api.py) or the configured observables source; nothing here invents data.
import NET from "../data/cops/network.json";

export const API = import.meta.env.VITE_SIGNAL_API_BASE || "";

export async function get(path) {
  const r = await fetch(API + path, { cache: "no-store" });
  // A static host answers /api/* with its HTML page; that is "no API", not an empty result.
  if (!(r.headers.get("content-type") || "").includes("application/json")) throw new Error("run service not reachable");
  return { status: r.status, body: await r.json() };
}

export const COPS = Object.fromEntries(NET.cops.map((c) => [c.id, c]));
export const METRICS = Object.fromEntries(NET.metrics.map((m) => [m.id, m]));
export const copName = (id) => (COPS[id] ? COPS[id].name : id);
export const copOrder = (id) => (COPS[id] ? COPS[id].order : 99);
export const metricName = (id) => (METRICS[id] ? METRICS[id].name : id);

// Product names for the sandbox tasks. The task itself (ticket, team, objective) comes from /api/scenarios.
const TASK_TITLES = {
  "SE01-101": "Fix invoice totals for discounted orders",
  "SE01-102": "Fix CSV metrics parsing (BOM and European decimals)",
  "SE01-103": "Repair task-queue dispatch, retry and result merge",
  "SE01-104": "Stop session state leaking between instances",
  "SE01-105": "Make layered-cache eviction and TTL consistent",
};
export const taskTitle = (t) => (t ? TASK_TITLES[t.ticket] || t.objective : "Task");
export const taskOf = (scenarios, key) => (scenarios.find((s) => s.key === key) || {}).ticket || null;

export const STAGES = [
  ["tenant_history", "Organisation history", "Earlier sessions of this organisation loaded for context"],
  ["load_scenario", "Task", "Task plan loaded"],
  ["agent_execution", "Agent session", "Coding agent session replayed; hooks fire to the collector"],
  ["curation", "Observables", "Raw telemetry curated into typed observables"],
  ["enterprise_reference", "Organisation context", "Policies, registry and quotas attached"],
  ["metrics", "Signals & metrics", "Metrics calculated from the observables"],
  ["cop_evaluation", "COP decisions", "18 COPs evaluate; independent verifiers check each decision"],
  ["persist_trace", "Evidence stored", "Decisions, evidence and trace written to durable storage"],
];

export const RUN_KIND = {
  SIMULATED_REPLAY: "Scripted replay: the agent's tool calls are replayed from a task plan and executed for real in an " +
    "isolated workspace. No language model is called by the agent or by the COPs.",
};

export const modelText = (m) => !m ? "—" : m.mode === "no_model_call" ? "No model call"
  : m.mode === "scripted" ? "Scripted model output" : m.mode === "live" ? `Model (${(m.providers || []).join(", ")})` : m.mode;

export const short = (id) => (id ? String(id).slice(0, 8) : "—");
export const when = (t) => (t ? new Date(t).toLocaleString() : "—");
export const secs = (a, b) => (a && b ? Math.max(0, Math.round((new Date(b) - new Date(a)) / 1000)) : null);
export const show = (v) => (v === null || v === undefined || v === "" ? "—" : typeof v === "object" ? JSON.stringify(v) : String(v));
export const words = (v) => (v == null ? "—" : String(v).replaceAll("_", " ").toLowerCase());
export const verifierText = (vs) => Object.entries(vs || {}).map(([k, v]) => `${v} ${words(k)}`).join(", ") || "—";

// #/<page>?run=<run id>&cop=<cop id>&tab=<tab>
export const href = (page, params = {}) => {
  const q = new URLSearchParams(Object.entries(params).filter(([, v]) => v)).toString();
  return `#/${page}${q ? "?" + q : ""}`;
};

// `verified` is true when the COP reached a finding and every blocking verifier check held. An inconclusive
// decision has no finding to verify, which is not a failed verification.
export const verification = (c) => c.verified ? "Verified"
  : (c.verifier_summary || {}).FAIL ? "Failed verification"
  : c.decision_status === "INCONCLUSIVE" ? "No finding to verify" : "Not verified";
