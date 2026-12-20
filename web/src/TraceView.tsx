import type { TraceLine } from "./api";
import { L, num } from "./desk";

const SPONSOR: Record<string, string> = { zetaris: "evidence", meterless: "memory and graph", nvidia: "language model" };

// the step log of the agents: the frame is in the reader's language, the log lines stay exactly as they were recorded
export default function TraceView({ lines }: { lines: TraceLine[] }) {
  const counts = lines.reduce<Record<string, number>>((a, l) => ((a[l.sponsor] = (a[l.sponsor] ?? 0) + 1), a), {});
  const total = lines.length ? new Date(lines[lines.length - 1].timestamp).getTime() - new Date(lines[0].timestamp).getTime() : 0;
  return (
    <div className="trace">
      <p className="tsum">
        <span>{L("{n:step|steps} in {s} s", { n: lines.length, s: num(Math.round(total / 100) / 10) })}</span>
        {Object.entries(SPONSOR).map(([k, v]) => counts[k] ? <span key={k} className={`sp ${k}`}>{L(v)} × {counts[k]}</span> : null)}
        <code>{lines[0]?.run_id}</code>
      </p>
      <ol>
        {lines.map((l, i) => (
          <li key={i} className={`st-${l.status}`}>
            <div className="tl">
              <b>{l.agent_name}</b><span className="act">{l.action}</span>
              {l.sponsor !== "none" && <span className={`sp ${l.sponsor}`}>{L(SPONSOR[l.sponsor] ?? l.sponsor)}</span>}
              {l.target_agent && <span className="to">→ {l.target_agent}</span>}
              {l.latency_ms != null && <span className="ms">{l.latency_ms} ms</span>}
            </div>
            {l.output_summary && <div className="out">{l.output_summary}</div>}
          </li>
        ))}
      </ol>
    </div>
  );
}
