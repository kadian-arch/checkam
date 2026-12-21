// The door and the frame of the workspace: the sign-in screens, the side menu and the bar at the top.
import { createContext, useContext, useEffect, useRef, useState, type FormEvent, type ReactNode } from "react";
import { api, type LoginResult, type PublicStats } from "./api";
import { L, deskLang, num, setDeskLang } from "./desk";
import Logo from "./Logo";
import { useTheme } from "./theme";

export const ROLE_LABEL: Record<string, string> = { admin: "Administrator", analyst: "CheckAm desk", regulator: "Authority", operator: "Operator fraud team", judge: "Judge" };
export type Session = { token: string; name: string; org: string; role: string };
export type Filter = { flagged?: boolean; scamType?: string; number?: string; operator?: string };
export type View = { name: "overview" } | { name: "campaigns" } | { name: "dossier"; id: string } | { name: "checks"; filter?: Filter } | { name: "memory" } | { name: "alerts" } | { name: "admin" } | { name: "watchlist" } | { name: "oversight" } | { name: "reports" } | { name: "contributions" } | { name: "feedback"; id?: string } | { name: "notifications" }
  | { name: "check"; id: string } | { name: "number"; code: string } | { name: "alert"; id: string };
export type Go = (v: View) => void;

const ICON: Record<string, string> = {
  overview: "M4 13h6V4H4z M14 20h6v-9h-6z M4 20h6v-3H4z M14 7h6V4h-6z",
  campaigns: "M6 8a2 2 0 1 0 0-4 2 2 0 0 0 0 4z M18 10a2 2 0 1 0 0-4 2 2 0 0 0 0 4z M9 20a2 2 0 1 0 0-4 2 2 0 0 0 0 4z M8 6.4l8 1.2 M6.6 8l1.8 8 M16.6 9.6l-6 6.8",
  checks: "M4 5h16v11H9l-5 4z M8 9h8 M8 12h5",
  oversight: "M5 21V9 M12 21V4 M19 21v-8 M3 21h18",
  watchlist: "M2.5 12S6 5.5 12 5.5 21.5 12 21.5 12 18 18.5 12 18.5 2.5 12 2.5 12z M12 15a3 3 0 1 0 0-6 3 3 0 0 0 0 6z",
  memory: "M9 12l2 2 4-5 M12 3l7.5 3v5.5c0 4.6-3.1 7.7-7.5 9.5-4.4-1.8-7.5-4.9-7.5-9.5V6z",
  alerts: "M4 10v4h3l8 4V6L7 10z M18.5 9.5a4 4 0 0 1 0 5",
  reports: "M6 3h8l4 4v14H6z M14 3v4h4 M9 12h6 M9 16h6",
  contributions: "M12 20s-7.5-4.4-7.5-10A4.2 4.2 0 0 1 12 7.4 4.2 4.2 0 0 1 19.5 10c0 5.600-7.5 10-7.5 10z",
  feedback: "M4 4h16v12H8l-4 4z M9 10h.01 M12 10h.01 M15 10h.01",
  admin: "M12 15a3 3 0 1 0 0-6 3 3 0 0 0 0 6z M12 2.5v3 M12 18.500v3 M2.500 12h3 M18.500 12h3 M5.300 5.300l2.100 2.100 M16.600 16.600l2.100 2.100 M5.300 18.700l2.100-2.100 M16.600 7.400l2.100-2.100",
  bell: "M6 17V11a6 6 0 0 1 12 0v6l2 2H4z M10 21h4",
  menu: "M4 7h16 M4 12h16 M4 17h16",
  close: "M6 6l12 12 M18 6L6 18",
  sun: "M12 8a4 4 0 1 0 0 8a4 4 0 1 0 0-8 M12 2v2 M12 20v2 M4.9 4.9l1.4 1.4 M17.7 17.7l1.4 1.4 M2 12h2 M20 12h2 M4.9 19.1l1.4-1.4 M17.7 6.3l1.4-1.4",
  moon: "M20 14.5A8 8 0 0 1 9.5 4a8 8 0 1 0 10.5 10.5z",
  find: "M11 18a7 7 0 1 0 0-14 7 7 0 0 0 0 14z M16 16l4.500 4.500",
  eye: "M2.500 12S6 5.500 12 5.500 21.500 12 21.500 12 18 18.500 12 18.500 2.500 12 2.500 12z M12 15a3 3 0 1 0 0-6 3 3 0 0 0 0 6z",
  eyeoff: "M4 4l16 16 M9.500 5.900A9 9 0 0 1 12 5.500c6 0 9.500 6.500 9.500 6.500a16 16 0 0 1-2.600 3.300 M6.200 7.700A15.500 15.500 0 0 0 2.500 12S6 18.500 12 18.500a9 9 0 0 0 4-1 M10 10a3 3 0 0 0 4 4",
  out: "M10 4H5v16h5 M14 8l4 4-4 4 M18 12H9",
  mail: "M3.500 6.500h17v11h-17z M4 7l8 6 8-6",
  lock: "M6.500 10.500h11v9h-11z M8.500 10.500V8a3.500 3.500 0 0 1 7 0v2.500 M12 14v2",
  shield: "M12 3l7 3v5c0 4.500-3 8-7 10-4-2-7-5.500-7-10V6z M9 12l2 2 4-4",
};
export const Ic = ({ name }: { name: string }) => <svg className="ic" viewBox="0 0 24 24" aria-hidden="true" focusable="false"><path d={ICON[name]} /></svg>;

/** English or French, as two named choices, so the one in use is always visible. */
export function ThemeSwitch({ use, text = false }: { use?: [string, () => void]; text?: boolean }) {
  const own = useTheme();
  const [theme, toggle] = use ?? own;
  const say = theme === "light" ? L("Dark mode") : L("Light mode");
  const icon = <Ic name={theme === "light" ? "moon" : "sun"} />;
  return text ? <button type="button" onClick={toggle}>{icon}{say}</button>
    : <button type="button" className="icon-btn" aria-label={say} title={say} onClick={toggle}>{icon}</button>;
}

export function LangSwitch() {
  const now = deskLang();
  return (
    <div className="langs" role="group" aria-label={L("Language")}>
      {([["en", "English"], ["fr", "Français"]] as const).map(([k, name]) => (
        <button key={k} type="button" lang={k} title={name} aria-label={name} aria-pressed={now === k} onClick={() => setDeskLang(k)}>{k.toUpperCase()}</button>
      ))}
    </div>
  );
}

// the picture beside the form: separate reports, then the links that make them one campaign
const DOTS: [number, number, number][] = [[60, 70, 4], [150, 40, 3], [420, 60, 4], [485, 150, 3], [70, 250, 3], [455, 300, 4], [130, 340, 4], [365, 350, 3], [30, 160, 3], [300, 30, 3]];
const HIT: [number, number][] = [[255, 190], [160, 145], [345, 120], [375, 225], [275, 290], [165, 250]];
const JOIN: [number, number][] = [[0, 1], [0, 2], [0, 3], [0, 4], [0, 5], [1, 5], [2, 3]];
const still = () => typeof matchMedia !== "undefined" && matchMedia("(prefers-reduced-motion: reduce)").matches;

/** Reports arriving one by one and joining into a campaign, replayed every few seconds; it leans toward the pointer on a desktop. */
function Web() {
  const [round, setRound] = useState(0);
  const [joined, setJoined] = useState(still() ? HIT.length - 1 : 0);
  useEffect(() => {
    if (still()) return;
    const t = window.setInterval(() => setJoined((n) => {
      if (n >= HIT.length + 2) { setRound((r) => r + 1); return 0; }
      return n + 1;
    }), 900);
    return () => window.clearInterval(t);
  }, []);
  const linked = Math.min(joined, HIT.length - 1);
  return (
    <div className="web-wrap">
      <svg className="web" viewBox="0 0 520 380" aria-hidden="true" focusable="false" key={round}>
        <g className="web-far">{DOTS.map(([x, y, r], i) => <circle key={i} className="far" cx={x} cy={y} r={r} style={{ animationDelay: `${i * 0.35}s` }} />)}</g>
        <g className="web-near">
          {JOIN.map(([a, b], i) => (Math.max(a, b) <= linked ? <line key={i} pathLength={1} x1={HIT[a][0]} y1={HIT[a][1]} x2={HIT[b][0]} y2={HIT[b][1]} /> : null))}
          {linked >= 2 && <circle className="ring" cx={255} cy={190} r={26} />}
          {HIT.map(([x, y], i) => (i <= linked ? <circle key={i} className={`near${i === linked && i ? " fresh" : ""}`} cx={x} cy={y} r={i ? 7 : 12} /> : null))}
        </g>
      </svg>
      <p className="web-tag" aria-hidden="true"><i />{linked < 1 ? L("One report") : L("{n:report|reports}, one campaign", { n: linked + 1 })}</p>
    </div>
  );
}

/** The public figures, live from the site: what the workspace is built on. */
function Pulse() {
  const [s, setS] = useState<PublicStats | null>(null);
  const [shown, setShown] = useState(0);
  useEffect(() => { api.publicStats().then(setS).catch(() => setS(null)); }, []);
  useEffect(() => {
    if (!s) return;
    if (still()) { setShown(1); return; }
    let f = 0;
    const t = window.setInterval(() => { f = Math.min(1, f + 0.05); setShown(f); if (f >= 1) window.clearInterval(t); }, 30);
    return () => window.clearInterval(t);
  }, [s]);
  if (!s) return null;
  const items: [number | null | undefined, string][] = [[s.checks, "checks made"], [s.flagged, "flagged as scam or risky"], [s.evidence, "documented scams behind every answer"], [s.alerts, "public alerts"]];
  return (
    <dl className="pulse-row" aria-label={L("Live from checkam.me")}>
      {items.filter(([v]) => typeof v === "number" && v > 0).map(([v, label]) => (
        <div key={label}><dt>{L(label)}</dt><dd>{num(Math.round((v as number) * shown))}</dd></div>
      ))}
    </dl>
  );
}

function Secret({ label, value, set, auto, hint }: { label: string; value: string; set: (v: string) => void; auto: string; hint?: string }) {
  const [seen, setSeen] = useState(false);
  const [caps, setCaps] = useState(false);
  return (
    <label className="field"><span>{label}</span>
      <span className="secret">
        <input type={seen ? "text" : "password"} value={value} onChange={(e) => set(e.target.value)} onKeyUp={(e) => setCaps(e.getModifierState?.("CapsLock") ?? false)} autoComplete={auto} required />
        <button type="button" onClick={() => setSeen(!seen)} aria-label={seen ? L("Hide the password") : L("Show the password")} title={seen ? L("Hide the password") : L("Show the password")}><Ic name={seen ? "eyeoff" : "eye"} /></button>
      </span>
      {(caps || hint) && <small className="muted">{caps ? L("Caps Lock is on.") : hint}</small>}
    </label>
  );
}

type Step = "password" | "setupcode" | "setup" | "code" | "recovery" | "reset";

export function Login({ onIn }: { onIn: (s: Session) => void }) {
  const [email, setEmail] = useState("");
  const [pw, setPw] = useState("");
  const [err, setErr] = useState("");
  const [tries, setTries] = useState(0);
  const [busy, setBusy] = useState(false);
  const [step, setStep] = useState<Step>("password");
  const [rc, setRc] = useState({ reset_code: "", second_code: "", new_password: "" });
  const [done, setDone] = useState("");
  const [challenge, setChallenge] = useState("");
  const [code, setCode] = useState("");
  const [lost, setLost] = useState(false);
  const [key, setKey] = useState<{ secret: string; uri: string } | null>(null);
  const [saved, setSaved] = useState<{ session: Session; codes: string[] } | null>(null);
  const [copied, setCopied] = useState("");
  const [qr, setQr] = useState("");
  // the QR code is made in the browser from the key; it is loaded only on this screen
  useEffect(() => { if (key) import("qrcode").then((m) => m.toDataURL(key.uri, { margin: 1, width: 220 })).then(setQr).catch(() => setQr("")); }, [key]);
  const session = (r: LoginResult): Session => ({ token: r.token ?? "", name: r.analyst?.name ?? "", org: r.analyst?.org ?? "", role: r.analyst?.role ?? "" });
  const run = async (f: () => Promise<void>, fallback: string) => {
    setBusy(true);
    setErr("");
    try { await f(); } catch (e) { setTries((n) => n + 1); setErr(e instanceof TypeError ? "CheckAm cannot be reached. Check your connection and try again." : (e as Error).message || fallback); } finally { setBusy(false); }
  };
  const to = (next: Step) => { setStep(next); setErr(""); setCode(""); setLost(false); };
  const restart = () => { to("password"); setPw(""); };
  const copy = (what: string, text: string) => { navigator.clipboard?.writeText(text).then(() => setCopied(what)).catch(() => {}); };

  const password = () => run(async () => {
    const r = await api.login(email, pw);
    if (r.token) return onIn(session(r));
    setDone("");
    setChallenge(r.challenge ?? "");
    setCode("");
    if (r.step === "setup" && r.setup_code_required) return setStep("setupcode");
    if (r.step === "setup") setKey(await api.twofaStart(r.challenge ?? ""));
    setStep(r.step === "setup" ? "setup" : "code");
  }, "Could not sign in.");
  const withSetupCode = () => run(async () => { setKey(await api.twofaStart(challenge, code.trim())); setCode(""); setStep("setup"); }, "That set-up code is not right. Ask your administrator for a new one.");
  const second = (typed = code) => run(async () => {
    if (step === "setup") {
      const r = await api.twofaSetup(challenge, typed);
      setSaved({ session: session(r), codes: r.recovery_codes ?? [] });
      setStep("recovery");
    } else onIn(session(await api.twofaVerify(challenge, typed)));
  }, "That code did not work.");
  const reset = () => run(async () => {
    await api.resetPassword({ email, ...rc });
    setDone("Your password is changed. Sign in with the new one.");
    setRc({ reset_code: "", second_code: "", new_password: "" });
    restart();
  }, "Those details are not right. Ask your administrator for a new reset code.");
  const send = (f: () => void) => (e: FormEvent) => { e.preventDefault(); if (!busy) f(); };
  // six digits are the whole answer, so the last one signs in without a press
  const digits = (v: string) => { const d = v.replace(/\D/g, "").slice(0, 6); setCode(d); if (d.length === 6 && !busy) second(d); };

  const grouped = (key?.secret.match(/.{1,4}/g) ?? []).join(" ");
  const stage = step === "password" || step === "reset" ? 0 : 1;
  const problem = err && <p className="gate-err" role="alert" key={err + tries}>{L(err)}</p>;
  const six = (
    <label className="field"><span>{L("6-digit code")}</span>
      <input className="six" value={code} onChange={(e) => digits(e.target.value)} inputMode="numeric" autoComplete="one-time-code" placeholder="••••••" required autoFocus /></label>
  );
  return (
    <div className="gate">
      <aside className="gate-art" onPointerMove={(e) => {
        if (e.pointerType !== "mouse" || still()) return;
        const r = e.currentTarget.getBoundingClientRect();
        e.currentTarget.style.setProperty("--px", ((e.clientX - r.left) / r.width - 0.5).toFixed(3));
        e.currentTarget.style.setProperty("--py", ((e.clientY - r.top) / r.height - 0.5).toFixed(3));
      }}>
        <a className="brand" href="/"><Logo size={34} /><span>Check<b>Am</b> <small>Intel</small></span></a>
        <Web />
        <div className="gate-say">
          <h1>{L("See the campaign,")}<br /><em>{L("not just the message.")}</em></h1>
          <p>{L("One report is a message. Twenty that share a number are a campaign. The workspace links them, shows the evidence behind every link and lets your team act.")}</p>
          <Pulse />
        </div>
      </aside>
      <div className="gate-side">
        <div className="gate-top"><a className="link small" href="/">← {L("Back to CheckAm")}</a><span className="gate-tools"><ThemeSwitch /><LangSwitch /></span></div>
        <main className="gate-box" key={step}>
          {step !== "reset" && step !== "recovery" && (
            <ol className="gate-steps" aria-label={L("Sign-in steps")}>
              {["Password", "Second step"].map((x, i) => <li key={x} className={i < stage ? "past" : i === stage ? "now" : ""} aria-current={i === stage ? "step" : undefined}><i>{i < stage ? "✓" : i + 1}</i>{L(x)}</li>)}
            </ol>
          )}
          {step === "password" && (
            <form onSubmit={send(password)}>
              <h2>{L("Sign in to the workspace")}</h2>
              <p className="muted">{L("For verified operators, authorities and fraud teams.")}</p>
              {done && <p role="status" className="gate-ok">{L(done)}</p>}
              <label className="field with-ic"><span>{L("Work email")}</span><Ic name="mail" /><input type="email" value={email} onChange={(e) => setEmail(e.target.value)} autoComplete="username" placeholder={L("name@organisation.cm")} required autoFocus /></label>
              <Secret label={L("Password")} value={pw} set={setPw} auto="current-password" />
              {problem}
              <button className={`primary${busy ? " is-busy" : ""}`} disabled={busy}>{busy && <i className="spin" aria-hidden="true" />}{busy ? L("Signing in…") : L("Continue")}</button>
              <p className="gate-foot"><button type="button" className="link" onClick={() => { to("reset"); setDone(""); }}>{L("Forgot your password?")}</button>
                <span className="muted">{L("No account yet? Your CheckAm administrator opens one for you.")}</span></p>
            </form>
          )}
          {step === "reset" && (
            <form onSubmit={send(reset)}>
              <h2>{L("Reset your password")}</h2>
              <p className="muted">{L("Your administrator gives you a one-time reset code in person or by a call. You also need your authenticator app or a recovery code.")}</p>
              <label className="field with-ic"><span>{L("Work email")}</span><Ic name="mail" /><input type="email" value={email} onChange={(e) => setEmail(e.target.value)} autoComplete="username" required /></label>
              <label className="field"><span>{L("Reset code")}</span><input className="mono" value={rc.reset_code} onChange={(e) => setRc({ ...rc, reset_code: e.target.value })} autoComplete="off" placeholder="xxxx-xxxx-xxxx-xxxx" required /></label>
              <label className="field"><span>{L("Authenticator code or recovery code")}</span><input className="mono" value={rc.second_code} onChange={(e) => setRc({ ...rc, second_code: e.target.value })} autoComplete="one-time-code" /></label>
              <Secret label={L("New password")} value={rc.new_password} set={(v) => setRc({ ...rc, new_password: v })} auto="new-password"
                hint={rc.new_password.length >= 12 ? L("Long enough.") : L("{n} of 12 characters", { n: rc.new_password.length })} />
              {problem}
              <button className="primary" disabled={busy || rc.new_password.length < 12 || rc.reset_code.length < 10}>{busy ? L("Checking…") : L("Change my password")}</button>
              <p className="gate-foot"><button type="button" className="link" onClick={() => to("password")}>← {L("Back to sign-in")}</button></p>
            </form>
          )}
          {step === "setupcode" && (
            <form onSubmit={send(withSetupCode)}>
              <h2>{L("Your set-up code")}</h2>
              <p className="muted">{L("Your administrator gave you a one-time code for this account. It lets you add CheckAm to your authenticator app, works once and expires after three days.")}</p>
              <label className="field"><span>{L("Set-up code")}</span><input className="mono" value={code} onChange={(e) => setCode(e.target.value)} autoComplete="off" maxLength={20} placeholder="xxxx-xxxx-xxxx" required autoFocus /></label>
              {problem}
              <button className="primary" disabled={busy || code.trim().length < 10}>{busy ? L("Checking…") : L("Continue")}</button>
              <p className="gate-foot"><button type="button" className="link" onClick={restart}>← {L("Start again")}</button></p>
            </form>
          )}
          {step === "setup" && (
            <form onSubmit={send(() => second())}>
              <h2>{L("Set up two-step sign-in")}</h2>
              <p className="muted">{L("Scan this code with an authenticator app: Google Authenticator, Microsoft Authenticator, Authy or 1Password.")}</p>
              <div className="gate-qr">
                {qr && <img src={qr} alt={L("QR code that adds CheckAm to your authenticator app")} width={168} height={168} />}
                <div><p className="small">{L("On the same phone?")} <a href={key?.uri}>{L("Open the app here")}</a></p>
                  <p className="small muted">{L("Cannot scan? Type this key in the app:")}</p>
                  <p className="setup-key mono" aria-label={L("Setup key")}>{grouped}</p>
                  <button type="button" className="link small" onClick={() => copy("key", key?.secret ?? "")}>{copied === "key" ? L("Copied") : L("Copy the key")}</button></div>
              </div>
              {six}
              {problem}
              <button className="primary" disabled={busy || code.length !== 6}>{busy ? L("Checking…") : L("Confirm and continue")}</button>
              <p className="gate-foot"><button type="button" className="link" onClick={restart}>← {L("Start again")}</button></p>
            </form>
          )}
          {step === "code" && (
            <form onSubmit={send(() => second())}>
              <h2>{lost ? L("Use a recovery code") : L("Enter your code")}</h2>
              <p className="muted">{lost ? L("Type one of the codes you saved when you set up two-step sign-in. Each works once.") : L("Open your authenticator app and type the 6 digits shown for CheckAm.")}</p>
              {lost ? <label className="field"><span>{L("Recovery code")}</span><input className="mono" value={code} onChange={(e) => setCode(e.target.value)} autoComplete="off" maxLength={9} placeholder="a1b2-c3d4" required autoFocus /></label> : six}
              {problem}
              <button className="primary" disabled={busy || code.trim().length < 6}>{busy ? L("Checking…") : L("Sign in")}</button>
              <p className="gate-foot"><button type="button" className="link" onClick={() => { setLost(!lost); setCode(""); setErr(""); }}>{lost ? L("Use the authenticator app") : L("Lost your phone? Use a recovery code")}</button>
                <button type="button" className="link" onClick={restart}>← {L("Start again")}</button></p>
            </form>
          )}
          {step === "recovery" && saved && (
            <div className="gate-form">
              <h2>{L("Save your recovery codes")}</h2>
              <p className="muted">{L("If you lose your phone, each of these signs you in once. They are shown only now. Keep them away from the phone, in a password manager for example.")}</p>
              <ul className="recovery mono">{saved.codes.map((c) => <li key={c}>{c}</li>)}</ul>
              <button type="button" className="ghost" onClick={() => copy("codes", saved.codes.join("\n"))}>{copied === "codes" ? L("Copied") : L("Copy all")}</button>
              <button type="button" className="primary" onClick={() => onIn(saved.session)}>{L("I have saved them, continue")}</button>
            </div>
          )}
          <p className="gate-trust"><Ic name="shield" />{L("Two-step sign-in. Every action in the workspace is recorded with its author.")}</p>
        </main>
      </div>
    </div>
  );
}

/** What the signed-in account may do. Pages ask this, never the role's name, so a new kind of account (one more line in
 * access.py) gets exactly the pages and buttons the server allows it. The server checks again on every call. */
export const Can = createContext<(perm: string) => boolean>(() => false);
export const useCan = () => useContext(Can);

// each page and the permission that opens it
const PAGES: [string, [View["name"], string, string][]][] = [
  ["Watch", [["overview", "Overview", "read_checks"], ["campaigns", "Campaigns", "read_campaigns"], ["checks", "Citizen checks", "read_checks"], ["oversight", "Operators", "oversight"]]],
  ["Act", [["watchlist", "Watchlist", "watch_read"], ["memory", "Review & memory", "memory"], ["alerts", "Published alerts", "read_checks"], ["reports", "Reports", "reports"]]],
  ["Manage", [["contributions", "Contributions", "contributions"], ["feedback", "Feedback", "admin"], ["admin", "Administration", "admin"]]],
];
export const pageAllowed = (can: (p: string) => boolean, name: View["name"]) => PAGES.every(([, items]) => items.every(([n, , p]) => n !== name || can(p)));
function menu(can: (p: string) => boolean): [string, [View["name"], string][]][] {
  return PAGES.map(([group, items]) => [group, items.filter(([, , p]) => can(p)).map(([n, label]) => [n, label] as [View["name"], string])]);
}

const initials = (name: string) => name.split(/\s+/).filter(Boolean).slice(0, 2).map((w) => w[0].toUpperCase()).join("") || "?";

export function Shell({ s, here, unread, top, go, out, say, children }: { s: Session; here: string; unread: number; top: Go; go: Go; out: () => void; say: (m: string) => void; children: ReactNode }) {
  const [open, setOpen] = useState(false);
  const [q, setQ] = useState("");
  const find = useRef<HTMLInputElement>(null);
  const account = useRef<HTMLDetailsElement>(null);
  const can = useCan();
  const theme = useTheme();  // one state for the bar's switch and the account menu's, so both always say the same
  const groups = menu(can).filter(([, items]) => items.length);
  const pick = (v: View) => { setOpen(false); top(v); };
  useEffect(() => {
    const keys = (e: KeyboardEvent) => {
      const typing = /^(INPUT|TEXTAREA|SELECT)$/.test((e.target as HTMLElement).tagName);
      if (e.key === "/" && !typing) { e.preventDefault(); find.current?.focus(); }
      if (e.key === "Escape") { setOpen(false); if (account.current) account.current.open = false; }
    };
    const away = (e: Event) => { if (account.current && !account.current.contains(e.target as Node)) account.current.open = false; };
    document.addEventListener("keydown", keys);
    document.addEventListener("pointerdown", away);
    return () => { document.removeEventListener("keydown", keys); document.removeEventListener("pointerdown", away); };
  }, []);
  const look = (e: FormEvent) => {
    e.preventDefault();
    const x = q.trim();
    if (/^C-[0-9a-f]{8,16}$/i.test(x)) go({ name: "check", id: `C-${x.slice(2).toLowerCase()}` });
    else if (/^\d{3}-[a-z0-9]{6}$/i.test(x)) go({ name: "number", code: x.toLowerCase() });
    else return say("Type a check number such as C-1a2b3c4d or a number code such as 677-abcdef.");
    setQ("");
    find.current?.blur();
  };
  return (
    <div className={open ? "desk open" : "desk"}>
      <header className="bar">
        <button type="button" className="icon-btn only-small" aria-expanded={open} aria-controls="rail" aria-label={open ? L("Close the menu") : L("Open the menu")} onClick={() => setOpen(!open)}><Ic name={open ? "close" : "menu"} /></button>
        <a className="brand only-small" href="/" aria-label="CheckAm"><Logo size={28} /></a>
        <form className="find" role="search" onSubmit={look}>
          <Ic name="find" />
          <input ref={find} value={q} onChange={(e) => setQ(e.target.value)} placeholder={L("Open a check or a number code")} aria-label={L("Open a check or a number code")} autoComplete="off" spellCheck={false} />
          <kbd aria-hidden="true">/</kbd>
        </form>
        <LangSwitch />
        <span className="theme-wide"><ThemeSwitch use={theme} /></span>
        <button type="button" className="icon-btn" aria-current={here === "notifications" ? "page" : undefined} aria-label={unread ? L("Notifications, {n} new", { n: unread }) : L("Notifications")} title={L("Notifications")} onClick={() => pick({ name: "notifications" })}>
          <Ic name="bell" />{unread > 0 && <b className="badge">{unread > 99 ? "99+" : unread}</b>}
        </button>
        <details className="me" ref={account}>
          <summary aria-label={L("Your account")}><span className="face">{initials(s.name)}</span></summary>
          <div><b>{s.name}</b><span>{s.org}</span><span className="muted small">{L(ROLE_LABEL[s.role] ?? s.role)}</span>
            <span className="theme-narrow"><ThemeSwitch use={theme} text /></span>
            <button type="button" onClick={out}><Ic name="out" />{L("Sign out")}</button></div>
        </details>
      </header>
      <aside className="rail" id="rail">
        <a className="brand" href="/"><Logo /><span>Check<b>Am</b> <small>Intel</small></span></a>
        <nav aria-label={L("Workspace")}>
          {groups.map(([title, items]) => (
            <div key={title} className="rail-group"><p>{L(title)}</p>
              {items.map(([k, label]) => <button key={k} type="button" className={here === k ? "on" : ""} aria-current={here === k ? "page" : undefined} onClick={() => pick({ name: k } as View)}><Ic name={k} /><span>{L(label)}</span></button>)}
            </div>
          ))}
        </nav>
        <p className="rail-foot"><b>{s.org || s.name}</b><span>{L(ROLE_LABEL[s.role] ?? s.role)}</span></p>
      </aside>
      <div className="veil" onClick={() => setOpen(false)} aria-hidden="true" />
      <main className="pane" id="pane" tabIndex={-1}>{children}</main>
    </div>
  );
}
