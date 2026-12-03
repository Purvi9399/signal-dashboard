import { useEffect, useState, Component } from "react";
import { C } from "./theme";
import { useSignal } from "./lib/useSignal";
import { href } from "./lib/signal";
import Home from "./pages/Home";
import AgentsSessions from "./pages/AgentsSessions";
import ExecutionExplorer from "./pages/ExecutionExplorer";
import Governance from "./pages/Governance";
import Investigations from "./pages/Investigations";
import Sandbox from "./pages/Sandbox";

const NAV = [
  ["overview", "Overview", "Agents, sessions, telemetry and governance at a glance"],
  ["agents", "Agents & Sessions", "Who ran, what they worked on, how it went"],
  ["explorer", "Execution Explorer", "Events, observables, signals and metrics in order"],
  ["governance", "Governance", "The 18 COPs, their questions and connections"],
  ["investigations", "Investigations", "Decisions, evidence, verification and influence"],
  ["sandbox", "Sandbox", "Run a controlled task through the pipeline"],
];
const PAGES = { overview: Home, agents: AgentsSessions, explorer: ExecutionExplorer, governance: Governance,
  investigations: Investigations, sandbox: Sandbox };

// #/<page>?run=<run id>&cop=<cop id>&tab=<tab>: every view can be linked to and reloaded.
function parse() {
  const [p, q] = (window.location.hash.replace(/^#\/?/, "") || "overview").split("?");
  return { page: PAGES[p] ? p : "overview", params: Object.fromEntries(new URLSearchParams(q || "")) };
}
// One page failing to render must not take the navigation (or the other pages) down with it.
class PageBoundary extends Component {
  constructor(props) { super(props); this.state = { error: null }; }
  static getDerivedStateFromError(error) { return { error }; }
  render() {
    if (this.state.error)
      return (
        <p role="alert" className="text-sm" style={{ color: C.body }}>
          This page could not be shown: {String(this.state.error.message || this.state.error)}
        </p>
      );
    return this.props.children;
  }
}

function SourceNote({ sig }) {
  const { estate, rec } = sig;
  const lines = [];
  if (rec.state === "ready") lines.push(`Run service: ${rec.runs.length} recorded session${rec.runs.length === 1 ? "" : "s"}`);
  else if (rec.state === "unavailable") lines.push("Run service: not reachable");
  else lines.push("Run service: loading…");
  lines.push(estate.state === "unconfigured" ? "Estate telemetry: not configured in this deployment"
    : estate.state === "failed" ? `Estate telemetry: unavailable (${estate.note})`
    : `Estate telemetry: ${estate.note || "loading…"}`);
  return lines.map((l) => <div key={l}>{l}</div>);
}

export default function App() {
  const [route, setRoute] = useState(parse);
  const sig = useSignal();
  useEffect(() => {
    const on = () => setRoute(parse());
    window.addEventListener("hashchange", on);
    return () => window.removeEventListener("hashchange", on);
  }, []);
  const go = (page, params) => { window.location.hash = href(page, params); };
  const Page = PAGES[route.page];

  return (
    <div className="min-h-screen flex" style={{ background: C.ground, color: C.ink }}>
      <aside className="w-60 shrink-0 flex flex-col" style={{ background: C.panel, borderRight: `1px solid ${C.rule}` }}>
        <div className="px-5 py-5" style={{ borderBottom: `1px solid ${C.rule}` }}>
          <div className="flex items-baseline gap-2">
            <span className="inline-block w-2 h-2 rounded-full" style={{ background: C.accent }} />
            <span className="text-base">Project Signal</span>
          </div>
          <div className="text-xs mt-1" style={{ color: C.mute }}>Coding-agent observability and governance</div>
        </div>
        <nav className="py-2">
          {NAV.map(([id, label, hint]) => {
            const on = route.page === id;
            return (
              <a key={id} href={href(id)} aria-current={on ? "page" : undefined}
                 className="w-full text-left px-5 py-2.5 block"
                 style={{ background: on ? C.soft : "transparent", borderLeft: `2px solid ${on ? C.accent : "transparent"}` }}>
                <div className="text-sm" style={{ color: on ? C.ink : C.body }}>{label}</div>
                <div className="text-xs mt-0.5" style={{ color: C.mute }}>{hint}</div>
              </a>
            );
          })}
        </nav>
        <div className="mt-auto px-5 py-4 text-xs leading-5" data-testid="sources"
             style={{ borderTop: `1px solid ${C.rule}`, color: C.mute }}>
          <SourceNote sig={sig} />
        </div>
      </aside>

      <main className="flex-1 min-w-0 p-6">
        <PageBoundary key={route.page}>
          <Page sig={sig} params={route.params} go={go} />
        </PageBoundary>
      </main>
    </div>
  );
}
