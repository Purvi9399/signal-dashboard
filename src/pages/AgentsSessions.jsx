import { C } from "../theme";
import { PageHead, Card, Table, Pill, Unavailable, Link } from "../components/ui";
import { sessionRows } from "../lib/useSignal";
import { href, short, when, secs } from "../lib/signal";
import Sessions from "./Sessions";

export default function AgentsSessions({ sig }) {
  const { rec, estate, task } = sig;
  const rows = sessionRows(rec);
  const agents = {};
  rows.filter((r) => r.agent).forEach((r) => {
    const a = (agents[r.agent] ||= { agent: r.agent, sessions: 0, tools: new Set(), teams: new Set(), last: null, attested: r.agent_attested });
    a.sessions += 1;
    if (r.coding_tool) a.tools.add(r.coding_tool);
    if (r.ticket) a.teams.add(r.ticket.team);
    if (!a.last || r.created_at > a.last) a.last = r.created_at;
  });

  return (
    <div className="flex flex-col gap-5">
      <PageHead title="Agents & Sessions"
                sub="Every coding-agent session Signal has recorded: which agent ran it, in which tool, on what task, and what came out of it." />

      {rec.state === "unavailable" ? <Unavailable title="The run service is not reachable.">{rec.error}</Unavailable> : (
        <>
          <Card title="Agents" sub="Identity as declared by the collector. Hook payloads carry no user, so it is provenance, not attested attribution.">
            <Table cols={[["agent", "Agent"], ["tools", "Coding tool", (a) => [...a.tools].join(", ")],
                          ["teams", "Teams worked for", (a) => [...a.teams].join(", ")],
                          ["sessions", "Sessions"], ["last", "Last session", (a) => when(a.last)],
                          ["attested", "Attribution", (a) => (a.attested ? "attested" : "declared only")]]}
                   rows={Object.values(agents)} empty="No agent identity recorded yet." />
          </Card>

          <Card title="Sessions" sub="Newest first. Open a session to follow its events or its governance decisions.">
            <Table cols={[
              ["session_id", "Session", (r) => <span title={r.session_id}>{short(r.session_id)}</span>],
              ["task", "Task", (r) => <>{task(r)}<div className="text-xs" style={{ color: C.mute }}>{r.ticket ? `${r.ticket.ticket} · ${r.ticket.team}` : ""}</div></>],
              ["agent", "Agent", (r) => r.agent || "—"], ["coding_tool", "Tool"],
              ["created_at", "Started", (r) => when(r.started_at || r.created_at)],
              ["dur", "Duration", (r) => { const s = secs(r.started_at, r.finished_at); return s == null ? "—" : `${s}s`; }],
              ["events", "Events"], ["actions_failed", "Failed actions"],
              ["decisions", "Decisions", (r) => (r.decisions == null ? "—" : `${r.verified} of ${r.decisions} verified`)],
              ["status", "Status", (r) => <Pill v={r.status} />],
              ["links", "", (r) => r.status === "COMPLETED" ? (
                <span className="flex gap-3 whitespace-nowrap">
                  <Link to={href("explorer", { run: r.run_id })}>Events</Link>
                  <Link to={href("investigations", { run: r.run_id })}>Decisions</Link>
                </span>) : null],
            ]} rows={rows} empty="No sessions recorded yet. Start one from Sandbox." />
          </Card>
        </>
      )}

      <Card title="Estate sessions" sub="Sessions from the organisation's observables store">
        {estate.state === "ready" ? <Sessions rows={estate.rows} onOpen={() => {}} /> : (
          <Unavailable title={estate.state === "unconfigured" ? "Not configured in this deployment." : `Unavailable: ${estate.note || "loading"}.`}>
            Estate sessions appear here when the deployment is connected to the organisation's observables store.
          </Unavailable>)}
      </Card>
    </div>
  );
}
