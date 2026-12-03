import { C } from "../theme";
import { show } from "../lib/signal";

export function PageHead({ title, sub, children }) {
  return (
    <div className="mb-5 flex items-start justify-between gap-4 flex-wrap">
      <div className="min-w-0">
        <h1 className="text-xl" style={{ color: C.ink }}>{title}</h1>
        {sub && <p className="text-sm mt-1 max-w-3xl" style={{ color: C.body }}>{sub}</p>}
      </div>
      {children}
    </div>
  );
}

export function Card({ title, sub, children, className = "", right }) {
  return (
    <section className={"rounded p-4 " + className} style={{ background: C.panel, border: `1px solid ${C.rule}` }}>
      {(title || right) && (
        <div className="flex items-baseline justify-between gap-3 mb-2">
          <div>
            {title && <div className="text-sm font-medium" style={{ color: C.ink }}>{title}</div>}
            {sub && <div className="text-xs mt-0.5" style={{ color: C.mute }}>{sub}</div>}
          </div>
          {right}
        </div>
      )}
      {children}
    </section>
  );
}

export function Stat({ label, value, sub }) {
  return (
    <div className="rounded p-3" style={{ background: C.panel, border: `1px solid ${C.rule}` }}>
      <div className="text-xs" style={{ color: C.mute }}>{label}</div>
      <div className="text-2xl mt-1" style={{ color: C.ink }}>{value ?? "—"}</div>
      {sub && <div className="text-xs mt-1" style={{ color: C.body }}>{sub}</div>}
    </div>
  );
}

export function More({ title, sub, children, open = false }) {
  return (
    <details open={open} className="rounded" style={{ background: C.panel, border: `1px solid ${C.rule}` }}>
      <summary className="cursor-pointer px-4 py-3 text-sm" style={{ color: C.ink }}>
        {title}{sub && <span className="text-xs ml-2" style={{ color: C.mute }}>{sub}</span>}
      </summary>
      <div className="px-4 pb-4 overflow-x-auto">{children}</div>
    </details>
  );
}

const TONE = { COMPLETED: C.good, PASS: C.good, RUNNING: C.accent, QUEUED: C.mute, PENDING: C.mute,
  FAILED: C.danger, FAIL: C.danger, INCONCLUSIVE: C.warn, SUBSTANTIVE: C.good, NORMAL: C.good };
export function Pill({ v, tone }) {
  const c = tone || TONE[v] || C.body;
  return <span className="inline-block px-2 py-0.5 rounded text-xs whitespace-nowrap"
               style={{ border: `1px solid ${c}`, color: c }}>{show(v)}</span>;
}

export function Table({ cols, rows, onRow, selected, empty = "Nothing recorded." }) {
  if (!rows || !rows.length) return <p className="text-sm" style={{ color: C.mute }}>{empty}</p>;
  return (
    <div className="overflow-x-auto">
      <table className="w-full text-sm" style={{ borderCollapse: "collapse" }}>
        <thead>
          <tr>{cols.map(([k, l]) => (
            <th key={k} className="text-left text-xs font-normal py-1.5 pr-3" style={{ color: C.mute, borderBottom: `1px solid ${C.rule}` }}>{l}</th>))}</tr>
        </thead>
        <tbody>
          {rows.map((r, i) => (
            <tr key={i} onClick={onRow ? () => onRow(r) : undefined}
                style={{ cursor: onRow ? "pointer" : "default", background: selected && selected(r) ? C.soft : "transparent" }}>
              {cols.map(([k, , f]) => (
                <td key={k} className="py-1.5 pr-3 align-top" style={{ color: C.ink, borderBottom: `1px solid ${C.rule}` }}>
                  {f ? f(r) : show(r[k])}</td>))}
            </tr>))}
        </tbody>
      </table>
    </div>
  );
}

export function Unavailable({ title, children }) {
  return (
    <div role="status" className="rounded p-4 text-sm" style={{ background: C.ground, border: `1px dashed ${C.rule}`, color: C.body }}>
      <div style={{ color: C.ink }}>{title}</div>
      {children && <div className="mt-1">{children}</div>}
    </div>
  );
}

export function Link({ to, children }) {
  return <a href={to} className="text-sm underline" style={{ color: C.accent }}>{children}</a>;
}

export function SessionPicker({ runs, value, onChange, tasks }) {
  if (!runs.length) return null;
  return (
    <label className="text-sm flex items-center gap-2" style={{ color: C.body }}>Session
      <select className="text-sm rounded px-2 py-1" style={{ border: `1px solid ${C.rule}`, background: C.panel, color: C.ink, maxWidth: 520 }}
              value={value || ""} onChange={(e) => onChange(e.target.value)}>
        {runs.map((r) => (
          <option key={r.run_id} value={r.run_id}>{tasks(r)} · {new Date(r.created_at).toLocaleString()} · {r.status}</option>))}
      </select>
    </label>
  );
}
