import { C } from "../theme";
import { PageHead, Card, Stat, More, Pill, Table, Unavailable, Link } from "../components/ui";
import { sessionRows } from "../lib/useSignal";
import { copName, copOrder, href, RUN_KIND, when, verification } from "../lib/signal";
import Overview from "./Overview";
import Insights from "./Insights";

const sumOf = (rows, k) => rows.reduce((a, r) => a + (Number(r[k]) || 0), 0);
const CHAIN = ["Collectors", "Telemetry", "Observables", "Signals & metrics", "COP decisions", "Independent verification", "Actions & memory"];

export function Chain({ counts = {} }) {
  return (
    <div className="flex flex-wrap items-stretch gap-1" aria-label="Signal pipeline">
      {CHAIN.map((s, i) => (
        <div key={s} className="flex items-center gap-1">
          <div className="rounded px-3 py-2 text-center" style={{ background: C.soft, minWidth: 110 }}>
            <div className="text-xs" style={{ color: C.body }}>{s}</div>
            {counts[s] != null && <div className="text-lg" style={{ color: C.ink }}>{counts[s]}</div>}
          </div>
          {i < CHAIN.length - 1 && <span style={{ color: C.mute }}>→</span>}
        </div>))}
    </div>
  );
}

export default function Home({ sig }) {
  const { rec, estate, task } = sig;
  const rows = sessionRows(rec);
  const done = rows.filter((r) => r.status === "COMPLETED" && r.decisions != null);
  const agents = new Set(done.map((r) => r.agent).filter(Boolean));
  const tools = new Set(done.map((r) => r.coding_tool).filter(Boolean));
  const latest = done[0];
  const latestCops = latest ? [...rec.detail[latest.run_id].cops].sort((a, b) => copOrder(a.cop) - copOrder(b.cop)) : [];

  return (
    <div className="flex flex-col gap-5">
      <PageHead title="Overview"
                sub="Project Signal watches coding agents at work. Collectors capture what each agent does; the telemetry is curated into observables, measured as signals and metrics, and judged by 18 governance COPs. Every COP decision is checked by independent verifiers and keeps its evidence trail." />

      <Card title="Recorded sessions" sub="Sessions held by the run service, with their stored outputs">
        {rec.state === "unavailable" ? (
          <Unavailable title="The run service is not reachable.">{rec.error}</Unavailable>
        ) : rec.state === "loading" ? (
          <p className="text-sm" style={{ color: C.mute }}>Loading…</p>
        ) : !done.length ? (
          <Unavailable title="No completed sessions yet.">Start one from <Link to={href("sandbox")}>Sandbox</Link>.</Unavailable>
        ) : (
          <>
            <Chain counts={{
              Telemetry: sumOf(done, "events"), Observables: sumOf(done, "observables"),
              "Signals & metrics": sumOf(done, "metrics"), "COP decisions": sumOf(done, "decisions"),
              "Independent verification": `${sumOf(done, "verified")} / ${sumOf(done, "decisions")}` }} />
            <div className="grid gap-3 mt-4" style={{ gridTemplateColumns: "repeat(auto-fit, minmax(150px, 1fr))" }}>
              <Stat label="Completed sessions" value={done.length} sub={`${rows.length} recorded in total`} />
              <Stat label="Agent identities" value={agents.size} sub="declared by the collector, not attested" />
              <Stat label="Coding tools" value={tools.size} sub={[...tools].join(", ")} />
              <Stat label="Telemetry events" value={sumOf(done, "events")} sub="hook payloads received" />
              <Stat label="Metrics calculated" value={sumOf(done, "metrics")} />
              <Stat label="Decisions verified" value={sumOf(done, "verified")} sub={`of ${sumOf(done, "decisions")} COP decisions; inconclusive ones have no finding to verify`} />
            </div>
            <p className="text-xs mt-3" style={{ color: C.mute }}>{RUN_KIND[done[0].run_kind] || done[0].run_kind}</p>
          </>
        )}
      </Card>

      {latest && (
        <Card title="Latest governance outcome"
              sub={`${task(latest)} · ${when(latest.finished_at)} · agent ${latest.agent || "unknown"}`}
              right={<Link to={href("investigations", { run: latest.run_id })}>Open investigation</Link>}>
          <Table cols={[["cop", "COP", (r) => copName(r.cop)], ["label", "Finding"],
                        ["decision_status", "Outcome", (r) => <Pill v={r.decision_status} />],
                        ["verified", "Verification", (r) => verification(r)]]}
                 rows={latestCops}
                 onRow={(r) => { window.location.hash = href("investigations", { run: latest.run_id, cop: r.cop }); }} />
        </Card>
      )}

      <Card title="Estate telemetry" sub="Observables collected from coding agents across the organisation">
        {estate.state === "ready" ? (
          <>
            <Overview rows={estate.rows} />
            <div className="mt-4"><More title="Trends and analysis"><Insights rows={estate.rows} /></More></div>
          </>
        ) : estate.state === "loading" ? (
          <p className="text-sm" style={{ color: C.mute }}>Loading {estate.note}…</p>
        ) : (
          <Unavailable title={estate.state === "unconfigured" ? "Not configured in this deployment."
                                                               : `Unavailable: ${estate.note}.`}>
            The estate-wide views read the organisation's observables store, which this deployment is not connected to.
            The recorded sessions above and every other section work without it.
          </Unavailable>
        )}
      </Card>
    </div>
  );
}
