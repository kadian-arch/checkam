import { useEffect, useMemo, useRef, useState, Fragment, type ReactNode } from "react";
import { api, type LoginResult, type Me } from "./api";
import { L, action, cap, day, deskLang, kindCount, num, opName, said, short, signal, tag, when, useDeskLang } from "./desk";
import { Can, Login, ROLE_LABEL, Shell, pageAllowed, useCan, type Filter, type Go, type Session, type View } from "./DeskFrame";
import "./desk.css";
import Logo from "./Logo";
import TraceView from "./TraceView";

const KEY = "checkam.analyst";
// the page a detail belongs to in the side menu
const PARENT: Record<string, View["name"]> = { dossier: "campaigns", check: "checks", number: "checks", alert: "alerts" };

export default function Portal() {
  const lang = useDeskLang();
  const [s, setS] = useState<Session | null>(() => {
    try { return JSON.parse(sessionStorage.getItem(KEY) ?? "null"); } catch { return null; }
  });
  const save = (x: Session | null) => {
    setS(x);
    try { x ? sessionStorage.setItem(KEY, JSON.stringify(x)) : sessionStorage.removeItem(KEY); } catch {}
  };
  useEffect(() => { document.title = lang === "fr" ? "CheckAm Intel : espace de travail" : "CheckAm Intel: workspace"; }, [lang]);
  return s ? <Desk s={s} out={() => save(null)} /> : <Login onIn={save} />;
}

// where an email link points: /analyst?alert=A-… opens that alert, a feedback number opens the feedback page, ?open=reports the reports
function landing(): View {
  const q = new URLSearchParams(location.search);
  const id = q.get("alert") ?? "", open = q.get("open") ?? "";
  if (id || open) history.replaceState(null, "", "/analyst");
  if (open === "reports") return { name: "reports" } as View;
  return /^FB-/.test(id) ? { name: "feedback", id } : id ? { name: "alert", id } : history.state?.desk ?? { name: "overview" };
}

function Desk({ s, out }: { s: Session; out: () => void }) {
  // each page is a step of the browser's own history, so its Back button, a swipe and a reload all behave as people expect
  const [view, setView] = useState<View>(landing);
  const move = (v: View, depth: number) => { history.pushState({ desk: v, depth }, ""); setView(v); window.scrollTo(0, 0); };
  const go: Go = (v) => move(v, (history.state?.depth ?? 0) + 1);
  const top: Go = (v) => move(v, 0);
  const back = () => (history.state?.depth ? history.back() : top({ name: PARENT[view.name] ?? "overview" } as View));
  useEffect(() => {
    const f = (e: PopStateEvent) => setView(e.state?.desk ?? { name: "overview" });
    window.addEventListener("popstate", f);
    return () => window.removeEventListener("popstate", f);
  }, []);
  const [toast, setToast] = useState("");
  const timer = useRef(0);
  const say = (m: string) => { setToast(L(m)); window.clearTimeout(timer.current); timer.current = window.setTimeout(() => setToast(""), 8000); };
  const leave = () => { history.replaceState(null, "", "/analyst"); out(); };
  // a page that could not be loaded says so and can be loaded again, instead of waiting for ever
  const [stuck, setStuck] = useState<{ why: string; go: number }>({ why: "", go: 0 });
  useEffect(() => setStuck((x) => ({ ...x, why: "" })), [view]);
  const guard = (p: Promise<any>) => p.catch((e) => {
    if (e.status === 401) leave();
    else if (e.read && e.status !== 404) setStuck((x) => ({ ...x, why: e.status >= 500 || !e.message ? "Something went wrong. Try again." : e.message }));
    throw e;
  });
  const [notes, setNotes] = useState<{ unread: number; items: any[] }>({ unread: 0, items: [] });
  useEffect(() => {
    const load = () => api.notifications(s.token).then(setNotes).catch(() => {});
    load();
    const t = window.setInterval(load, 60000);
    return () => window.clearInterval(t);
  }, [s.token]);
  useEffect(() => { if (view.name === "notifications" && notes.unread) api.notificationsRead(s.token).then(() => setNotes((n) => ({ ...n, unread: 0 }))).catch(() => {}); }, [view.name, notes.unread]);
  const deep = view.name in PARENT || (view.name === "checks" && !!view.filter);
  const ctx = { token: s.token, guard, go };
  // what this account may do comes from the server, so the menu and every button match what the server allows
  const [me, setMe] = useState<Me | null>(null);
  useEffect(() => { guard(api.me(s.token)).then(setMe).catch(() => {}); }, [s.token]);
  if (!me) return <p className="muted">{L("Loading the desk…")}</p>;
  const can = (p: string) => me.permissions.includes(p);
  const own = !!me.operator; // an account limited to one operator's network
  const shown = pageAllowed(can, view.name);
  return (
    <Can.Provider value={can}>
    <Shell s={s} here={PARENT[view.name] ?? view.name} unread={notes.unread} top={top} go={go} out={leave} say={say}>
      {stuck.why && <div className="stuck" role="alert"><p><b>{L("This page did not load in full.")}</b> {L(stuck.why)}</p><button type="button" className="ghost" onClick={() => setStuck((x) => ({ why: "", go: x.go + 1 }))}>{L("Load it again")}</button></div>}
      <div className="page" key={view.name + ("id" in view ? view.id : "code" in view ? view.code : "") + stuck.go}>
        {deep && <button type="button" className="link back" onClick={back}>← {L("Back")}</button>}
        {!shown && <p className="muted">{L("This page is not part of your account.")}</p>}
        {shown && <>
        {view.name === "overview" && <Overview {...ctx} own={own} />}
        {view.name === "campaigns" && <Campaigns {...ctx} open={(id) => go({ name: "dossier", id })} />}
        {view.name === "dossier" && <Dossier {...ctx} id={view.id} />}
        {view.name === "checks" && <Checks {...ctx} filter={view.filter} clear={() => top({ name: "checks" })} admin={can("admin")} say={say} />}
        {view.name === "check" && <CheckDetail {...ctx} id={view.id} say={say} decides={can("review")} />}
        {view.name === "number" && <NumberDetail {...ctx} code={view.code} />}
        {view.name === "oversight" && <Oversight {...ctx} />}
        {view.name === "notifications" && <Notifications {...ctx} role={s.role} say={say} items={notes.items} />}
        {view.name === "feedback" && <FeedbackDesk token={s.token} guard={guard} say={say} focus={view.id} />}
        {view.name === "reports" && <ReportsView token={s.token} guard={guard} say={say} />}
        {view.name === "contributions" && <Contributions token={s.token} guard={guard} say={say} />}
        {view.name === "watchlist" && <Watchlist {...ctx} say={say} />}
        {view.name === "memory" && <Memory token={s.token} guard={guard} say={say} open={(id) => go({ name: "check", id })} />}
        {view.name === "alerts" && <PublishedAlerts go={go} token={s.token} own={own} />}
        {view.name === "alert" && <AlertDetail id={view.id} go={go} />}
        {view.name === "admin" && <AdminView token={s.token} guard={guard} notify={say} go={go} />}
        </>}
      </div>
      {toast && <div className="toast" role="status" aria-live="polite"><span>{toast}</span><button type="button" className="link" onClick={() => setToast("")} aria-label={L("Dismiss")}>×</button></div>}
    </Shell>
    </Can.Provider>
  );
}

// A record that opens. Keyboard and screen reader users reach it through a real button inside the row (RowLink); the
// click handler on the row only widens the target for the mouse, so rows keep their table and list semantics.
const hit = (fn: () => void) => ({ onClick: fn });
function RowLink({ children, expanded, title }: { children: ReactNode; expanded?: boolean; title?: string }) {
  return <button type="button" className="rowlink" aria-expanded={expanded} title={title}>{children}</button>;
}

// every field of a record, for rows that expand in place
function FieldList({ rec }: { rec: Record<string, any> }) {
  return <dl className="detail-grid">{Object.entries(rec).filter(([, v]) => v !== null && v !== undefined && v !== "").map(([k, v]) => (
    <div key={k}><dt>{cap(L(k.replace(/_/g, " ")))}</dt><dd>{Array.isArray(v) ? v.join(", ") : typeof v === "object" ? JSON.stringify(v) : String(v)}</dd></div>
  ))}</dl>;
}

type G = (p: Promise<any>) => Promise<any>;
const VERDICTS = ["scam", "suspicious", "cant_tell", "looks_genuine"] as const;
const VLABEL: Record<string, string> = { scam: "Scam", suspicious: "Be careful", cant_tell: "Can't tell", looks_genuine: "Genuine" };

function Overview({ token, guard, go, own }: { token: string; guard: G; go: Go; own: boolean }) {
  // an account limited to one operator sees its own network only: no operator tabs, no cross-operator figures
  const open = (id: string) => go({ name: "dossier", id });
  const [st, setSt] = useState<any>(null);
  const [camps, setCamps] = useState<any[]>([]);
  // operator view first proposed by Chelsey in her FraudLens 360 mock-up
  const [op, setOp] = useState("");
  useEffect(() => {
    guard(api.stats(token, op)).then(setSt).catch(() => {});
  }, [token, op]);
  useEffect(() => {
    if (!own) guard(api.campaigns(token)).then((r) => setCamps(r.campaigns)).catch(() => {});
  }, [token]);
  const days = useMemo(() => {
    const m = new Map<string, Record<string, number>>();
    for (const r of st?.by_day ?? []) m.set(r.day, { ...(m.get(r.day) ?? {}), [r.verdict]: r.n });
    return [...m.entries()].sort(([a], [b]) => a.localeCompare(b)).slice(-14);
  }, [st]);
  if (!st) return <p className="muted">{L("Loading the desk…")}</p>;
  const flagged = (st.by_verdict.scam ?? 0) + (st.by_verdict.suspicious ?? 0);
  return (
    <>
      <header className="pane-head"><h1>{L("Overview")}</h1><p className="muted">{own ? L("Messages that name your network or carry numbers from its number ranges.") : L("Live from the case store and the campaign graph.")}</p></header>
      {/* only what nothing else does right now: a refused model with a working stand-in costs the person nothing */}
      {(st.models_missing ?? []).filter((m: any) => !m.covered).length > 0 && <div className="error small" role="alert">
        <p>{L("The AI service is refusing these models and nothing stands in for them. CheckAm answers without them, and uses each again as soon as it answers.")}</p>
        <ul>{st.models_missing.filter((m: any) => !m.covered).map((m: any) => <li key={m.model}><span className="mono">{m.model}</span>: {m.why}</li>)}</ul>
      </div>}
      {!own && <div className="ops" role="group" aria-label={L("Operator")}>
        {OPS.map(([k, label]) => (
          <button key={k} className={`op ${k || "all"} ${op === k ? "on" : ""}`} onClick={() => setOp(k)} aria-pressed={op === k}>
            {L(label)}{k && st.by_operator?.[k] ? <small>{st.by_operator[k].checks}</small> : null}
          </button>
        ))}
      </div>}
      <div className="kpis">
        <Kpi label={L("Citizen checks")} value={st.total} onOpen={() => go({ name: "checks", filter: op ? { operator: op } : undefined })} />
        <Kpi label={L("Demanded in flagged messages")} value={st.kept_fcfa} money sub={L("the amounts these messages asked for, not money lost or saved")} tone="safe" onOpen={() => go({ name: "checks", filter: { flagged: true, operator: op || undefined } })} />
        <Kpi label={L("Flagged as scam or risky")} value={flagged} sub={st.total ? L("{n}% of checks", { n: Math.round((100 * flagged) / st.total) }) : ""} tone="danger" onOpen={() => go({ name: "checks", filter: { flagged: true, operator: op || undefined } })} />
        {!own && <Kpi label={L("Active campaigns")} value={camps.length} sub={L("{n} fed by citizen checks", { n: camps.filter((c) => c.citizen_checks).length })} tone="signal" onOpen={() => go({ name: "campaigns" })} />}
        <Kpi label={own ? L("Alerts about your network") : L("Alerts published")} value={st.alerts} tone="safe" onOpen={() => go({ name: "alerts" })} />
      </div>
      <div className="cards">
        <section className="card wide">
          <h3>{L("Checks per day")}</h3>
          <DayBars days={days} />
          <Legend />
        </section>
        <section className="card">
          <h3>{L("Verdicts")}</h3>
          <Stack counts={st.by_verdict} />
        </section>
        {!own && <section className="card">
          <h3>{L("By operator")} <small>{L("checks, flagged")}</small></h3>
          <ul className="bars ops-bars">{OPS.filter(([k]) => k).map(([k, label]) => {
            const r = st.by_operator?.[k] ?? { checks: 0, flagged: 0 };
            const max = Math.max(1, ...Object.values<any>(st.by_operator ?? {}).map((x) => x.checks));
            return <li key={k}><span>{L(label)}</span><i className={`op-${k}`} style={{ width: `${(100 * r.checks) / max}%` }} /><b>{num(r.checks)} · {num(r.flagged)}</b></li>;
          })}</ul>
        </section>}
        <section className="card">
          <h3>{L("Latest flagged checks")}</h3>
          {st.flagged?.length ? (
            <ul className="feed">{st.flagged.map((f: any) => (
              <li key={f.id} className={`${f.verdict} clickable`} title={L("Open this check")} {...hit(() => go({ name: "check", id: f.id }))}>
                <span className={`chip v-${f.verdict}`}>{f.verdict === "scam" ? L("Scam") : L("Be careful")}</span>
                <p><RowLink>{f.masked_text.slice(0, 110)}</RowLink></p>
                <small>{opName(f.operator || "other")} · {when(f.created)}{f.amount_fcfa ? ` · ${num(f.amount_fcfa)} FCFA` : ""}</small>
              </li>
            ))}</ul>
          ) : <p className="muted small">{L("Nothing flagged yet.")}</p>}
        </section>
        <section className="card">
          <h3>{L("Most reported numbers")} <small>{L("(codes, never real numbers)")}</small></h3>
          <Bars rows={st.top_numbers} mono onOpen={(k) => go({ name: "number", code: k })} />
        </section>
        <section className="card">
          <h3>{L("Scam types in flagged checks")}</h3>
          <Bars rows={st.top_types.map((r: any) => ({ ...r, raw: r.key, key: tag(r.key) }))} onOpen={(_, r) => go({ name: "checks", filter: { flagged: true, scamType: r.raw } })} />
        </section>
        {!own && <section className="card wide">
          <h3>{L("Campaigns to look at first")}</h3>
          <CampTable camps={camps.slice(0, 6)} open={open} />
        </section>}
      </div>
    </>
  );
}

const OPS: [string, string][] = [["", "All operators"], ["mtn", "MTN"], ["orange", "Orange"], ["nexttel", "Nexttel"], ["camtel", "Camtel"], ["other", "Other"]];

// A tile holds any figure: past a million it is shortened ("71.2M") with the exact one under it, and the type size follows the
// tile's own width (desk.css), so no number can leave its box.
function Kpi({ label, value, sub, tone, money, onOpen }: { label: string; value: any; sub?: string; tone?: string; money?: boolean; onOpen?: () => void }) {
  const big = typeof value === "number" && Math.abs(value) >= 1e6;
  const [figure, unit] = typeof value === "number" ? short(value) : [value, ""];
  const body = <><span className="kpi-label">{label}</span><b>{figure}{(unit || money) && " "}{(unit || money) && <em>{[unit, money && "FCFA"].filter(Boolean).join(" ")}</em>}</b>
    {big && <small className="exact">{num(value)}{money ? " FCFA" : ""}</small>}{sub && <small>{sub}</small>}</>;
  return onOpen ? <button type="button" className={`kpi clickable ${tone ?? ""}`} title={L("Open: {what}", { what: label })} onClick={onOpen}>{body}</button> : <div className={`kpi ${tone ?? ""}`}>{body}</div>;
}

/** Every calendar day from the first to the last, with the quiet days at zero, so the axis is time and not just the busy days. */
export function everyDay(days: [string, Record<string, number>][]): [string, Record<string, number>][] {
  if (days.length < 2) return days;
  const have = new Map(days), sorted = [...have.keys()].sort(), out: [string, Record<string, number>][] = [];
  for (let t = Date.parse(sorted[0] + "T00:00:00Z"), end = Date.parse(sorted[sorted.length - 1] + "T00:00:00Z"); t <= end && out.length < 400; t += 864e5) {
    const k = new Date(t).toISOString().slice(0, 10);
    out.push([k, have.get(k) ?? {}]);
  }
  return out;
}

function DayBars({ days: given }: { days: [string, Record<string, number>][] }) {
  if (!given.length) return <p className="muted small">{L("No checks yet.")}</p>;
  const days = everyDay(given);
  const step = Math.ceil(days.length / 16);
  const max = Math.max(...days.map(([, v]) => Object.values(v).reduce((a, b) => a + b, 0)), 1);
  const W = 640, H = 150, bw = W / days.length;
  return (
    <svg viewBox={`0 0 ${W} ${H + 18}`} className="chart" role="img" aria-label={L("Checks per day by verdict")}>
      {days.map(([day, v], i) => {
        let y = H;
        return (
          <g key={day}>
            {VERDICTS.map((k) => {
              const h = ((v[k] ?? 0) / max) * (H - 6);
              y -= h;
              return h > 0 ? <rect key={k} x={i * bw + (bw - Math.min(bw * 0.64, 40)) / 2} y={y} width={Math.min(bw * 0.64, 40)} height={h} className={`v-${k}`} rx="2" /> : null;
            })}
            <title>{when(day)}: {VERDICTS.filter((k) => v[k]).map((k) => `${L(VLABEL[k])} ${v[k]}`).join(", ") || L("no checks")}</title>
            {((i % step === 0 && days.length - 1 - i >= step / 2) || i === days.length - 1) && <text x={i * bw + bw / 2} y={H + 14} textAnchor="middle">{day.slice(8)}/{day.slice(5, 7)}</text>}
          </g>
        );
      })}
    </svg>
  );
}

function Legend() {
  return <p className="legend">{VERDICTS.map((k) => <span key={k}><i className={`v-${k}`} />{L(VLABEL[k])}</span>)}</p>;
}

function Stack({ counts }: { counts: Record<string, number> }) {
  const total = VERDICTS.reduce((a, k) => a + (counts[k] ?? 0), 0) || 1;
  return (
    <div className="stack">
      <div className="stack-bar">{VERDICTS.map((k) => counts[k] ? <i key={k} className={`v-${k}`} style={{ width: `${(100 * counts[k]) / total}%` }} /> : null)}</div>
      <ul>{VERDICTS.map((k) => <li key={k}><i className={`v-${k}`} />{L(VLABEL[k])}<b>{counts[k] ?? 0}</b></li>)}</ul>
    </div>
  );
}

function Bars({ rows, mono, onOpen }: { rows: { key: string; n: number }[]; mono?: boolean; onOpen?: (key: string, row: any) => void }) {
  if (!rows?.length) return <p className="muted small">{L("Nothing yet.")}</p>;
  const max = Math.max(...rows.map((r) => r.n));
  return <ul className="bars">{rows.map((r) => (
    <li key={r.key} className={onOpen ? "clickable" : ""} title={onOpen ? L("Open the records behind this") : undefined} {...(onOpen ? hit(() => onOpen(r.key, r)) : {})}>
      <span className={mono ? "mono" : ""}>{onOpen ? <RowLink>{r.key}</RowLink> : r.key}</span><i style={{ width: `${(100 * r.n) / max}%` }} /><b>{r.n}</b></li>
  ))}</ul>;
}

/** The grade the campaign graph gives a group (engines/world-model/src/campaigns.ts). */
function Grade({ tier }: { tier: string }) {
  return <span className={`chip grade-${tier}`}>{tier === "confirmed" ? L("Confirmed") : tier === "likely" ? L("Likely") : L("Watching")}</span>;
}

function CampTable({ camps, open }: { camps: any[]; open: (id: string) => void }) {
  if (!camps.length) return <p className="muted small">{L("The graph has not linked anything yet.")}</p>;
  return (
    <table className="tbl">
      <thead><tr><th>{L("Grade")}</th><th>{L("Seen")}</th><th>{L("Citizen checks")}</th><th>{L("Signals")}</th><th>{L("Numbers")}</th><th>{L("Scam types")}</th><th>{L("Last seen")}</th><th /></tr></thead>
      <tbody>
        {camps.map((c) => (
          <tr key={c.id} className="clickable" title={L("Open this campaign")} {...hit(() => open(c.id))}>
            <td><RowLink><Grade tier={c.tier} /></RowLink></td>
            <td><b>{L("{n:time|times}", { n: c.sightings })}</b> <small className="muted">{L("{d:day|days}", { d: c.days })} · {Object.entries<any>(c.kinds).map(([k, v]) => kindCount(k, v)).join(" · ")}</small></td>
            <td>{c.citizen_checks ? <span className="chip signal">{c.citizen_checks}</span> : "–"}</td>
            <td>{c.signals.map(signal).join(", ")}</td>
            <td className="mono">{c.numbers.slice(0, 2).join(" ") || "–"}</td>
            <td>{c.scam_types.slice(0, 2).map(tag).join(", ") || "–"}</td>
            <td className="mono">{day(c.last_seen)}</td>
            <td className="go">{L("Open →")}</td>
          </tr>
        ))}
      </tbody>
    </table>
  );
}

/** Flagged checks that tell the same story with other numbers, links and words. A lead to read; nothing is decided from it. */
function SameStory({ token, guard, go }: { token: string; guard: G; go: Go }) {
  const [r, setR] = useState<{ available: boolean; groups: any[] } | null>(null);
  useEffect(() => { guard(api.sameStory(token)).then(setR).catch(() => setR({ available: false, groups: [] })); }, [token]);
  return (
    <section className="card wide">
      <h3>{L("Same story, other words")}</h3>
      <p className="muted small">{L("Flagged checks close in meaning that share no number, link or wording. Found by the language model and not checked by anyone: read them before you treat them as one campaign.")}</p>
      {!r ? <p className="muted">{L("Comparing the flagged checks…")}</p>
        : !r.available ? <p className="muted">{L("Not available now: the language model does not answer. The campaigns above do not need it.")}</p>
        : r.groups.length === 0 ? <p className="muted">{L("None in the last 90 days.")}</p>
        : r.groups.map((g) => (
          <details key={g.checks[0].id} className="small">
            <summary>{L("{n:check|checks}, {a} to {b}", { n: g.size, a: day(g.first), b: day(g.last) })}</summary>
            <ul className="adm-list">{g.checks.map((c: any) => (
              <li key={c.id}><button className="link mono" onClick={() => go({ name: "check", id: c.id })}>{day(c.created)}</button><span>{c.masked_text.slice(0, 160)}</span></li>
            ))}</ul>
          </details>
        ))}
    </section>
  );
}

function Campaigns({ token, guard, open, go }: { token: string; guard: G; open: (id: string) => void; go: Go }) {
  const [camps, setCamps] = useState<any[] | null>(null);
  const [watching, setWatching] = useState(0);
  useEffect(() => { guard(api.campaigns(token)).then((r) => { setCamps(r.campaigns); setWatching(r.watching ?? 0); }).catch(() => {}); }, [token]);
  return (
    <>
      <header className="pane-head"><h1>{L("Campaigns")}</h1><p className="muted">{L("One scam reaching people again and again. A message repeated from one place on one day counts once, and team trials never count.")}</p></header>
      <section className="card wide grades">
        <p><Grade tier="confirmed" /> {L("Seen 3 or more separate times on 2 or more days, and tied by the scammer's own number or site, or by two kinds of source.")}</p>
        <p><Grade tier="likely" /> {L("Seen twice that way, or 3 times by wording alone. Read the members before acting on it.")}</p>
        {watching > 0 && <p className="muted small">{L("Smaller groups being watched: {n}. Each appears here once it meets this bar.", { n: watching })}</p>}
      </section>
      {camps ? <section className="card wide flat"><CampTable camps={camps} open={open} /></section> : <p className="muted">{L("Loading the campaign graph…")}</p>}
      <SameStory token={token} guard={guard} go={go} />
    </>
  );
}

const TOKEN_RE = /^(\[(EMAIL|ACCOUNT|CARD|ID):[0-9a-f]{8}\]|\d{3}-[a-z]{6})$/;
const PURPOSES: [string, string][] = [["campaign", "Following an active scam campaign"], ["operator", "A written request from an operator's fraud team"],
  ["authority", "A written request from an authority or a court"], ["victim", "Helping a person who lost money to this scam"]];
const KINDS: Record<string, string> = { NUMBER: "Phone number", EMAIL: "Email address", ACCOUNT: "Bank account", CARD: "Card number", ID: "Identity number" };

/** Break-glass access to what masking sealed: look first, then open for a stated purpose; the value shows for a minute and is never kept by the page. */
function SealedDetails({ token, guard, go, onDone }: { token: string; guard: G; go: Go; onDone: () => void }) {
  const [tok, setTok] = useState("");
  const [st, setSt] = useState<any>(null);
  const [form, setForm] = useState({ purpose: "", reference: "", reason: "", owned: false });
  const [shown, setShown] = useState<any>(null);
  const [left, setLeft] = useState(0);
  const [err, setErr] = useState("");
  useEffect(() => {
    if (!shown) return;
    const t = setInterval(() => setLeft((n) => { if (n <= 1) { setShown(null); return 0; } return n - 1; }), 1000);
    return () => clearInterval(t);
  }, [shown]);
  const look = () => {
    setErr(""); setShown(null); setSt(null);
    guard(api.adminVaultLookup(token, tok.trim())).then((r) => { setSt(r); onDone(); }).catch((e) => setErr(e.message));
  };
  const open = () => {
    setErr("");
    guard(api.adminVaultReveal(token, { token: tok.trim(), purpose: form.purpose, reference: form.reference.trim(), reason: form.reason.trim() }))
      .then((r) => { setShown(r); setLeft(r.show_seconds); setForm({ purpose: "", reference: "", reason: "", owned: false }); onDone(); })
      .catch((e) => setErr(e.message));
  };
  const why: Record<string, string> = {
    trial: L("Only a team trial carried this detail. Trials keep nothing that can be opened."),
    not_flagged: L("CheckAm saw this detail only in messages it did not flag as a scam or a risk. Those details are never sealed: they usually belong to the person who checked or to their contacts."),
    none: L("No check CheckAm holds carries this detail. It was never seen, or every check that named it has passed its retention time ({d:day|days}).", { d: st?.keep_days ?? "" }),
  };
  const ready = form.purpose && form.reason.trim().length >= 15 && form.owned;
  return (
    <section className="card wide sealed">
      <header className="sealed-head">
        <h3>{L("Sealed details")}</h3>
        <p className="muted small">{L("Stored messages never show emails, bank accounts, cards or identity numbers, only a token such as [EMAIL:1a2b3c4d]. From a message flagged as a scam, CheckAm also seals the number it tells people to call or pay, under its code (677-abcdef). A sealed detail lives exactly as long as the flagged checks that name it, and each new check renews it.")}</p>
      </header>
      <ol className="steps">
        <li className={st ? "done" : "on"}>
          <b>{L("1. Look it up")}</b>
          <div className="row">
            <input value={tok} onChange={(e) => { setTok(e.target.value); setSt(null); }} placeholder={"677-abcdef · [EMAIL:1a2b3c4d]"} aria-label={L("Token")} className="mono" />
            <button className="ghost" disabled={!TOKEN_RE.test(tok.trim())} onClick={look}>{L("Look up")}</button>
          </div>
          {st && (st.held ? (
            <dl className="facts">
              <div><dt>{L("Kind")}</dt><dd>{L(KINDS[st.kind] ?? st.kind)}</dd></div>
              <div><dt>{L("Named in")}</dt><dd>{L("{n:flagged check|flagged checks}", { n: st.checks })}</dd></div>
              <div><dt>{L("Seen")}</dt><dd className="mono">{day(st.first_seen)} → {day(st.last_seen)}</dd></div>
              <div><dt>{L("Kept until")}</dt><dd className="mono">{day(st.kept_until)}</dd></div>
              <div className="wide"><dt>{L("Latest checks")}</dt><dd>{st.check_ids.map((c: string) => <button key={c} className="link mono" onClick={() => go({ name: "check", id: c })}>{c}</button>)}</dd></div>
            </dl>
          ) : <p className="note-box" role="status">{why[st.why] ?? why.none}</p>)}
        </li>
        <li className={!st?.held ? "off" : shown ? "done" : "on"}>
          <b>{L("2. State why")}</b>
          {st?.held && !shown && <>
            <label className="field"><span>{L("Purpose")}</span>
              <select value={form.purpose} onChange={(e) => setForm({ ...form, purpose: e.target.value })}>
                <option value="">{L("Choose…")}</option>
                {PURPOSES.map(([k, l]) => <option key={k} value={k}>{L(l)}</option>)}
              </select>
            </label>
            <label className="field"><span>{L("Reference (letter, case file or campaign, if there is one)")}</span><input value={form.reference} maxLength={80} onChange={(e) => setForm({ ...form, reference: e.target.value })} /></label>
            <label className="field"><span>{L("Reason (at least 15 characters)")}</span><textarea rows={2} value={form.reason} maxLength={300} onChange={(e) => setForm({ ...form, reason: e.target.value })} /></label>
            <label className="check"><input type="checkbox" checked={form.owned} onChange={(e) => setForm({ ...form, owned: e.target.checked })} /> {L("I understand this opening is recorded under my name, with this purpose and reason.")}</label>
            <div className="row">
              <button className="primary inline" disabled={!ready} onClick={open}>{L("Open the sealed detail")}</button>
              <span className="muted small">{L("{n} of {m:opening|openings} left today", { n: Math.max(0, st.per_day - st.opened_today), m: st.per_day })}</span>
            </div>
          </>}
        </li>
        <li className={shown ? "on" : "off"}>
          <b>{L("3. Use it")}</b>
          {shown && <div className="reveal" role="status">
            <span className="muted small">{L(KINDS[shown.kind] ?? shown.kind)}</span>
            <span className="value mono">{shown.value}</span>
            <div className="row">
              <button className="ghost" onClick={() => navigator.clipboard?.writeText(shown.value)}>{L("Copy")}</button>
              <button className="link" onClick={() => setShown(null)}>{L("Hide now")}</button>
              <span className="muted small">{L("Hidden in {n} s", { n: left })}</span>
            </div>
            <i className="timer" style={{ width: `${(100 * left) / (shown.show_seconds || 60)}%` }} />
          </div>}
        </li>
      </ol>
      {err && <p className="error">{err}</p>}
    </section>
  );
}

const LOG_GROUPS: [string, string, RegExp][] = [["all", "All", /./], ["sealed", "Sealed details", /^vault_/], ["checks", "Checks", /^(mark_test|delete_check|correct|flag_|lookup)/],
  ["alerts", "Alerts", /alert|publish/], ["accounts", "Accounts", /analyst|setup_code|reset|account|login/], ["data", "Retention and backups", /retention|cleanup|backup|purge|archive/]];

/** The administration log: newest first, filtered by kind, with a run of the same action by the same person in the same minute shown once. */
function AdminLog({ audit }: { audit: any[] }) {
  const [only, setOnly] = useState("all");
  const test = (LOG_GROUPS.find((g) => g[0] === only) ?? LOG_GROUPS[0])[2];
  const rows: { at: string; who: string; action: string; details: string[] }[] = [];
  for (const a of audit.filter((x) => test.test(x.action))) {
    const last = rows[rows.length - 1];
    if (last && last.who === a.who && last.action === a.action && last.at.slice(0, 16) === String(a.at).slice(0, 16)) last.details.push(a.detail);
    else rows.push({ at: a.at, who: a.who, action: a.action, details: [a.detail] });
  }
  return (
    <section className="card wide">
      <h3>{L("Administration log")}</h3>
      <div className="chips" role="group" aria-label={L("Show")}>{LOG_GROUPS.map(([k, l]) => <button key={k} className={`chip ${only === k ? "on" : ""}`} aria-pressed={only === k} onClick={() => setOnly(k)}>{L(l)}</button>)}</div>
      <ul className="adm-list log">{rows.map((r, i) => (
        <li key={i} className={r.action.startsWith("vault_") ? "sealed-row" : ""}>
          <span className="mono small" title={r.at}>{when(r.at)}</span><span>{r.who}</span>
          <span><b>{action(r.action)}</b>{r.details.length > 1 && <> <span className="chip">{r.details.length}</span></>}{" "}
            {r.details.length > 1 ? <details className="small"><summary className="muted">{L("Show all")}</summary><span className="muted mono">{r.details.join(" · ")}</span></details>
              : <span className="muted small">{r.details[0]}</span>}</span>
        </li>
      ))}</ul>
      {rows.length === 0 && <p className="muted small">{L("Nothing of this kind yet.")}</p>}
    </section>
  );
}

function Dossier({ token, guard, id, go }: { token: string; guard: G; id: string; go: Go }) {
  const can = useCan();
  const [openMember, setOpenMember] = useState<string | null>(null);
  const [d, setD] = useState<any>(null);
  const [alert, setAlert] = useState<any>(null);
  const [done, setDone] = useState<any>(null);
  const [err, setErr] = useState("");
  const [concerns, setConcerns] = useState<string[]>([]);
  const [reviewed, setReviewed] = useState(false);
  useEffect(() => { guard(api.dossier(token, id, deskLang())).then((x) => { setD(x); setAlert(x.alert); }).catch(() => {}); }, [id, deskLang()]);
  if (!d) return <><p className="muted">{L("The agents are investigating this campaign: pulling the records, checking every link, writing the dossier…")}</p></>;
  const publish = async () => {
    setErr("");
    try {
      setDone(await guard(api.publish(token, { ...alert, campaign_id: d.campaign_id, run_id: d.run_id, operators: concerns, reviewed })));
    } catch (e: any) {
      setErr(e.message);
    }
  };
  return (
    <>
      <header className="pane-head"><h1>{d.name}</h1><p>{d.summary}</p>{d.how_it_works && <p className="muted">{d.how_it_works}</p>}</header>
      <div className="kpis">
        <Kpi label={L("Grade")} value={d.tier === "confirmed" ? L("Confirmed") : d.tier === "likely" ? L("Likely") : L("Watching")} tone={d.tier === "confirmed" ? "danger" : undefined} />
        <Kpi label={L("Seen separately")} value={d.sightings} sub={L("{d:day|days} · {n:linked record|linked records}", { d: d.days, n: d.facts.members })} />
        <Kpi label={L("Citizen checks")} value={d.facts.citizen_checks} tone="signal" />
        <Kpi label={L("Reported loss")} value={d.facts.reported_loss_fcfa ?? 0} money tone="danger" />
        <Kpi label={L("First seen")} value={day(d.facts.first_seen)} />
        <Kpi label={L("Last seen")} value={day(d.facts.last_seen)} />
      </div>
      <div className="cards">
        <section className="card wide">
          <h3>{L("Why these records belong together")}</h3>
          <ul className="links">{d.links.map((l: any, i: number) => <li key={i}><code>{l.a.split(":").pop()}</code><i>↔</i><code>{l.b.split(":").pop()}</code><span>{said(l.why)}</span></li>)}</ul>
          {d.review.length > 0 && <p className="muted small">{L("For your review (borderline similarity):")} {d.review.map((r: any) => `${r.a} ↔ ${r.b}`).join(", ")}</p>}
        </section>
        <section className="card wide">
          <h3>{L("Members")}</h3>
          <table className="tbl">
            <thead><tr><th>{L("Kind")}</th><th>{L("Id")}</th><th>{L("What it says")}</th><th>{L("Source")}</th></tr></thead>
            <tbody>{d.members.map((m: any) => {
              const isCheck = /^C-[0-9a-f]{8,16}$/.test(String(m.id));
              const expanded = openMember === m.id;
              return (
                <Fragment key={m.id}>
                  <tr className="clickable" title={isCheck ? L("Open this check") : L("Show everything held about this record")} {...hit(() => (isCheck ? go({ name: "check", id: m.id }) : setOpenMember(expanded ? null : m.id)))}>
                    <td><span className={`chip ${m.kind}`}>{L(m.kind)}</span></td><td className="mono"><RowLink expanded={isCheck ? undefined : expanded}>{m.id}</RowLink></td><td>{m.text}</td>
                    <td>{m.url ? <a href={m.url} target="_blank" rel="noreferrer" onClick={(e) => e.stopPropagation()}>{m.outlet}</a> : m.region || (m.date ? day(m.date) : "–")}</td></tr>
                  {expanded && <tr className="expand"><td colSpan={4}><FieldList rec={m} /></td></tr>}
                </Fragment>
              );
            })}</tbody>
          </table>
        </section>
        <section className="card">
          <h3>{L("Numbers involved")}</h3>
          <ul className="bars plain">{d.numbers.map((n: any) => <li key={n.phone_id} className="clickable" title={L("Open everything held about this number")} {...hit(() => go({ name: "number", code: n.phone_id }))}><span className="mono"><RowLink>{n.phone_id}</RowLink></span><b>{L("{r:report|reports} · {a:alert|alerts}", { r: n.times_reported ?? 0, a: n.times_in_alerts ?? 0 })}</b></li>)}</ul>
        </section>
        <section className="card">
          <h3>{L("Recommended actions")}</h3>
          <ul className="actions-list">{d.recommended_actions.map((a: string) => <li key={a}>{a}</li>)}</ul>
          <p className="muted small">{L("Limitation: {text}", { text: d.limitations })}</p>
        </section>
        {can("publish") && <section className="card wide publish">
          <h3>{L("Public alert")} <small>{L("signed and published to every CheckAm user")}</small></h3>
          {done ? (
            <div className="published">
              <p><b>{L("Published as {id}.", { id: done.id })}</b> {L("It is live on the public alerts feed.")}</p>
              <p className="mono small">{L("contract {id} · approvals {who}", { id: done.contract?.contractId ?? "–", who: done.approvals?.join(", ") ?? "–" })}</p>
              {done.signature && <p className="mono small">{L("signature {s}… · chain {h}…", { s: done.signature.slice(0, 32), h: done.hash?.slice(0, 16) ?? "" })}</p>}
            </div>
          ) : (
            <div className="editor">
              <div className="two">
                <label className="field"><span>{L("Title (English)")}</span><input value={alert.title} onChange={(e) => setAlert({ ...alert, title: e.target.value })} /></label>
                <label className="field"><span>{L("Title (French)")}</span><input value={alert.title_fr ?? ""} placeholder={L("Left empty, it is translated for you")} onChange={(e) => setAlert({ ...alert, title_fr: e.target.value })} /></label>
              </div>
              <div className="two">
                <label className="field"><span>English</span><textarea rows={4} value={alert.body_en} onChange={(e) => setAlert({ ...alert, body_en: e.target.value })} /></label>
                <label className="field"><span>Français</span><textarea rows={4} value={alert.body_fr} onChange={(e) => setAlert({ ...alert, body_fr: e.target.value })} /></label>
              </div>
              <fieldset className="field"><legend>{L("Who does this alert concern?")}</legend>
                <p className="muted small">{L("Leave all unticked for a national alert (fake jobs, scholarships, ministry scams). Tick an operator when the scam abuses its name or uses its numbers: that operator's team will see the alert in its own list.")}</p>
                {[["mtn", "MTN"], ["orange", "Orange"], ["nexttel", "Nexttel"], ["camtel", "Camtel"]].map(([k, l]) => <label key={k} className="check"><input type="checkbox" checked={concerns.includes(k)} onChange={(e) => setConcerns(e.target.checked ? [...concerns, k] : concerns.filter((x) => x !== k))} /> {l}</label>)}
              </fieldset>
              {d.tier !== "confirmed" && <label className="check warn"><input type="checkbox" checked={reviewed} onChange={(e) => setReviewed(e.target.checked)} /> {L("This campaign is not confirmed yet. I have read every member myself and they are one scam.")}</label>}
              <button className="primary inline" disabled={d.tier !== "confirmed" && !reviewed} onClick={publish}>{L("Approve, sign and publish")}</button>
              {err && <p className="error">{err}</p>}
            </div>
          )}
        </section>}
        <details className="card wide"><summary>{L("How the agents built this dossier")}</summary><TraceView lines={d.trace} /></details>
      </div>
    </>
  );
}

const filterName = (f?: Filter) => (!f ? L("Citizen checks")
  : f.scamType ? L("Flagged checks: {kind}", { kind: tag(f.scamType) })
  : f.flagged ? (f.operator ? L("Flagged checks: {kind}", { kind: opName(f.operator) }) : L("Flagged checks"))
  : f.operator ? L("Checks from {op}", { op: opName(f.operator) }) : L("Citizen checks"));

function Checks({ token, guard, go, filter, clear, admin, say }: { token: string; guard: G; go: Go; filter?: Filter; clear: () => void; admin?: boolean; say?: (m: string) => void }) {
  const [rows, setRows] = useState<any[] | null>(null);
  const [more, setMore] = useState(false);
  const [busy, setBusy] = useState(false);
  const [pilot, setPilot] = useState(false);
  useEffect(() => { guard(api.checks(token)).then((r) => { setRows(r.checks); setMore(!!r.more); setPilot(!!r.pilot); }).catch(() => {}); }, [token]);
  const older = () => {
    const last = rows?.[rows.length - 1]?.created;
    if (!last || busy) return;
    setBusy(true);
    guard(api.checks(token, last)).then((r) => { setRows((now) => [...(now ?? []), ...r.checks]); setMore(!!r.more); }).catch(() => {}).finally(() => setBusy(false));
  };
  // a team trial is kept but counted nowhere; the administrator can count it again
  const trial = (c: any) => {
    const test = !c.test;
    guard(api.adminTestCheck(token, c.id, test)).then((r) => {
      setRows((now) => (now ?? []).map((x) => (x.id === c.id || (c.case_id && x.case_id === c.case_id) ? { ...x, test: test ? "1" : null } : x)));
      say?.(L(test ? "Left out of the figures. Checks counted: {a} (was {b})." : "Counted again. Checks counted: {a} (was {b}).", { a: num(r.checks_after), b: num(r.checks_before) }));
    }).catch(() => {});
  };
  const shown = useMemo(() => (rows ?? []).filter((c) =>
    (!filter?.flagged || c.verdict === "scam" || c.verdict === "suspicious")
    && (!filter?.scamType || (c.scam_types ?? []).includes(filter.scamType) || c.scheme === filter.scamType)
    && (!filter?.number || (c.numbers ?? []).includes(filter.number))
    && (!filter?.operator || (c.operator || "other") === filter.operator)), [rows, filter]);
  return (
    <>
      <header className="pane-head"><h1>{filterName(filter)}</h1><p className="muted">{L("Stored without the person's number. Numbers inside messages appear only as codes. Click a check to see everything held about it, a number to see its history, or a campaign to open it.")}</p>
        {filter && <p className="small"><span className="chip signal">{L("{n} shown", { n: num(shown.length) })}</span> <button className="link" onClick={clear}>{L("Show all checks")}</button></p>}</header>
      <section className="card wide flat">
        {!rows ? <p className="muted">{L("Loading…")}</p> : shown.length === 0 ? <p className="muted">{L("No check matches.")}</p> : (
          <div className="tbl-wrap">
            <table className="tbl">
              <thead><tr><th>{L("When")}</th><th>{L("Verdict")}</th><th>{L("Message (masked)")}</th><th>{L("Numbers")}</th><th>{L("Campaign")}</th><th /></tr></thead>
              <tbody>{shown.map((c) => (
                <tr key={c.id} className="clickable" {...hit(() => go({ name: "check", id: c.id }))} title={L("Open this check")}>
                  <td className="mono"><RowLink>{when(c.created)}</RowLink></td><td><span className={`chip v-${c.verdict}`}>{L(VLABEL[c.verdict])}</span>{c.test && <span className="chip muted" title={L("Not counted in any figure")}>{L("trial")}</span>}</td>
                  <td className="clip">{c.masked_text}</td>
                  <td className="mono">{c.numbers.length ? c.numbers.map((n: string) => <button key={n} className="link mono" title={L("Open this number")} onClick={(e) => { e.stopPropagation(); go({ name: "number", code: n }); }}>{n}</button>) : "–"}</td>
                  <td className="mono">{c.campaign_id ? <button className="link mono" title={L("Open this campaign")} onClick={(e) => { e.stopPropagation(); go({ name: "dossier", id: c.campaign_id }); }}>{c.campaign_id.slice(-6)}</button> : "–"}</td>
                  <td className="go">{admin && pilot
                    ? <button className={`link small${c.test ? " on" : ""}`} title={L(c.test ? "Count this check in the figures again" : "A trial by the team: keep it, but leave it out of every figure")} onClick={(e) => { e.stopPropagation(); trial(c); }}>{c.test ? L("Count again") : L("Team trial")}</button>
                    : L("Open ›")}</td></tr>
              ))}</tbody>
            </table>
          </div>
        )}
        {rows && more && <p className="small"><button className="link" disabled={busy} onClick={older}>{busy ? L("Loading…") : L("Show older checks")}</button></p>}
      </section>
    </>
  );
}

function NumberDetail({ token, guard, code, go }: { token: string; guard: G; code: string; go: Go }) {
  const [d, setD] = useState<any>(null);
  const [failed, setFailed] = useState(false);
  useEffect(() => { setD(null); setFailed(false); guard(api.numberDetail(token, code)).then(setD).catch(() => setFailed(true)); }, [code]);
  if (failed) return <p className="muted">{L("Nothing could be loaded for this number.")}</p>;
  if (!d) return <p className="muted">{L("Loading…")}</p>;
  const r = d.record;
  return (
    <>
      <header className="pane-head"><h1>{L("Number")} <span className="mono">{d.code}</span></h1><p className="muted">{L("A code, never a real number. Everything CheckAm holds that mentions it.")}</p></header>
      <div className="kpis">
        <Kpi label={L("Reports naming it")} value={d.reports.length} />
        <Kpi label={L("Public alerts naming it")} value={d.alerts.length} />
        <Kpi label={L("Citizen checks")} value={d.checks.length} tone="signal" />
        <Kpi label={L("First seen")} value={r?.first_seen ? day(r.first_seen) : "–"} />
        <Kpi label={L("Prefix")} value={r?.prefix ?? "–"} />
      </div>
      <div className="cards">
        {r && <section className="card wide"><h3>{L("Dataset record")}</h3><FieldList rec={r} /></section>}
        <section className="card wide"><h3>{L("Citizen checks")}</h3>
          {d.checks.length ? <ul className="adm-list">{d.checks.map((c: any) => (
            <li key={c.id} className="clickable" title={L("Open this check")} {...hit(() => go({ name: "check", id: c.id }))}><span className="mono small"><RowLink>{when(c.created)}</RowLink></span><span className="clip">{c.masked_text}</span><span className={`chip v-${c.verdict}`}>{L(VLABEL[c.verdict] ?? c.verdict)}</span></li>
          ))}</ul> : <p className="muted small">{L("No citizen check mentions this number.")}</p>}
        </section>
        <section className="card"><h3>{L("Reports")}</h3>
          {d.reports.length ? <ul className="adm-list">{d.reports.map((x: any) => <li key={x.id}><span className="mono">{x.id}</span><span className="muted small">{[x.submitted_month, x.channel, x.region].filter(Boolean).join(" · ")}</span></li>)}</ul> : <p className="muted small">{L("None.")}</p>}
        </section>
        <section className="card"><h3>{L("Public alerts")}</h3>
          {d.alerts.length ? <ul className="adm-list">{d.alerts.map((x: any) => <li key={x.id}><span>{x.title}</span><span className="muted small">{[x.source, x.date_published].filter(Boolean).join(" · ")}</span></li>)}</ul> : <p className="muted small">{L("None.")}</p>}
        </section>
      </div>
    </>
  );
}

// the authorities' and the desk's comparison of operators
function Oversight({ token, guard, go }: { token: string; guard: G; go: Go }) {
  const [d, setD] = useState<{ operators: any[]; shared_case_files: Record<string, number> } | null>(null);
  useEffect(() => { guard(api.oversight(token)).then(setD).catch(() => setD({ operators: [], shared_case_files: {} })); }, [token]);
  if (!d) return <p className="muted">{L("Loading…")}</p>;
  const st = (m: Record<string, number>) => Object.entries(m).map(([k, v]) => `${v} ${L(k)}`).join(", ") || L("none");
  return (
    <>
      <header className="pane-head"><h1>{L("Operators")}</h1><p className="muted">{L("Each operator side by side: citizen checks, how many were flagged, and the state of its case files.")}</p></header>
      <div className="cards">
        {d.operators.map((o) => (
          <section key={o.operator} className="card clickable" title={L("Open the flagged checks that name {op}", { op: opName(o.operator) })}
            onClick={() => go({ name: "checks", filter: { flagged: true, operator: o.operator } })}>
            <h3><RowLink>{opName(o.operator)}</RowLink></h3>
            <p><b>{num(o.checks)}</b> {L("checks")}, <b>{num(o.flagged)}</b> {L("flagged")}</p>
            <p className="muted small">{L("Case files: {list}", { list: st(o.case_files) })}</p>
          </section>
        ))}
        <section className="card"><h3>{L("Shared case files")}</h3><p className="muted small">{st(d.shared_case_files)}</p></section>
      </div>
    </>
  );
}

function saveBlob(blob: Blob, name: string) {
  const a = document.createElement("a");
  a.href = URL.createObjectURL(blob);
  a.download = name;
  a.click();
  window.setTimeout(() => URL.revokeObjectURL(a.href), 1000);
}

// messages people agreed to give to improve CheckAm, with the label they gave, for the next dataset release
const CLABEL: Record<string, string> = { scam: "Scam", genuine: "Genuine", not_sure: "Not sure" };
const LANG_NAME: Record<string, string> = { en: "English", fr: "French", pcm: "Pidgin", mixed: "Mixed" };

function Contributions({ token, guard, say }: { token: string; guard: G; say: (m: string) => void }) {
  const [rows, setRows] = useState<any[] | null>(null);
  const [busy, setBusy] = useState(false);
  useEffect(() => { guard(api.contributions(token)).then((r) => setRows(r.contributions)).catch(() => setRows([])); }, [token]);
  const download = (all = false) => {
    setBusy(true);
    guard(api.contributionsCsv(token, all)).then((b) => saveBlob(b, `checkam-${all ? "labelled-messages" : "contributions"}-${new Date().toISOString().slice(0, 10)}.csv`))
      .catch((e) => say(e.message || L("Could not download."))).finally(() => setBusy(false));
  };
  if (!rows) return <p className="muted">{L("Loading…")}</p>;
  const count = (key: string) => rows.reduce<Record<string, number>>((m, r) => { const k = r[key] || "unknown"; m[k] = (m[k] ?? 0) + 1; return m; }, {});
  const byLabel = count("label");
  const byLang = count("language");
  return (
    <>
      <header className="pane-head"><h1>{L("Contributions")}</h1><p className="muted">{L("Messages people agreed to give to improve CheckAm, with what they said each one was. The text is the masked copy CheckAm stored. A contribution keeps its own copy of that text for 3 years, longer than the check itself, and is then moved to the archive, never simply deleted.")}</p></header>
      <div className="kpis">
        <Kpi label={L("Contributions")} value={rows.length} />
        {Object.keys(CLABEL).map((k) => <Kpi key={k} label={L(`Said ${CLABEL[k].toLowerCase()}`)} value={byLabel[k] ?? 0} />)}
      </div>
      <div className="cards">
        <section className="card wide">
          <div className="row">
            <p className="muted small">{L("By language: {list}", { list: Object.entries(byLang).map(([k, n]) => `${L(LANG_NAME[k] ?? k)} ${n}`).join(", ") || L("none yet") })}</p>
            <button className="ghost inline" disabled={busy || !rows.length} onClick={() => download(false)}>{L("Contributions only")}</button>
            <button className="primary inline" disabled={busy} onClick={() => download(true)}>{busy ? L("Preparing…") : L("Download all labelled messages")}</button>
          </div>
          <p className="muted small">{L("\"Download all labelled messages\" also includes every check an analyst confirmed or corrected, one row per message. Where an analyst and the person disagree, the analyst's word is the label and both are noted. The file has the columns the dataset curation script reads; run it through that script before anything is published.")}</p>
          {rows.length ? <div className="tbl-wrap"><table className="tbl">
            <thead><tr><th>{L("Date")}</th><th>{L("Person said")}</th><th>{L("CheckAm said")}</th><th>{L("Language")}</th><th>{L("Message (masked)")}</th></tr></thead>
            <tbody>{rows.map((r) => <tr key={r.check_id}>
              <td>{day(r.created)}</td>
              <td>{L(CLABEL[r.label] ?? r.label)}</td>
              <td>{r.verdict ? L(VLABEL[r.verdict] ?? r.verdict) : L("Check deleted")}</td>
              <td>{L(LANG_NAME[r.language] ?? (r.language || "unknown"))}</td>
              <td title={r.masked_text || ""}>{r.masked_text ? (r.masked_text.length > 120 ? r.masked_text.slice(0, 120) + "…" : r.masked_text) : L("not available")}</td>
            </tr>)}</tbody>
          </table></div> : <p className="muted small">{L("Nobody has given a message yet.")}</p>}
        </section>
      </div>
    </>
  );
}

// signed PDF reports for audits, legal files and authorities
function ReportsView({ token, guard, say }: { token: string; guard: G; say: (m: string) => void }) {
  const [kind, setKind] = useState("period");
  const [code, setCode] = useState("");
  const [subject, setSubject] = useState("number");
  const [days, setDays] = useState(30);
  const [lang, setLang] = useState<string>(deskLang());
  const [busy, setBusy] = useState(false);
  const [past, setPast] = useState<any[]>([]);
  const loadPast = () => guard(api.reportList(token)).then((r) => setPast(r.reports)).catch(() => {});
  useEffect(() => { loadPast(); }, [token]);
  const make = () => {
    setBusy(true);
    guard(api.report(token, { kind, code, subject, days, lang })).then(({ blob, id }) => {
      saveBlob(blob, `CheckAm-${id}.pdf`);
      say(L("Report {id} issued and downloaded. Anyone can confirm it with the address on its last page.", { id }));
      loadPast();
    }).catch((e) => say(e.message || L("Could not make the report."))).finally(() => setBusy(false));
  };
  const reopen = (id: string) => guard(api.reportPdf(token, id)).then((blob) => saveBlob(blob, `CheckAm-${id}.pdf`)).catch((e) => say(e.message || L("Could not download the report.")));
  const needsCode = kind !== "period";
  // a weekly report exists in both languages: the list shows the one chosen above
  const twin = (r: any) => r.kind === "weekly" && (r.lang || "en") !== lang && past.some((x) => x.kind === "weekly" && x.issued_org === r.issued_org && x.lang === lang && x.created.slice(0, 10) === r.created.slice(0, 10));
  const shown = past.filter((r) => !twin(r));
  const KIND: Record<string, string> = { period: L("Fraud summary"), case_file: L("Case file"), check: L("Record of one check"), weekly: L("Weekly report") };
  return (
    <>
      <header className="pane-head"><h1>{L("Reports")}</h1><p className="muted">{L("A signed PDF for an audit, a legal file or an authority. Each report names the person who made it and the organisation, gets a number, and can be confirmed as genuine by anyone.")}</p></header>
      <div className="cards">
        <section className="card wide">
          <div className="row">
            <label className="field"><span>{L("Kind of report")}</span>
              <select value={kind} onChange={(e) => setKind(e.target.value)}>
                <option value="period">{L("Fraud summary for a period")}</option>
                <option value="case_file">{L("Case file for a number or link")}</option>
                <option value="check">{L("Record of one check")}</option>
              </select>
            </label>
            <label className="field"><span>{L("Language of the report")}</span><select value={lang} onChange={(e) => setLang(e.target.value)}><option value="en">English</option><option value="fr">Français</option></select></label>
            {kind === "period" && <label className="field"><span>{L("Days covered")}</span><input type="number" min={1} max={366} value={days} onChange={(e) => setDays(Math.max(1, Math.min(366, Number(e.target.value) || 30)))} /></label>}
            {kind === "case_file" && <label className="field"><span>{L("Subject")}</span><select value={subject} onChange={(e) => setSubject(e.target.value)}><option value="number">{L("Number code")}</option><option value="link">{L("Link")}</option></select></label>}
          </div>
          {needsCode && <label className="field"><span>{kind === "check" ? L("Check number, for example C-1a2b3c4d") : L("Number code or link address")}</span><input value={code} onChange={(e) => setCode(e.target.value)} /></label>}
          <button className="primary inline" disabled={busy || (needsCode && code.length < 3)} onClick={make}>{busy ? L("Making the report…") : L("Make the PDF")}</button>
        </section>
        <section className="card wide">
          <h3>{L("Reports already made")}</h3>
          {shown.length ? <div className="tbl-wrap"><table className="tbl">
            <thead><tr><th>{L("Date")}</th><th>{L("Report")}</th><th>{L("Language")}</th><th>{L("About")}</th><th>{L("Made by")}</th><th>{L("Organisation")}</th><th>{L("Number")}</th><th>{L("Check")}</th></tr></thead>
            <tbody>{shown.map((r) => <tr key={r.id}><td>{when(r.created)}</td><td>{KIND[r.kind] ?? r.kind}</td><td>{r.lang === "fr" ? "Français" : "English"}</td><td>{r.subject}</td><td>{r.issued_name || r.issued_to}</td><td>{r.issued_org || "–"}</td>
              <td className="mono"><button className="link mono" title={r.has_copy ? L("Download this report again") : L("No copy was kept for this report")} onClick={() => reopen(r.id)}>{r.id}</button></td>
              <td>{r.sha256 ? <a className="small" href={`/verify/report/${r.id}?sha=${r.sha256}`} target="_blank" rel="noreferrer">{L("Verify")}</a> : null}</td></tr>)}</tbody>
          </table></div> : <p className="muted small">{L("No report has been made yet.")}</p>}
          {past.length > 0 && <p className="muted small">{L("Click a number to download that report again. Weekly reports are made in English and French: change the language above to see the other one. Verify opens the public page that confirms it is genuine.")}</p>}
        </section>
      </div>
    </>
  );
}

// the fraud team's case files: a status and a note for each number or link, a lookup that takes a real number,
// and a download for the operator's own systems
function Watchlist({ token, guard, say, go }: { token: string; guard: G; say: (m: string) => void; go: Go }) {
  const [d, setD] = useState<{ watchlist: any[]; statuses: string[]; priorities: string[]; operator: string } | null>(null);
  const [number, setNumber] = useState("");
  const [found, setFound] = useState<any>(null);
  const [form, setForm] = useState({ kind: "number", code: "", status: "investigating", priority: "normal", owner: "", due: "", note: "" });
  const [fStatus, setFStatus] = useState("");
  const [fPriority, setFPriority] = useState("");
  const [q, setQ] = useState("");
  const [openHist, setOpenHist] = useState<string | null>(null);
  const load = () => guard(api.watchlist(token)).then(setD as any).catch(() => setD({ watchlist: [], statuses: [], priorities: [], operator: "" }));
  useEffect(() => { load(); }, [token]);
  const look = () => guard(api.lookup(token, number)).then((r) => { setFound(r); setForm((f) => ({ ...f, kind: "number", code: r.code })); }).catch((e) => { setFound(null); say(e.message || L("That does not look like a Cameroon phone number.")); });
  const save = (body: Record<string, string>) => guard(api.watchSet(token, body)).then(() => { say(L("Saved.")); load(); }).catch((e) => say(e.message || L("Could not save.")));
  const download = () => guard(api.watchExport(token)).then((b) => { const a = document.createElement("a"); a.href = URL.createObjectURL(b); a.download = "checkam-watchlist.csv"; a.click(); URL.revokeObjectURL(a.href); }).catch(() => say(L("Could not download.")));
  if (!d) return <p className="muted">{L("Loading…")}</p>;
  const today = new Date().toISOString().slice(0, 10);
  const rank: Record<string, number> = { urgent: 0, high: 1, normal: 2, low: 3 };
  const rows = d.watchlist
    .filter((w) => (!fStatus || w.status === fStatus) && (!fPriority || (w.priority || "normal") === fPriority) && (!q || (w.code + " " + (w.note || "") + " " + (w.owner || "")).toLowerCase().includes(q.toLowerCase())))
    .sort((a, b) => (rank[a.priority || "normal"] ?? 2) - (rank[b.priority || "normal"] ?? 2) || String(b.updated).localeCompare(String(a.updated)));
  const count = (s: string) => d.watchlist.filter((w) => w.status === s).length;
  const overdue = d.watchlist.filter((w) => w.due && w.due < today && w.status !== "cleared").length;
  const DESC: Record<string, string> = { new: L("Just added, nobody has looked yet"), investigating: L("Someone is working on it"), blocked: L("Action taken: the number or link was blocked or taken down"), cleared: L("Looked at, nothing wrong found") };
  return (
    <>
      <header className="pane-head"><h1>{L("Watchlist")}</h1><p className="muted">{d.operator ? L("Case files for {op}.", { op: d.operator.toUpperCase() }) : L("Case files for every operator.")} {L("The numbers and links your team is following, with who owns each one and what was done.")}</p></header>
      <div className="cards">
        <section className="card wide"><h3>{L("What the watchlist is for")}</h3>
          <p className="muted small">{L("When a number or link keeps appearing in scam checks, open a case file for it here. Give it an owner, a priority and a review date, change its status as you act (for example once you block the number), and write a short note. Every change is kept in the file's history with the name of the person who made it, so the team can see what was done and when. CheckAm shows beside each file how many citizens asked about it and how many in the last 7 days, so you can see whether the scam is growing.")}</p>
        </section>
        <section className="card wide"><h3>{L("Where your files stand")}</h3>
          <div className="ops" role="group" aria-label={L("Filter by status")}>
            <button className={`op ${fStatus === "" ? "on" : ""}`} onClick={() => setFStatus("")} aria-pressed={fStatus === ""}>{L("All")}<small>{d.watchlist.length}</small></button>
            {d.statuses.map((x) => <button key={x} className={`op ${fStatus === x ? "on" : ""}`} onClick={() => setFStatus(fStatus === x ? "" : x)} aria-pressed={fStatus === x} title={L(DESC[x])}>{cap(L(x))}<small>{count(x)}</small></button>)}
          </div>
          {overdue > 0 && <p className="error small">{L("{n:file is past its|files are past their} review date.", { n: overdue })}</p>}
        </section>
        <section className="card wide"><h3>{L("Look up a real number")}</h3>
          <p className="muted small">{L("Type a number your team holds. CheckAm turns it into its code on the server, shows what is known about it and does not store the number.")}</p>
          <div className="row"><label className="field"><span>{L("Phone number")}</span><input value={number} inputMode="tel" onChange={(e) => setNumber(e.target.value)} /></label><button className="primary inline" disabled={number.length < 6} onClick={look}>{L("Look up")}</button></div>
          {found && <p><span className="mono">{found.code}</span>: {L("{r:report|reports}, {a:public alert|public alerts}, {c:citizen check|citizen checks}.", { r: found.reports.length, a: found.alerts.length, c: found.checks.length })} <button className="link" onClick={() => go({ name: "number", code: found.code })}>{L("Open")}</button></p>}
        </section>
        <section className="card wide"><h3>{L("Open or update a case file")}</h3>
          <div className="row">
            <label className="field"><span>{L("Kind")}</span><select value={form.kind} onChange={(e) => setForm({ ...form, kind: e.target.value })}><option value="number">{L("Phone number (code)")}</option><option value="link">{L("Link")}</option></select></label>
            <label className="field"><span>{L("Code or address")}</span><input value={form.code} onChange={(e) => setForm({ ...form, code: e.target.value })} /></label>
            <label className="field"><span>{L("Status")}</span><select value={form.status} onChange={(e) => setForm({ ...form, status: e.target.value })}>{d.statuses.map((x) => <option key={x} value={x}>{cap(L(x))}</option>)}</select></label>
          </div>
          <div className="row">
            <label className="field"><span>{L("Priority")}</span><select value={form.priority} onChange={(e) => setForm({ ...form, priority: e.target.value })}>{d.priorities.map((x) => <option key={x} value={x}>{cap(L(x))}</option>)}</select></label>
            <label className="field"><span>{L("Owner (who is handling it)")}</span><input value={form.owner} maxLength={80} onChange={(e) => setForm({ ...form, owner: e.target.value })} /></label>
            <label className="field"><span>{L("Review by")}</span><input type="date" value={form.due} onChange={(e) => setForm({ ...form, due: e.target.value })} /></label>
          </div>
          <label className="field"><span>{L("Note")}</span><input value={form.note} maxLength={500} onChange={(e) => setForm({ ...form, note: e.target.value })} /></label>
          <button className="primary inline" disabled={form.code.length < 3} onClick={() => save(form)}>{L("Save")}</button>
        </section>
        <section className="card wide"><h3>{rows.length === d.watchlist.length ? L("Case files ({n})", { n: rows.length }) : L("Case files ({n} of {all})", { n: rows.length, all: d.watchlist.length })}</h3>
          <div className="row">
            <label className="field"><span>{L("Search")}</span><input value={q} onChange={(e) => setQ(e.target.value)} placeholder={L("code, note or owner")} /></label>
            <label className="field"><span>{L("Priority")}</span><select value={fPriority} onChange={(e) => setFPriority(e.target.value)}><option value="">{L("Any")}</option>{d.priorities.map((x) => <option key={x} value={x}>{cap(L(x))}</option>)}</select></label>
          </div>
          {rows.length ? <ul className="adm-list">{rows.map((w) => {
            const k = w.kind + w.code + w.operator;
            const late = w.due && w.due < today && w.status !== "cleared";
            const set = (patch: Record<string, string>) => save({ kind: w.kind, code: w.code, status: w.status, priority: w.priority || "normal", owner: w.owner || "", due: w.due || "", note: w.note || "", operator: w.operator === "all" ? "" : w.operator, ...patch });
            return (
              <li key={k}>
                <span><span className="mono">{w.code}</span> <span className="muted small">{L(w.kind === "number" ? "number" : "link")}{w.operator === "all" ? "" : `, ${w.operator.toUpperCase()}`}</span> <span className={`chip prio-${w.priority || "normal"}`}>{L(w.priority || "normal")}</span></span>
                <span className="muted small">{L("{n:check|checks}, {m} in the last 7 days", { n: w.checks, m: w.recent_7d })}{w.first_seen ? " · " + L("first seen {d}", { d: day(w.first_seen) }) : ""}{(w.carriers || []).length ? " · " + L("number range: {list}", { list: w.carriers.map((c: string) => c.toUpperCase()).join(", ") }) : ""}</span>
                <span className="muted small">{w.owner ? L("Owner: {who}", { who: w.owner }) : L("No owner")} · {w.due ? <span className={late ? "error" : ""}>{L(late ? "Review was due {d}" : "Review by {d}", { d: day(w.due) })}</span> : L("No review date")}</span>
                <select value={w.status} aria-label={L("Status of {code}", { code: w.code })} onChange={(e) => set({ status: e.target.value })}>{d.statuses.map((x) => <option key={x} value={x}>{cap(L(x))}</option>)}</select>
                <select value={w.priority || "normal"} aria-label={L("Priority of {code}", { code: w.code })} onChange={(e) => set({ priority: e.target.value })}>{d.priorities.map((x) => <option key={x} value={x}>{cap(L(x))}</option>)}</select>
                {w.note && <span className="clip">{w.note}</span>}
                <button className="link small" onClick={() => setOpenHist(openHist === k ? null : k)}>{openHist === k ? L("Hide history") : L("History")}</button>
                {openHist === k && <ul className="plain small">{(w.history || []).map((h: any, i: number) => <li key={i}>{when(h.at)} · {h.who.split("@")[0]} · {said(h.change)}</li>)}</ul>}
              </li>
            );
          })}</ul> : <p className="muted small">{L("No case files match.")}</p>}
          {d.watchlist.length > 0 && <button className="link" onClick={download}>{L("Download as a spreadsheet (CSV)")}</button>}
        </section>
      </div>
    </>
  );
}

// the full list of what the signed-in team has been told; a click opens the item itself, the rail only shows the heading
// Email starts only after the account holder types a code sent to the account's address, so a wrong address never receives anything.
function MailSetting({ token, guard, say }: { token: string; guard: G; say: (m: string) => void }) {
  const [m, setM] = useState<{ available: boolean; email: string; on: boolean; lang: string } | null>(null);
  const [lang, setLang] = useState<string>(deskLang());
  const [sent, setSent] = useState(false);
  const [code, setCode] = useState("");
  const [busy, setBusy] = useState(false);
  const load = () => guard(api.mail(token)).then((r) => { setM(r); if (r.on) setLang(r.lang); }).catch(() => {});
  useEffect(() => { load(); }, [token]);
  const run = (p: Promise<any>, then: () => void) => { setBusy(true); guard(p).then(then).catch((e) => say(e.message || L("That did not work. Try again."))).finally(() => setBusy(false)); };
  if (!m) return null;
  return (
    <section className="card wide" style={{ marginBottom: 16 }}>
      <h3>{L("Email")}</h3>
      {!m.available && !m.on ? <p className="muted small">{L("Email is not set up on this service. Notices still appear here.")}</p> : (
        <>
          <p className="muted small">{m.on ? L("Notices and weekly reports are announced by email to {email}.", { email: m.email }) : L("Receive these notices at {email}. We first send a code to make sure the address is yours.", { email: m.email })}</p>
          <div className="row">
            <label className="field"><span>{L("Language of the emails")}</span>
              <select value={lang} disabled={busy} onChange={(e) => { setLang(e.target.value); if (m.on) run(api.mailLang(token, e.target.value), () => say(L("Saved."))); }}><option value="en">English</option><option value="fr">Français</option></select>
            </label>
            {m.on && <button className="ghost inline" disabled={busy} onClick={() => run(api.mailOff(token), () => { setSent(false); say(L("Email is off.")); load(); })}>{L("Turn email off")}</button>}
            {!m.on && <button className="ghost inline" disabled={busy} onClick={() => run(api.mailCode(token, lang), () => { setSent(true); say(L("A code was sent to {email}.", { email: m.email })); })}>{sent ? L("Send a new code") : L("Send me a code")}</button>}
          </div>
          {!m.on && sent && <form className="row" style={{ marginTop: 16 }} onSubmit={(e) => { e.preventDefault(); run(api.mailConfirm(token, code), () => { setCode(""); setSent(false); say(L("Email is on.")); load(); }); }}>
            <label className="field"><span>{L("The 6 digits from the email")}</span><input value={code} onChange={(e) => setCode(e.target.value)} inputMode="numeric" autoComplete="one-time-code" maxLength={8} required /></label>
            <button className="primary inline" disabled={busy || code.trim().length !== 6}>{L("Turn email on")}</button>
          </form>}
        </>
      )}
    </section>
  );
}

function Notifications({ token, role, guard, say, items, go }: { token: string; role: string; guard: G; say: (m: string) => void; items: any[]; go: (v: View) => void }) {
  const [open, setOpen] = useState<number | null>(null);
  const fr = deskLang() === "fr";
  const words = (n: any): string => (fr && n.text_fr) || n.text;
  const target = (n: any): View | null => (!n.link ? null : /^FB-/.test(n.link) ? { name: "feedback", id: n.link } : { name: "alert", id: n.link } as View);
  return (
    <>
      <header className="pane-head"><h1>{L("Notifications")}</h1><p className="muted">{L("What happened that concerns your team. Select one to read it.")}</p></header>
      {role !== "judge" && <MailSetting token={token} guard={guard} say={say} />}
      <section className="card wide flat">
        {items.length === 0 ? <p className="muted">{L("Nothing yet.")}</p> : items.map((n) => {
          const t = target(n);
          return (
            <article key={n.id} className="fb-item">
              <button type="button" className="link" aria-expanded={open === n.id} onClick={() => setOpen(open === n.id ? null : n.id)}>{words(n).length > 70 ? words(n).slice(0, 70) + "…" : words(n)}</button>
              <div className="muted small mono">{when(n.at)}{n.read ? "" : ` · ${L("new")}`}</div>
              {open === n.id && (<><p className="flag-text">{words(n)}</p>{t && <button type="button" className="fb-btn" onClick={() => go(t)}>{L("Open")}</button>}</>)}
            </article>
          );
        })}
      </section>
    </>
  );
}

// what people send from the "Send feedback" button; screenshots are fetched with the sign-in and shown only here
function FeedbackDesk({ token, guard, say, focus }: { token: string; guard: G; say: (m: string) => void; focus?: string }) {
  const [status, setStatus] = useState<"open" | "done">("open");
  const [items, setItems] = useState<any[] | null>(null);
  const [shots, setShots] = useState<Record<string, string>>({});
  const load = () => guard(api.feedbackList(token, status)).then((r) => setItems(r.items)).catch(() => setItems([]));
  useEffect(() => { setItems(null); load(); }, [token, status]);
  const show = (id: string) => guard(api.feedbackImage(token, id)).then((u) => setShots((x) => ({ ...x, [id]: u }))).catch(() => say(L("The screenshot could not be loaded.")));
  const done = (id: string) => guard(api.feedbackDone(token, id)).then(() => { say(L("Marked as handled.")); load(); }).catch(() => say(L("Could not save.")));
  return (
    <>
      <header className="pane-head"><h1>{L("Feedback")}</h1>
        <p className="muted">{L("Notes sent from the site by testers, friends and citizens. A screenshot may show private details, so open it only when you need it. Nothing here changes an answer.")}</p></header>
      <section className="card wide flat">
        <div className="fb-row">
          <button type="button" className="fb-btn" disabled={status === "open"} onClick={() => setStatus("open")}>{L("Open")}</button>
          <button type="button" className="fb-btn ghost" disabled={status === "done"} onClick={() => setStatus("done")}>{L("Handled")}</button>
        </div>
        {!items ? <p className="muted">{L("Loading…")}</p> : items.length === 0 ? <p className="muted">{L("Nothing here.")}</p> : items.map((f) => (
          <article key={f.id} className={"fb-item" + (f.id === focus ? " focus" : "")} id={f.id}>
            <div className="flag-meta"><span className="mono">{when(f.created)}</span><span className="chip">{cap(L(f.kind.replace("_", " ")))}</span><span>{f.page}</span></div>
            <p className="flag-text">{f.message}</p>
            <p className="muted small">{f.contact ? <>{L("Reply to:")} <a href={`mailto:${f.contact}`}>{f.contact}</a> · </> : L("No email left.") + " "}{f.device}</p>
            {f.has_image && (shots[f.id] ? <img src={shots[f.id]} alt={L("Screenshot sent with this note")} /> : <button type="button" className="fb-btn ghost" onClick={() => show(f.id)}>{L("Show screenshot")}</button>)}
            {status === "open" && <div className="fb-row"><button type="button" className="fb-btn" onClick={() => done(f.id)}>{L("Mark handled")}</button></div>}
          </article>
        ))}
      </section>
    </>
  );
}

// people's "this looks wrong" waits here; what an analyst confirms becomes memory (Meterless H-MEM) and
// later checks of similar messages recall it as evidence
function Memory({ token, guard, say, open }: { token: string; guard: G; say: (m: string) => void; open: (id: string) => void }) {
  const [openMem, setOpenMem] = useState<string | null>(null);
  const [flags, setFlags] = useState<any[] | null>(null);
  const [mem, setMem] = useState<{ health: any; memories: any[] } | null>(null);
  const [note, setNote] = useState<Record<string, string>>({});
  const load = () => {
    guard(api.flags(token)).then((r) => setFlags(r.flags)).catch(() => setFlags([]));
    guard(api.memory(token)).then(setMem).catch(() => setMem(null));
  };
  useEffect(load, [token]);
  const act = (f: any, action: "confirm" | "dismiss", verdict = "") =>
    guard(api.review(token, f.id, action, verdict, note[f.id] ?? "")).then(() => { say(action === "confirm" ? L("Saved. CheckAm will remember this and recall it on similar messages.") : L("Report dismissed. The answer stays as it was.")); load(); }).catch((e) => say(e.message || L("Could not save.")));
  const sleep = () => guard(api.sleep(token)).then((r) => { say(L("Memory tidied: {a:machine finding kept|machine findings kept}, {b:unused one faded|unused ones faded}, {c:near-duplicate group merged|near-duplicate groups merged}. Analyst decisions are never touched.", { a: r.report.consolidated, b: r.report.archived, c: r.preview.toSynthesize.length })); load(); }).catch(() => say(L("The memory engine is not reachable.")));
  return (
    <>
      <header className="pane-head"><h1>{L("Review & memory")}</h1>
        <p className="muted">{L("When someone says an answer looks wrong, it waits here. Open a report to see the whole check, then confirm what it really was. CheckAm remembers what you confirm and recalls it on similar messages. Nothing a citizen sends changes an answer by itself.")}</p></header>
      <section className="card wide flat">
        <h3>{L("Waiting for review")} {flags ? `(${flags.length})` : ""}</h3>
        {!flags ? <p className="muted">{L("Loading…")}</p> : flags.length === 0 ? <p className="muted">{L("Nothing waiting.")}</p> : (
          <ul className="flag-list">{flags.map((f) => (
            <li key={f.id} className="flag-card" title={L("Open the whole check")} onClick={() => open(f.check_id)}>
              <div className="flag-meta">
                <span className="mono">{when(f.created)}</span>
                <span>{L("Answer given")} <span className={`chip v-${f.verdict}`}>{L(VLABEL[f.verdict] ?? f.verdict)}</span></span>
                <span>{L("Person says")} <b>{L(VLABEL[f.suggested] ?? "not sure")}</b></span>
                <span className="go"><RowLink>{L("Open the check ›")}</RowLink></span>
              </div>
              <p className="flag-text">{f.masked_text}</p>
              <div className="flag-actions" onClick={(e) => e.stopPropagation()}>
                <input className="mini" defaultValue={f.note} placeholder={L("Your note (optional)")} onChange={(e) => setNote({ ...note, [f.id]: e.target.value })} aria-label={L("Analyst note")} />
                <button className="ghost small" title={L("Confirm this was a scam. CheckAm remembers it and warns on similar messages.")} onClick={() => act(f, "confirm", "scam")}>{L("It is a scam")}</button>
                <button className="ghost small" title={L("Confirm this was genuine. CheckAm remembers it so similar real messages are not flagged.")} onClick={() => act(f, "confirm", "looks_genuine")}>{L("It is genuine")}</button>
                <button className="link small" title={L("The report is mistaken. Close it and keep the answer as it was.")} onClick={() => act(f, "dismiss")}>{L("Dismiss")}</button>
              </div>
            </li>
          ))}</ul>
        )}
      </section>
      <section className="card wide flat">
        <h3>{L("What CheckAm remembers")} {mem?.health ? L("({n}, {k} kept for good)", { n: mem.health.memories, k: mem.health.long_term }) : ""}</h3>
        <p className="muted small">{L("When you confirm or correct a check, that decision is kept for good and the next check of the same message follows it. Published alerts are kept the same way. Once a day the memory tidies only what CheckAm noted by itself: near-identical notes with the same verdict merge and unused ones fade. Every change is recorded.")}</p>
        <button className="ghost small" title={L("Runs the daily tidy now. It never changes analyst decisions or alerts. It also runs by itself once a day, so you rarely need this.")} onClick={sleep}>{L("Tidy memory now")}</button>
        {!mem ? <p className="muted">{L("The memory engine is not reachable.")}</p> : (
          <div className="tbl-wrap">
            <table className="tbl static">
              <thead><tr><th>{L("Kind")}</th><th>{L("Verdict")}</th><th>{L("Memory")}</th><th>{L("What was learned")}</th><th>{L("From")}</th></tr></thead>
              <tbody>{mem.memories.slice().reverse().map((m) => (
                <Fragment key={m.id}>
                  <tr className="clickable" title={L("Show everything held about this memory")} {...hit(() => setOpenMem(openMem === m.id ? null : m.id))}><td className="nowrap"><RowLink expanded={openMem === m.id}>{cap(L(m.kind.replace(/_/g, " ")))}</RowLink></td><td><span className={`chip v-${m.verdict}`}>{L(VLABEL[m.verdict] ?? m.verdict)}</span></td>
                    <td className="nowrap" title={m.layer}>{({ long_term: L("Kept for good"), working: L("Recent"), short_term: L("New") } as Record<string, string>)[m.layer] ?? m.layer}</td><td className="clip">{m.content}</td><td className="mono small">{m.source}</td></tr>
                  {openMem === m.id && <tr className="expand"><td colSpan={5}><FieldList rec={m} /></td></tr>}
                </Fragment>
              ))}</tbody>
            </table>
          </div>
        )}
      </section>
    </>
  );
}

function CheckDetail({ token, guard, id, say, go, decides }: { token: string; guard: G; id: string; say: (m: string) => void; go: Go; decides: boolean }) {
  const openCampaign = (cid: string) => go({ name: "dossier", id: cid });
  const [d, setD] = useState<any>(null);
  const [gone, setGone] = useState(false);
  const [note, setNote] = useState("");
  const [drafting, setDrafting] = useState(false);
  const load = () => guard(api.checkDetail(token, id)).then((x) => { setD(x); setGone(false); }).catch(() => setGone(true));
  useEffect(() => { setD(null); setNote(""); load(); }, [id]);
  if (gone) return <><p className="muted">{L("This check is no longer in the live database. It may have been archived or deleted.")}</p></>;
  if (!d) return <p className="muted">{L("Loading…")}</p>;
  const c = d.check;
  const openFlags = d.flags.filter((f: any) => f.status === "open");
  const decide = (verdict: string) => {
    const call = openFlags.length ? api.review(token, openFlags[0].id, "confirm", verdict, note) : api.correct(token, c.id, verdict, note);
    guard(call).then(() => { say(L("Saved. CheckAm will remember this and recall it on similar messages.")); setNote(""); load(); }).catch((e) => say(e.message || L("Could not save.")));
  };
  const draft = (verdict: string) => {
    setDrafting(true);
    guard(api.draftNote(token, c.id, verdict, deskLang())).then((r) => { setNote(r.note); say(L("Draft ready. Read it and change what is wrong before you decide.")); })
      .catch((e) => say(e.message || L("Could not draft a note."))).finally(() => setDrafting(false));
  };
  const dismiss = () => guard(api.review(token, openFlags[0].id, "dismiss", "", note)).then(() => { say(L("Report dismissed. The answer stays as it was.")); load(); }).catch((e) => say(e.message || L("Could not save.")));
  const facts: [string, React.ReactNode][] = [
    [L("Checked"), when(c.created)],
    [L("Answer given"), <span className={`chip v-${c.verdict}`}>{L(VLABEL[c.verdict] ?? c.verdict)}</span>],
    [L("Kind of scam"), (c.scheme ? tag(c.scheme) : (c.scam_types || []).map(tag).join(", ")) || "–"],
    [L("Language"), c.language ? L(LANG_NAME[c.language] ?? c.language) : "–"], [L("Arrived as"), c.channel ? cap(L(c.channel.replace(/_/g, " "))) : "–"], [L("Operator"), c.operator ? opName(c.operator) : "–"],
    [L("Amount"), c.amount_fcfa ? `${num(c.amount_fcfa)} FCFA` : "–"],
    [L("Numbers (codes)"), (c.numbers || []).length ? <span className="mono">{c.numbers.map((n: string) => <button key={n} className="link mono" title={L("Open everything held about this number")} onClick={() => go({ name: "number", code: n })}>{n}</button>)}</span> : "–"],
    [L("Links"), <span className="mono">{(c.links || []).join(" ") || "–"}</span>],
    [L("Campaign"), c.campaign_id ? <button className="link" onClick={() => openCampaign(c.campaign_id)}>{L("Open campaign {id}", { id: String(c.campaign_id).slice(-6) })} ›</button> : "–"],
  ];
  return (
    <>
      <header className="pane-head"><h1>{L("Check")} {c.id}</h1><p className="muted">{L("Everything CheckAm holds about this check. The message is stored with numbers as codes.")}</p></header>
      <section className="card wide">
        <h3>{L("Message (masked)")}</h3>
        <blockquote className="msg-quote">{c.masked_text}</blockquote>
      </section>
      <section className="card wide">
        <h3>{L("What was found")}</h3>
        <dl className="detail-grid">{facts.map(([k, v]) => (<div key={k}><dt>{k}</dt><dd>{v}</dd></div>))}</dl>
        {d.receipt && <p className="small"><a href={`/v/${c.id}`} target="_blank" rel="noreferrer">{L("Open the signed answer people see when it is shared ›")}</a></p>}
      </section>
      {(d.reputation?.length > 0 || d.forensics) && (
        <section className="card wide">
          <h3>{L("What people reported, and the image")}</h3>
          {d.reputation?.length > 0 && (
            <ul className="adm-list">{d.reputation.map((r: any) => (
              <li key={r.kind + r.subject}><span className="mono small">{r.subject}</span>
                <span>{!r.reporters && !r.quarantined ? L("Nobody has reported it.") : L("{status}: {n} reporter(s), {d} day(s)", { status: cap(L(r.status)), n: r.reporters, d: r.days })}{r.quarantined ? ` · ${L("{n} set aside", { n: r.quarantined })}` : ""}{r.analyst_confirmed ? ` · ${L("analyst confirmed")}` : ""}</span>
                <span className="muted small">{(r.reasons ?? []).map(said).join("; ")}</span></li>
            ))}</ul>
          )}
          {d.forensics && (
            <p className="small">{L("Image signals (a hint for you, never proof, never shown to the person): {list}. Score {n}.", { list: d.forensics.signals.length ? d.forensics.signals.map((x: any) => `${L(x.name.replace(/_/g, " "))} ${x.strength}`).join(", ") : L("none"), n: d.forensics.score })}{d.forensics.confident ? " " + L("Two strong signals: the person was told to check on the phone itself.") : ""}</p>
          )}
        </section>
      )}
      {/* only accounts with the review permission (access.py) decide; the server refuses the others anyway */}
      {decides && <section className="card wide">
        <h3>{L("Your decision")}</h3>
        {openFlags.length > 0 ? <p className="muted small">{L(openFlags.length === 1 ? "Someone reported this answer as wrong." : "{n} people reported this answer as wrong.", { n: openFlags.length })}
          {openFlags[0].suggested ? " " + L("They say it is: {v}.", { v: L(VLABEL[openFlags[0].suggested] ?? "not sure") }) : ""}</p>
          : <p className="muted small">{L("No one has reported this answer. You can still correct it if you know better.")}</p>}
        <textarea className="mini wide-input" rows={3} maxLength={500} value={note} onChange={(e) => setNote(e.target.value)} placeholder={L("Why (optional). Kept with the correction.")} aria-label={L("Note")} />
        <p className="muted small" aria-busy={drafting}>{drafting ? L("Writing a draft…") : <>{L("Draft the note for me:")} <button type="button" className="link" onClick={() => draft("scam")}>{L("as a scam")}</button> {L("or")} <button type="button" className="link" onClick={() => draft("looks_genuine")}>{L("as genuine")}</button>. {L("It uses only what this page holds and saves nothing.")}</>}</p>
        <div className="row">
          <button className="ghost" title={L("Confirm this was a scam. CheckAm remembers it and warns on similar messages.")} onClick={() => decide("scam")}>{L("It is a scam")}</button>
          <button className="ghost" title={L("Confirm this was genuine. CheckAm remembers it so similar real messages are not flagged.")} onClick={() => decide("looks_genuine")}>{L("It is genuine")}</button>
          {openFlags.length > 0 && <button className="link" title={L("The report is mistaken. Close it and keep the answer as it was.")} onClick={dismiss}>{L("Dismiss the report")}</button>}
        </div>
        {d.flags.length > 0 && (<><h4>{L("Reports on this check")}</h4><ul className="adm-list">{d.flags.map((f: any) => (
          <li key={f.id}><span className="mono small">{when(f.created)}</span><span>{L("says: {v}", { v: L(VLABEL[f.suggested] ?? "not sure") })}{f.note ? `: ${f.note}` : ""}</span><span className="muted small">{cap(L(f.status))}{f.reviewed_by ? ` · ${f.reviewed_by}` : ""}</span></li>
        ))}</ul></>)}
      </section>}
      <details className="card wide how-checked">
        <summary>{L("Every step the agents took ({n})", { n: d.trace.length })}</summary>
        {d.trace.length ? <TraceView lines={d.trace} /> : <p className="muted small">{L("The step log for this check is no longer available.")}</p>}
      </details>
    </>
  );
}

function PublishedAlerts({ go, token, own }: { go: Go; token: string; own: boolean }) {
  const can = useCan();
  const [rows, setRows] = useState<any[] | null>(null);
  const load = () => api.analystAlerts(token).then((r) => setRows(r.alerts)).catch(() => setRows([]));
  useEffect(() => { load(); }, [token]);
  const [f, setF] = useState({ title: "", body_en: "", body_fr: "" });
  const [msg, setMsg] = useState("");
  const [sending, setSending] = useState(false);
  const publishOwn = () => {
    if (!window.confirm(L("Publish this alert to every CheckAm user? It is signed, public and tied to your network. The desk is told when you publish."))) return;
    setSending(true);
    api.publish(token, { ...f }).then(() => { setMsg(L("Published and signed.")); setF({ title: "", body_en: "", body_fr: "" }); load(); }).catch((e) => setMsg(e.message || L("Could not publish."))).finally(() => setSending(false));
  };
  return (
    <>
      <header className="pane-head"><h1>{L("Published alerts")}</h1><p className="muted">{own ? L("The public alerts that concern your network.") : L("Every alert shows who it concerns.")} {L("Each carries a signature and a link to the alert before it. Click one to see all of it.")}</p></header>
      {own && can("publish_own") && <div className="cards"><section className="card wide"><h3>{L("Publish an alert about your network")}</h3>
        <p className="muted small">{L("Use this when your fraud team has confirmed a scam that abuses your name or uses your numbers. The alert is signed, shown to every CheckAm user, tied to your network and marked as issued by you. Do not write phone numbers or personal details in it.")}</p>
        <label className="field"><span>{L("Title")}</span><input value={f.title} maxLength={160} onChange={(e) => setF({ ...f, title: e.target.value })} /></label>
        <label className="field"><span>{L("What people should know and do (English)")}</span><textarea rows={3} maxLength={1500} value={f.body_en} onChange={(e) => setF({ ...f, body_en: e.target.value })} /></label>
        <label className="field"><span>{L("Français (optional)")}</span><textarea rows={3} maxLength={1500} value={f.body_fr} onChange={(e) => setF({ ...f, body_fr: e.target.value })} /></label>
        <button className="primary inline" disabled={sending || f.title.length < 5 || f.body_en.length < 20} onClick={publishOwn}>{sending ? L("Publishing…") : L("Sign and publish")}</button>
        {msg && <p role="status" className="muted small">{msg}</p>}
      </section></div>}
      <div className="cards">{rows?.map((a) => (
        <section key={a.id} className="card clickable" title={L("Open this alert")} {...hit(() => go({ name: "alert", id: a.id }))}>
          <h3><RowLink>{(deskLang() === "fr" && a.title_fr) || a.title}</RowLink></h3><p>{(deskLang() === "fr" && a.body_fr) || a.body_en}</p>
          <p className="mono small">{a.id} · {when(a.created)}{a.source ? ` · ${L("issued by {who}", { who: a.source })}` : ""} · {(a.operators || []).length ? a.operators.map((o: string) => o.toUpperCase()).join(", ") : L("National")}</p>
          {a.signature && <p className="mono small sig">✓ {L("signed")} {a.signature.slice(0, 24)}…</p>}
        </section>
      ))}{rows && !rows.length && <p className="muted">{own ? L("No public alert concerns your network at the moment.") : L("No alerts are published.")}</p>}</div>
    </>
  );
}

function AlertDetail({ id, go }: { id: string; go: Go }) {
  const [a, setA] = useState<any>(null);
  const [verdict, setVerdict] = useState<any>(null);
  useEffect(() => {
    api.alerts().then((r) => setA(r.alerts.find((x: any) => x.id === id) ?? false)).catch(() => setA(false));
    fetch(`/alerts/verify/${id}`).then((r) => r.json()).then(setVerdict).catch(() => setVerdict(null));
  }, [id]);
  if (a === false) return <p className="muted">{L("This alert is no longer on the public feed.")}</p>;
  if (!a) return <p className="muted">{L("Loading…")}</p>;
  return (
    <>
      <header className="pane-head"><h1>{(deskLang() === "fr" && a.title_fr) || a.title}</h1></header>
      <div className="cards">
        <section className="card wide"><h3>English</h3><p>{a.body_en}</p></section>
        {a.body_fr && <section className="card wide"><h3>Français</h3><p>{a.body_fr}</p></section>}
        <section className="card wide"><h3>{L("Record and proof")}</h3>
          <dl className="detail-grid">
            <div><dt>{L("Id")}</dt><dd className="mono">{a.id}</dd></div><div><dt>{L("Published")}</dt><dd className="mono">{when(a.created)}</dd></div>
            <div><dt>{L("Campaign")}</dt><dd>{a.campaign_id ? <button className="link mono" onClick={() => go({ name: "dossier", id: a.campaign_id })}>{String(a.campaign_id).slice(-6)} ›</button> : "–"}</dd></div>
            <div><dt>{L("Contract")}</dt><dd className="mono">{a.contract_id || "–"}</dd></div>
            <div><dt>{L("Hash")}</dt><dd className="mono">{a.hash || "–"}</dd></div><div><dt>{L("Previous hash")}</dt><dd className="mono">{a.prev_hash || "–"}</dd></div>
            <div><dt>{L("Signature")}</dt><dd className="mono">{a.signature || "–"}</dd></div>
            <div><dt>{L("Verification")}</dt><dd>{verdict ? (verdict.valid === false ? <span className="error">{L("Does not verify")}</span> : <span className="sig">{L("✓ verifies")}</span>) : "–"}</dd></div>
          </dl>
          {(a.numbers || []).length > 0 && <p>{L("Numbers:")} {a.numbers.map((n: string) => <button key={n} className="link mono" onClick={() => go({ name: "number", code: n })}>{n}</button>)}</p>}
        </section>
      </div>
    </>
  );
}

// The administrator desk: only an account with the admin role sees it, and the server checks the role again on every call.
const SETTING_LABELS: [string, string, string][] = [
  ["check_keep_days", "Keep saved checks (days)", "After this, a check is counted into monthly totals, archived and removed from the live database and the campaign graph."],
  ["archive_keep_days", "Keep the compressed archive (days)", "Extra time the archive stays after the live period. 0 means no archive: old checks are deleted outright."],
  ["answer_keep_days", "Keep the answer cache (days)", "Cached answers make a repeated message instant."],
  ["alert_show_days", "Show an alert on the public page (days)", "Older alerts leave the page but stay in the signed log, so their proof still verifies."],
];

// the new-account form starts, and starts again after each account, from this
const EMPTY_PERSON = { email: "", name: "", org: "", password: "", role: "operator" };

function AdminView({ token, guard, notify, go }: { token: string; guard: G; notify: (m: string) => void; go: Go }) {
  const [ov, setOv] = useState<any>(null);
  const [alerts, setAlerts] = useState<any[]>([]);
  const [form, setForm] = useState<Record<string, number>>({});
  const [msg, setMsg] = useState("");
  const [preview, setPreview] = useState<any>(null);
  const [delId, setDelId] = useState("");
  const [people, setPeople] = useState<any[]>([]);
  const [np, setNp] = useState(EMPTY_PERSON);
  const [orgs, setOrgs] = useState<{ operator: { key: string; name: string }[]; regulator: string[]; analyst: string[] } | null>(null);
  const [orgPick, setOrgPick] = useState("");
  const [orgOther, setOrgOther] = useState("");
  useEffect(() => { guard(api.adminOrganisations(token)).then(setOrgs).catch(() => {}); }, [token]);
  const orgValue = np.role === "analyst" ? "CheckAm" : orgPick === "__other" ? (np.role === "operator" ? `Other: ${orgOther.trim()}` : orgOther.trim()) : orgPick;
  const [editing, setEditing] = useState<string | null>(null);
  const [ed, setEd] = useState({ name: "", org: "", password: "" });
  const load = () => {
    guard(api.adminOverview(token)).then((x) => { setOv(x); setForm(x.settings); }).catch(() => setMsg(L("Could not load. Are you signed in as the administrator?")));
    guard(api.adminAlerts(token)).then((x) => setAlerts(x.alerts)).catch(() => {});
    guard(api.adminAnalysts(token)).then((x) => setPeople(x.analysts)).catch(() => {});
  };
  useEffect(load, [token]);
  const say = (m: string) => { setMsg(m); notify(m); };
  const saveSettings = () => guard(api.adminSettings(token, form)).then(() => { say(L("Settings saved.")); load(); }).catch((e) => say(e.message || L("Could not save")));
  const dry = () => guard(api.adminRetention(token, true)).then(setPreview).catch((e) => say(e.message));
  const run = () => {
    if (!window.confirm(L("Archive and delete everything older than the keep period? This cannot be undone, apart from the compressed archive."))) return;
    guard(api.adminRetention(token, false)).then((r) => { say(L("Cleanup done: {a:check|checks} archived, {b} removed.", { a: r.archived ?? 0, b: r.deleted?.checks ?? 0 })); setPreview(null); load(); }).catch((e) => say(e.message));
  };
  const retract = (a: any) => {
    const reason = window.prompt(L("Why take down “{title}”? (kept in the admin log)", { title: a.title }), "");
    if (reason === null) return;
    guard(api.adminRetract(token, a.id, reason)).then(() => { say(L("Alert taken off the public page. The signed record is kept.")); load(); }).catch((e) => say(e.message));
  };
  const restore = (a: any) => guard(api.adminRestore(token, a.id)).then(() => { say(L("Alert is public again.")); load(); }).catch((e) => say(e.message));
  const del = () => {
    if (!window.confirm(L("Delete check {id} everywhere (database, signed answer, review flags, campaign graph)?", { id: delId }))) return;
    guard(api.adminDeleteCheck(token, delId.trim())).then((r) => { say(L("Deleted: {a:check|checks}, {b:signed answer|signed answers}, {c:flag|flags}.", { a: r.checks, b: r.receipts, c: r.flags })); setDelId(""); load(); }).catch((e) => say(e.message || L("Could not delete")));
  };
  const addPerson = () => guard(api.adminAddAnalyst(token, { ...np, org: orgValue })).then((r: any) => { setShown({ email: np.email, code: r.setup_code }); say(L("Account created for {email}. Hand over the set-up code shown below: it appears only once.", { email: np.email })); setNp(EMPTY_PERSON); setOrgPick(""); setOrgOther(""); load(); }).catch((e) => say(e.message || L("Could not create the account (password needs 12 characters or more)")));
  const saveEdit = (email: string) => {
    const body: Record<string, string> = { email, name: ed.name, org: ed.org };
    if (ed.password) body.password = ed.password;
    guard(api.adminUpdateAnalyst(token, body)).then(() => { say(L(ed.password ? "Updated {email} and changed the password." : "Updated {email}.", { email })); setEditing(null); load(); }).catch((e) => say(e.message || L("Could not update (a new password needs 12 characters or more).")));
  };
  const [shown, setShown] = useState<{ email: string; code: string; reset?: boolean } | null>(null);
  const resetCode = (email: string) => {
    if (!window.confirm(L("Issue a password reset code for {email}? It works once, lasts one day, and the person also needs their authenticator.", { email }))) return;
    guard(api.adminResetCode(token, email)).then((r) => { setShown({ email, code: r.reset_code, reset: true }); say(L("Reset code issued. It appears only once.")); }).catch((e) => say(e.message || L("Could not issue a code.")));
  };
  const newCode = (email: string) => {
    if (!window.confirm(L("Issue a new set-up code for {email}? Their current phone stops working at once.", { email }))) return;
    guard(api.adminSetupCode(token, email)).then((r) => { setShown({ email, code: r.setup_code }); say(L("New set-up code issued. It appears only once.")); }).catch((e) => say(e.message || L("Could not issue a code.")));
  };
  const removePerson = (email: string) => {
    if (!window.confirm(L("Remove the account {email}? They will no longer be able to sign in.", { email }))) return;
    guard(api.adminRemoveAnalyst(token, email)).then(() => { say(L("Removed {email}.", { email })); load(); }).catch((e) => say(e.message));
  };
  const [backing, setBacking] = useState(false);
  const backupNow = () => {
    setBacking(true);
    guard(api.adminBackup(token)).then((r) => { say(L("Copy made: {n:check|checks}, opened again and whole.", { n: r.checks ?? 0 })); load(); }).catch((e) => say(e.message)).finally(() => setBacking(false));
  };
  const download = async (name: string, from = "archive") => {
    const r = await fetch(`/admin/${from}/${name}`, { headers: { Authorization: `Bearer ${token}` } });
    if (!r.ok) return say(L("Could not download that file."));
    const a = document.createElement("a");
    a.href = URL.createObjectURL(await r.blob());
    a.download = name;
    a.click();
    URL.revokeObjectURL(a.href);
  };
  if (!ov) return <p className="muted">{msg || L("Loading administration…")}</p>;
  const c = ov.counts;
  return (
    <>
      <header className="pane-head"><h1>{L("Administration")}</h1><p className="muted">{L("Only this account can change retention, take alerts down or delete a check. Every action is written to the log at the bottom.")}</p></header>
      {msg && <p className="note" role="status">{msg}</p>}
      {(ov.warnings ?? []).map((w: string) => <p key={w} className="error" role="alert">{said(w)}</p>)}

      <section className="card wide">
        <h3>{L("What is stored")}</h3>
        <div className="adm-tiles">
          {([[L("Saved checks"), c.checks], [L("Archived checks (counted)"), c.archived_checks], [L("Cached answers"), c.answers_cached], [L("Open review flags"), c.flags_open],
            [L("Published alerts"), c.alerts], [L("Taken down"), c.alerts_hidden], [L("Analyst accounts"), c.analysts]] as [string, number][]).map(([k, v]) => (
            <div key={k}><b>{num(v)}</b><span>{k}</span></div>
          ))}
        </div>
        <p className="muted small">{ov.engine ? L("Campaign graph: {n:observation|observations}, {m:link|links}.", { n: num(ov.engine.observations), m: num(ov.engine.edges) }) : L("Campaign graph: not reachable.")}</p>
      </section>

      <section className="card wide">
        <h3>{L("Retention")}</h3>
        <div className="adm-form">
          {SETTING_LABELS.map(([k, label, help]) => (
            <label key={k} className="field"><span>{L(label)}</span>
              <input type="number" min={0} value={form[k] ?? ""} onChange={(e) => setForm({ ...form, [k]: Number(e.target.value) })} />
              <small className="muted">{L(help)}</small></label>
          ))}
        </div>
        <div className="row">
          <button className="primary inline" title={L("Save the retention periods above")} onClick={saveSettings}>{L("Save settings")}</button>
          <button className="ghost" title={L("Shows what the cleanup would archive and delete, without changing anything")} onClick={dry}>{L("Preview the cleanup")}</button>
          <button className="ghost danger" title={L("Archives and deletes everything older than the keep period, now. It also runs by itself every day.")} onClick={run}>{L("Run the cleanup now")}</button>
        </div>
        {preview && <p className="mono small">{L("Would archive {n:check|checks}. Would remove: {list}. Nothing has changed yet.", { n: preview.checks_due, list: Object.entries(preview.would_delete).map(([k, v]) => `${v} ${L(k.replace(/_/g, " "))}`).join(", ") })}</p>}
        {ov.last_retention && <p className="muted small">{L("Last cleanup {d} by {who}: {a} archived, {b} removed.", { d: when(ov.last_retention.at), who: L(ov.last_retention.by), a: ov.last_retention.archived ?? 0, b: ov.last_retention.deleted?.checks ?? 0 })}</p>}
        <h4>{L("Archive files")}</h4>
        {ov.archive.length === 0 ? <p className="muted small">{L("None yet.")}</p> : (
          <ul className="adm-list">{ov.archive.map((f: any) => (
            <li key={f.name}><span className="mono">{f.name}</span><span className="muted small">{(f.bytes / 1024).toFixed(1)} KB</span><button className="link small" onClick={() => download(f.name)}>{L("Download")}</button></li>
          ))}</ul>
        )}
      </section>

      <section className="card wide">
        <h3>{L("Backups")}</h3>
        <p className="muted small">{L("A locked copy of everything is made every day, opened again to prove it works, and kept 14 days. Download one now and then: a copy on the same server does not survive the loss of that server. It opens only with CHECKAM_SECRET, so keep that in a password manager.")}</p>
        {!ov.backups.secret_set && <p className="error" role="alert">{L("CHECKAM_SECRET is not set on this server. The key is then kept on the same disk as the copies, and is lost with it.")}</p>}
        {ov.backups.last && <p className="small">{L("Last copy {d} UTC: {n:check|checks}, {f:file|files}, opened and whole.", { d: when(ov.backups.last.at), n: num(ov.backups.last.checks ?? 0), f: ov.backups.last.files })}{ov.backups.last.cloud ? " " + L("It is also in the cloud store.") : ""}</p>}
        <div className="row"><button className="ghost" disabled={backing} title={L("Make one copy now and open it again to prove it works")} onClick={backupNow}>{backing ? L("Making a copy…") : L("Back up now")}</button></div>
        {ov.backups.copies.length > 0 && <ul className="adm-list">{ov.backups.copies.map((f: any) => (
          <li key={f.name}><span className="mono">{f.name}</span><span className="muted small">{(f.bytes / 1048576).toFixed(2)} MB</span><button className="link small" onClick={() => download(f.name, "backup")}>{L("Download")}</button></li>
        ))}</ul>}
      </section>

      <section className="card wide">
        <h3>{L("Published alerts")}</h3>
        <p className="muted small">{L("Taking an alert down removes it from the public page. The signed record stays in the log, so the chain still verifies.")}</p>
        <ul className="adm-list">{alerts.map((a) => (
          <li key={a.id}>
            <span><b>{a.title}</b> <span className="muted small">{day(a.created)}{a.title_fr ? "" : ` · ${L("no French title")}`}{a.hidden ? ` · ${L("taken down")}${a.reason ? `: ${a.reason}` : ""}` : ""}</span></span>
            {a.hidden ? <button className="link small" title={L("Show this alert on the public page again")} onClick={() => restore(a)}>{L("Restore")}</button> : <button className="link small" title={L("Remove this alert from the public page. The signed record stays.")} onClick={() => retract(a)}>{L("Take down")}</button>}
          </li>
        ))}</ul>
      </section>

      <section className="card wide">
        <h3>{L("Accounts")}</h3>
        <ul className="adm-list">{people.map((p) => (
          <li key={p.email} className="acct">
            <span><b>{p.name}</b> <span className="muted small">{p.email} · {p.org || L("no organisation")} · {L(ROLE_LABEL[p.role] ?? p.role)}</span></span>
            <span className="acct-actions">
              <button className="link small" title={L("Change the name, the organisation or the password")} onClick={() => { setEditing(editing === p.email ? null : p.email); setEd({ name: p.name, org: p.org || "", password: "" }); }}>{editing === p.email ? L("Close") : L("Edit")}</button>
              {p.role === "admin" ? <span className="muted small">{L("set on the host")}</span> : <><button className="link small" title={L("Give this person a new set-up code for their authenticator. Use it when they lose their phone.")} onClick={() => newCode(p.email)}>{L("New set-up code")}</button> <button className="link small" title={L("For a forgotten password: a one-time code the person uses together with their authenticator.")} onClick={() => resetCode(p.email)}>{L("Reset password")}</button> <button className="link small" title={L("Remove this account. They can no longer sign in.")} onClick={() => removePerson(p.email)}>{L("Remove")}</button></>}
            </span>
            {editing === p.email && (
              <div className="acct-edit">
                <label className="field"><span>{L("Name")}</span><input value={ed.name} onChange={(e) => setEd({ ...ed, name: e.target.value })} /></label>
                <label className="field"><span>{L("Organisation")}</span><input value={ed.org} onChange={(e) => setEd({ ...ed, org: e.target.value })} /></label>
                <label className="field"><span>{L("New password (leave empty to keep the current one)")}</span><input type="password" value={ed.password} onChange={(e) => setEd({ ...ed, password: e.target.value })} autoComplete="new-password" /></label>
                <button className="primary inline" disabled={!ed.name || (ed.password.length > 0 && ed.password.length < 12)} onClick={() => saveEdit(p.email)}>{L("Save changes")}</button>
                {ed.password.length > 0 && ed.password.length < 12 && <small className="muted">{L("{n} of 12 characters", { n: ed.password.length })}</small>}
              </div>
            )}
          </li>
        ))}</ul>
        <h4>{L("Add an analyst")}</h4>
        <div className="adm-form">
          <label className="field"><span>{L("Work email")}</span><input value={np.email} onChange={(e) => setNp({ ...np, email: e.target.value })} autoComplete="off" /></label>
          <label className="field"><span>{L("Name")}</span><input value={np.name} onChange={(e) => setNp({ ...np, name: e.target.value })} /></label>
          <label className="field"><span>{L("Kind of account")}</span>
            <select value={np.role} onChange={(e) => { setNp({ ...np, role: e.target.value }); setOrgPick(""); setOrgOther(""); }}>
              <option value="operator">{L("Operator fraud team (sees only its own network)")}</option>
              <option value="regulator">{L("Authority (sees every operator, can publish national alerts)")}</option>
              <option value="analyst">{L("CheckAm desk analyst (sees and does everything except administration)")}</option>
            </select>
          </label>
          {np.role !== "analyst" && <label className="field"><span>{np.role === "operator" ? L("Operator") : L("Authority")}</span>
            <select value={orgPick} onChange={(e) => setOrgPick(e.target.value)}>
              <option value="">{L("Choose…")}</option>
              {np.role === "operator" ? orgs?.operator.filter((o) => o.key !== "other").map((o) => <option key={o.key} value={o.name}>{o.name}</option>) : orgs?.regulator.map((o) => <option key={o} value={o}>{o}</option>)}
              <option value="__other">{L("Other (type its name)")}</option>
            </select>
          </label>}
          {np.role !== "analyst" && orgPick === "__other" && <label className="field"><span>{L(np.role === "operator" ? "Name of the operator" : "Name of the authority")}</span><input value={orgOther} onChange={(e) => setOrgOther(e.target.value)} maxLength={60} /></label>}
          <label className="field"><span>{L("Password (12 characters or more)")}</span><input type="password" value={np.password} onChange={(e) => setNp({ ...np, password: e.target.value })} autoComplete="new-password" /></label>
        </div>
        <button className="primary inline" disabled={!np.email || !np.name || np.password.length < 12 || (np.role !== "analyst" && (!orgPick || (orgPick === "__other" && orgOther.trim().length < 2)))} onClick={addPerson}>{L("Create account")}</button>
        {shown && <div className="note-box" role="status"><p><b>{L(shown.reset ? "Password reset code for {email}:" : "Set-up code for {email}:", { email: shown.email })}</b> <span className="mono">{shown.code}</span></p><p className="muted small">{shown.reset ? L("Give it to that person only, in person or by a call, never by email. It works once and expires after one day. They also need a code from their authenticator app, so the code alone is useless to anyone else. The old password and every open session stop working when they use it.") : L("Give it to that person only, by a different channel from the password. It is shown once, works once and expires after three days. Without it they cannot add the authenticator.")}</p><button className="link small" onClick={() => setShown(null)}>{L("Done, hide it")}</button></div>}
        {(!np.email || !np.name || np.password.length < 12) && <p className="muted small">{!np.email ? L("Enter the work email.") : !np.name ? L("Enter the name.") : L("The password needs 12 characters or more ({n} so far).", { n: np.password.length })}</p>}
      </section>

      <section className="card wide">
        <h3>{L("Delete one check")}</h3>
        <p className="muted small">{L("Removes it from the database, its signed answer, any review flags and the campaign graph.")}</p>
        <div className="row">
          <input value={delId} onChange={(e) => setDelId(e.target.value)} placeholder="C-1a2b3c4d" aria-label={L("Check id")} />
          <button className="ghost danger" disabled={!/^C-[0-9a-f]{8,16}$/.test(delId.trim())} onClick={del}>{L("Delete")}</button>
        </div>
      </section>

      <SealedDetails token={token} guard={guard} go={go} onDone={load} />

      <AdminLog audit={ov.audit} />
    </>
  );
}
