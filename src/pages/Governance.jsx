import { useEffect, useState } from "react";
import NET from "../data/cops/network.json";
import { C } from "../theme";
import { PageHead, Card, Unavailable } from "../components/ui";
import { get, copName, href, when } from "../lib/signal";
import CopsNetwork from "./CopsNetwork";

export default function Governance({ sig }) {
  const { rec, task } = sig;
  const latest = rec.runs.find((r) => r.status === "COMPLETED");
  const [flow, setFlow] = useState(null);
  useEffect(() => {
    if (!latest) return;
    let dead = false;
    get(`/api/runs/${latest.run_id}/trace`).then((r) => !dead && r.status === 200 && setFlow(r.body.runtime.consumption || []))
      .catch(() => !dead && setFlow([]));
    return () => { dead = true; };
  }, [latest && latest.run_id]);

  const from = {}, to = {};
  (flow || []).forEach((e) => {
    (from[e.consumer] ||= new Set()).add(e.producer);
    (to[e.producer] ||= new Set()).add(e.consumer);
  });
  const cops = [...NET.cops].sort((a, b) => a.order - b.order);

  return (
    <div className="flex flex-col gap-5">
      <PageHead title="Governance"
                sub="Eighteen COPs govern coding-agent behaviour. Each answers one behavioural question from the metrics it reads and the decisions of other COPs, and an independent verifier checks every decision before it counts." />

      <Card title="The 18 COPs" sub={flow ? `Decision flow as observed in the latest session: ${task(latest)}, ${when(latest.finished_at)}` : "Decision flow appears once a session has completed"}>
        <div className="grid gap-3" style={{ gridTemplateColumns: "repeat(auto-fill, minmax(280px, 1fr))" }}>
          {cops.map((c) => (
            <a key={c.id} href={latest ? href("investigations", { run: latest.run_id, cop: c.id }) : undefined}
               className="rounded p-3 block" style={{ border: `1px solid ${C.rule}`, background: C.panel }}>
              <div className="text-xs" style={{ color: C.mute }}>COP {c.order}</div>
              <div className="text-sm font-medium" style={{ color: C.ink }}>{c.name}</div>
              <div className="text-sm mt-1" style={{ color: C.body }}>{c.question}</div>
              <div className="text-xs mt-2" style={{ color: C.mute }}>Reads {c.metrics.length} metric{c.metrics.length === 1 ? "" : "s"}</div>
              {flow && (
                <div className="text-xs mt-1" style={{ color: C.mute }}>
                  {from[c.id] ? <>Uses decisions of {[...from[c.id]].map(copName).join(", ")}</> : "Uses no other COP's decision"}
                  <br />
                  {to[c.id] ? <>Feeds {[...to[c.id]].map(copName).join(", ")}</> : "Not read by another COP"}
                </div>)}
            </a>))}
        </div>
        {rec.state === "unavailable" && <div className="mt-3"><Unavailable title="Decision flow unavailable: the run service is not reachable." /></div>}
      </Card>

      <CopsNetwork />
    </div>
  );
}
