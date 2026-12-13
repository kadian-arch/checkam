import { lazy, Suspense, useEffect, useRef, useState } from "react";
import { loadOfflineModel, looksRisky } from "./offline";
import { testing } from "./tester";
import { api, streamCheck, MAX_SHOTS, type Card, type Context, type TraceLine, type PublicStats } from "./api";
import { phase } from "./checkRun";
import { fill, plural, LANGS, pickLang, type Dict, type Lang } from "./i18n";
import VerdictReport from "./VerdictReport";
import Logo from "./Logo";
import Feedback from "./Feedback";
import Icon from "./icons";
import SoundFile from "./SoundFile";
import VoiceHelp from "./VoiceHelp";
import { canDictate, useDictation } from "./dictation";
import { applyLite, connection, isLite, pickLite, saveLite, savedLite, slowLink } from "./lite";
// the task pages ship with the home page: a person on a call, or who has just paid a scammer, cannot wait for a second download
import PayPage from "./Pay";
import CallPage from "./Call";
import PaidPage from "./Paid";

// the scam library is a reading page: its content loads only when opened
const Library = lazy(() => import("./Library"));
type Page = "home" | "privacy" | "terms" | "pay" | "call" | "paid" | "library";
const PAGES: Record<string, Page> = { "/privacy": "privacy", "/terms": "terms", "/pay": "pay", "/call": "call", "/paid": "paid", "/library": "library" };

// iPhones do not let a web app into the share sheet, so iPhone users share to Telegram and the bot instead
const isIOS = typeof navigator !== "undefined" && (/iPad|iPhone|iPod/.test(navigator.userAgent) || (navigator.platform === "MacIntel" && navigator.maxTouchPoints > 1));
const canPaste = typeof navigator !== "undefined" && !!navigator.clipboard?.readText;

// the first word is already written, so the bot answers in the language of this page
export const whatsapp = (lang: Lang) => `https://wa.me/237640951202?text=${lang === "fr" ? "Bonjour" : "Hello"}`;

type InstallEvent = Event & { prompt: () => Promise<void> };

function savedTheme(): "light" | "dark" | null {
  try {
    const saved = localStorage.getItem("checkam.theme");
    return saved === "light" || saved === "dark" ? saved : null;
  } catch { return null; }
}

function pickTheme(): "light" | "dark" {
  return savedTheme() ?? (window.matchMedia?.("(prefers-color-scheme: dark)").matches ? "dark" : "light");
}

export default function Site() {
  const [lang, setLang] = useState<Lang>(pickLang);
  const [theme, setTheme] = useState<"light" | "dark">(pickTheme);
  useEffect(() => {
    document.documentElement.dataset.theme = theme;
    // the phone status bar takes the page colour too
    document.querySelectorAll("meta[name=theme-color]").forEach((m) => m.setAttribute("content", theme === "light" ? "#f5f3ee" : "#090d14"));
  }, [theme]);
  useEffect(() => {
    // follow the phone's own setting until the person picks one
    const mq = window.matchMedia?.("(prefers-color-scheme: dark)");
    const on = (e: MediaQueryListEvent) => { if (!savedTheme()) setTheme(e.matches ? "dark" : "light"); };
    mq?.addEventListener("change", on);
    return () => mq?.removeEventListener("change", on);
  }, []);
  const toggleTheme = () => {
    const next = theme === "light" ? "dark" : "light";
    try { localStorage.setItem("checkam.theme", next); } catch {}
    setTheme(next);
  };
  const t = LANGS[lang];
  // Lite: the person's choice, else the phone's Data Saver or a 2G link; followed live until the person picks
  const [lite, setLite] = useState<boolean>(pickLite);
  useEffect(() => { applyLite(lite); }, [lite]);
  useEffect(() => {
    const c = connection();
    if (!c?.addEventListener) return;
    const on = () => { if (savedLite() === null) setLite(slowLink()); };
    c.addEventListener("change", on);
    return () => c.removeEventListener?.("change", on);
  }, []);
  const toggleLite = () => { saveLite(!lite); setLite(!lite); };
  const [install, setInstall] = useState<InstallEvent | null>(null);
  const [stats, setStats] = useState<PublicStats | null>(null);

  useEffect(() => {
    try { localStorage.setItem("checkam.lang", lang); } catch {}
    document.documentElement.lang = lang;
  }, [lang]);
  useEffect(() => {
    const on = (e: Event) => { e.preventDefault(); setInstall(e as InstallEvent); };
    window.addEventListener("beforeinstallprompt", on);
    api.publicStats().then(setStats).catch(() => {});
    return () => window.removeEventListener("beforeinstallprompt", on);
  }, []);

  // text shared from another app ("Share → CheckAm") arrives as ?text=
  const q = new URLSearchParams(location.search);
  const shared = (q.get("text") || q.get("title") || q.get("url") || "").trim();
  useEffect(() => { if (location.search) history.replaceState(null, "", location.pathname); }, []);
  const page: Page = location.pathname === "/" ? "home" : PAGES[location.pathname.replace(/\/+$/, "")] ?? "home";
  const onPrivacy = page === "privacy";
  useEffect(() => {
    if (location.pathname === "/" || page !== "home") {
      document.title = page === "home" ? t.meta_title : `${{ privacy: t.privacy_title, terms: t.terms_title, pay: t.pay_title, call: t.call_title, paid: t.paid_title, library: t.nav_library }[page]} · CheckAm`;
      document.querySelector("meta[name=description]")?.setAttribute("content", t.meta_desc);
    }
  }, [lang, page]);

  return (
    <div className="site">
      <a className="skip-link" href="#main">{t.skip}</a>
      <header className="masthead">
        <a className="brand" href="/" aria-label="CheckAm"><Logo /><span>Check<b>Am</b></span></a>
        <nav className="links" aria-label={t.nav_menu}>
          <a href="/pay" aria-current={page === "pay" ? "page" : undefined}>{t.nav_pay}</a>
          <a href="/call" aria-current={page === "call" ? "page" : undefined}>{t.nav_call}</a>
          <a href="/#how">{t.nav_how}</a>
          <a href="/#alerts">{t.nav_alerts}</a>
          <a href="/library" aria-current={page === "library" ? "page" : undefined}>{t.nav_library}</a>
        </nav>
        <Menu t={t} />
        <div className="actions">
          <button className={lite ? "lite-btn on" : "lite-btn"} onClick={toggleLite} aria-pressed={lite} title={t.lite_label} aria-label={t.lite_label}>{t.lite_short}</button>
          <button className="theme" onClick={toggleTheme} aria-label={theme === "light" ? t.aria_dark : t.aria_light}>{theme === "light" ? "☾" : "☀"}</button>
          <button className="lang" lang={lang === "en" ? "fr" : "en"} onClick={() => setLang(lang === "en" ? "fr" : "en")}>{t.lang}</button>
          {install && <button className="pill-btn" onClick={() => install.prompt()}>{t.install}</button>}
        </div>
      </header>

      <main id="main" tabIndex={-1}>
        {testing() && <p className="notice" role="status">{t.test_mode}</p>}
        {page === "home" && location.pathname !== "/" && <p className="notice" role="status">{t.page_missing}</p>}
      {page === "paid" ? <PaidPage t={t} lang={lang} /> : page === "pay" || page === "call" || page === "library" ? (
        <Suspense fallback={<p className="muted page-wait" role="status">{t.loading}</p>}>
          {page === "pay" ? <PayPage t={t} lang={lang} /> : page === "call" ? <CallPage t={t} lang={lang} /> : <Library lang={lang} />}
        </Suspense>
      ) : onPrivacy ? <PrivacyPage t={t} keep={stats?.retention?.keep_months ?? 24} archive={stats?.retention?.archive_months ?? 72} /> : page === "terms" ? <TermsPage t={t} /> : (<>
        <Hero t={t} lang={lang} shared={shared} />
        <Stats t={t} stats={stats} />
        <RadarStrip t={t} radar={stats?.radar} />
        <How t={t} />
        <Alerts t={t} lang={lang} />
        <section className="duo">
          <div className="panel chats" id="chats">
            <h2>{t.chats_title}</h2>
            <p>{t.chats_sub}</p>
            <div className="chat-row">
              <div className="chat-links">
                <a className="chat-btn wa" href={whatsapp(lang)} target="_blank" rel="noopener">{t.chats_whatsapp}</a>
                <a className="chat-btn" href="https://t.me/checkam_bot" target="_blank" rel="noopener">{t.chats_telegram}</a>
              </div>
              <figure className="chat-qr"><img src={`/whatsapp-qr-${lang}.svg`} alt={t.chats_qr} width={132} height={132} loading="lazy" /><figcaption>{t.chats_scan}</figcaption></figure>
            </div>
          </div>
          <div className="panel install">
            <h2>{t.install_title}</h2>
            <p>{t.install_sub}</p>
            <div className="phone-steps"><span>SMS</span><i>→</i><span>{t.share_word}</span><i>→</i><span className="hl">CheckAm</span></div>
            {install ? <button className="primary" onClick={() => install.prompt()}>{t.install}</button> : <p className="muted small">{t.install_ios}</p>}
          </div>
        </section>
      </>)}
      </main>

      <footer className="foot">
        <div className="brand small"><Logo /><span>Check<b>Am</b></span></div>
        <p>{t.footer_data}</p>
        <p className="foot-links"><a href="/paid">{t.nav_paid}</a> · <a href="/library">{t.nav_library}</a> · <a href="/privacy">{t.privacy_title}</a> · <a href="/terms">{t.terms_title}</a> · <a href="/analyst">{t.footer_analysts}</a> · <a href={whatsapp(lang)} target="_blank" rel="noopener">WhatsApp</a> · <a href="https://t.me/checkam_bot" target="_blank" rel="noopener">Telegram</a> · <Feedback lang={lang} /></p>
      </footer>
    </div>
  );
}

// the narrow-screen menu: closes on Escape (focus goes back to its button), on a tap outside, and after a link is chosen
function Menu({ t }: { t: Dict }) {
  const box = useRef<HTMLDetailsElement>(null);
  const [open, setOpen] = useState(false);
  useEffect(() => {
    if (!open) return;
    const away = (e: Event) => { if (box.current && !box.current.contains(e.target as Node)) box.current.open = false; };
    const esc = (e: KeyboardEvent) => { if (e.key === "Escape" && box.current) { box.current.open = false; box.current.querySelector("summary")?.focus(); } };
    document.addEventListener("pointerdown", away);
    document.addEventListener("keydown", esc);
    return () => { document.removeEventListener("pointerdown", away); document.removeEventListener("keydown", esc); };
  }, [open]);
  return (
    <details className="menu" ref={box} onToggle={(e) => setOpen(e.currentTarget.open)}>
      <summary aria-label={t.nav_menu}><span aria-hidden>☰</span></summary>
      <div onClick={(e) => { if ((e.target as HTMLElement).closest("a") && box.current) box.current.open = false; }}>
        <a href="/pay">{t.nav_pay}</a><a href="/call">{t.nav_call}</a><a href="/paid">{t.nav_paid}</a>
        <a href="/#how">{t.nav_how}</a><a href="/#alerts">{t.nav_alerts}</a><a href="/library">{t.nav_library}</a><a href="/privacy">{t.privacy_title}</a>
      </div>
    </details>
  );
}

function cleanContext(c: Context): Context {
  const out: Context = {};
  if (c.channel) out.channel = c.channel;
  if (c.relation) out.relation = c.relation;
  if (c.wants?.length) out.wants = c.wants;
  if (c.dictated) out.dictated = true;
  return out;
}

function Hero({ t, lang, shared }: { t: Dict; lang: Lang; shared: string }) {
  const [text, setText] = useState(shared);
  const [sender, setSender] = useState("");
  const [files, setFiles] = useState<File[]>([]);
  const [busy, setBusy] = useState(false);
  const [live, setLive] = useState<TraceLine[]>([]);
  const [card, setCard] = useState<Card | null>(null);
  const [err, setErr] = useState("");
  const [note, setNote] = useState("");
  const [hint, setHint] = useState<"risky" | "clear" | null>(null);  // the phone-only hint, shown when the server cannot be reached
  const [ctx, setCtx] = useState<Context>({});
  const { mic, hearFile, listening, hearing, voiceMsg, setVoiceMsg, voiceHelp, setVoiceHelp } =
    useDictation(t, (said) => { setCtx((c) => ({ ...c, dictated: true })); setText((was) => ((was ? was + " " : "") + said).slice(0, 4000)); });
  // the phone-only hint model is optional: it is fetched once the page is idle (never in Lite), and the service worker keeps it for a time with no signal
  useEffect(() => {
    if (isLite()) return;
    const w = window as unknown as { requestIdleCallback?: (f: () => void, o?: { timeout: number }) => number; cancelIdleCallback?: (id: number) => void };
    const later = () => { void loadOfflineModel(); };
    if (w.requestIdleCallback) { const id = w.requestIdleCallback(later, { timeout: 8000 }); return () => w.cancelIdleCallback?.(id); }
    const id = window.setTimeout(later, 4000);
    return () => window.clearTimeout(id);
  }, []);
  const top = useRef<HTMLElement>(null);
  const box = useRef<HTMLTextAreaElement>(null);
  const [refocus, setRefocus] = useState(false);
  // "Check another" brings the person back to an empty message box, not to the top of the page
  useEffect(() => { if (refocus && !card) { box.current?.focus(); setRefocus(false); } }, [refocus, card]);
  const step = live.reduce((s, l) => Math.max(s, phase(l)), 0);
  const last = live[live.length - 1];
  const [secs, setSecs] = useState(0);
  useEffect(() => {
    if (!busy) { setSecs(0); return; }
    const t0 = Date.now();
    const id = window.setInterval(() => setSecs(Math.floor((Date.now() - t0) / 1000)), 1000);
    return () => window.clearInterval(id);
  }, [busy]);
  // the verdict is decided before the explanation is written; show it the moment it exists
  // the waiting view only shows what the server has really reported: the stage it is in, the latest step it names, and how many it has taken
  const acts = t.acts as Record<string, string>;
  const who = t.agents as Record<string, string>;
  const latest = [...live].reverse().find((l) => acts[l.action] && who[l.agent_name] && l.action !== "card");
  const stage = t.steps[Math.min(step, t.steps.length - 1)];
  const gate = live.find((l) => l.action === "verdict_gate");
  const early = gate ? (() => { try { return JSON.parse(gate.output_summary || "{}").verdict as string; } catch { return ""; } })() : "";

  async function go(who = sender, body = text, follows = "") {  // follows: the check this one adds to, so one case is counted once
    if (!body.trim() && !files.length) return;
    setBusy(true);
    setErr("");
    setNote("");  // an older note never stays beside a new check
    setHint(null);
    setLive([]);
    try {
      const c = await streamCheck({ text: body, sender: who, language: lang, files, context: cleanContext(ctx), follows }, (l) => setLive((x) => [...x, l]));
      if (c.nothing) { setErr(""); setNote(c.error ?? ""); }  // a greeting is not a failure
      else if (c.error) setErr(c.error);
      else { setNote(""); setCard(c); }
      top.current?.scrollIntoView({ behavior: window.matchMedia("(prefers-reduced-motion: reduce)").matches ? "auto" : "smooth", block: "start" });
    } catch (e) {
      // only a request that never reached the server (no signal, server down) gets the phone-only hint; a refusal from the server does not
      const unreachable = e instanceof TypeError || !navigator.onLine;
      const m = unreachable && body.trim() ? await loadOfflineModel() : null;
      if (m) { setErr(t.offline_no_server); setHint(looksRisky(m, body) ? "risky" : "clear"); }
      else setErr(t.error);
    } finally {
      setBusy(false);
      setCtx((c) => (c.dictated ? { ...c, dictated: undefined } : c));  // the next message is typed again until it is dictated
    }
  }

  if (card) {
    return (
      <section className="hero report-wrap" ref={top} id="check">
        <VerdictReport card={card} t={t} onAgain={() => { setCard(null); setText(""); setSender(""); setFiles([]); setRefocus(true); }}
          askSender={card.ask_sender && !sender.trim() ? (who) => { setSender(who); setCard(null); go(who, text, card.check_id); } : undefined}
          // the person's answer goes back to the agents with the message, so they judge both together
          followUp={(a) => { const more = `${text}

${t.followup_prefix} ${a})`; setText(more); setCard(null); go(sender, more, card.check_id); }} />
      </section>
    );
  }

  return (
    <section className="hero" ref={top} id="check">
      <div className="hero-copy">
        <p className="eyebrow"><span className="dot" />{t.eyebrow}</p>
        <h1>{t.hero_1}<br /><em>{t.hero_2}</em></h1>
        {/* the two urgent doors sit under the headline: the call first, since seconds matter there */}
        <p className="doors">
          <a href="/call" className="door stop"><Icon name="phone" /><b>{t.call_entry}</b> <span>{t.call_entry_sub}</span><i aria-hidden>→</i></a>
          <a href="/pay" className="door pay"><Icon name="pay" /><b>{t.pay_entry}</b> <span>{t.pay_entry_sub}</span><i aria-hidden>→</i></a>
        </p>
      </div>

      <div className="hero-main">
        <div className={`console ${busy ? "busy" : ""}`} aria-busy={busy}>
          <div className="field">
            <label className="field-label" htmlFor="message-box">{t.paste_label}</label>
            <textarea id="message-box" ref={box} value={text} onChange={(e) => setText(e.target.value)} placeholder={t.paste_placeholder} rows={6} maxLength={4000} disabled={busy} />
          </div>
          {/* the tools sit outside the label so a press never also clicks the text box, and they flow to the width they are given */}
          <div className="tools" role="group" aria-label={t.paste_label}>
              {canPaste && <button type="button" className="tool paste" disabled={busy} aria-label={t.paste_btn}
                onClick={() => { navigator.clipboard.readText().then((s) => s.trim() && setText(s.slice(0, 4000))).catch(() => setVoiceMsg(t.paste_blocked)); }}>
                <svg viewBox="0 0 24 24" aria-hidden><path d="M9 4h6v3H9z M7 5H5v15h14V5h-2" /></svg><span>{t.paste_btn}</span></button>}
              {canDictate && <button type="button" className={listening ? "tool mic on" : "tool mic"} disabled={busy || hearing} aria-pressed={listening}
                onClick={() => { void mic(); }}>
                <svg viewBox="0 0 24 24" aria-hidden><path d="M12 3a3 3 0 0 1 3 3v6a3 3 0 0 1-6 0V6a3 3 0 0 1 3-3z M5 11a7 7 0 0 0 14 0 M12 18v3" /></svg>
                <span>{listening ? t.voice_stop : t.voice_start}</span></button>}
              <SoundFile t={t} disabled={busy || hearing || listening} pick={(f) => { void hearFile(f); }} />
          </div>
          {voiceHelp && <VoiceHelp t={t} help={voiceHelp} retry={() => { setVoiceHelp(null); void mic(); }} close={() => setVoiceHelp(null)} />}
          {voiceMsg && <p className="voice-msg" role="status" aria-live="polite">{voiceMsg}</p>}
          <div className="row">
            <label className="field grow">
              <span>{t.sender_label}</span>
              <input value={sender} onChange={(e) => setSender(e.target.value)} placeholder={t.sender_placeholder} disabled={busy} />
            </label>
            <label className="file">
              {/* each pick adds to the list: a long chat is several screenshots, read in the order they were added */}
              <input type="file" accept="image/*" multiple className="sr-only" disabled={busy}
                onChange={(e) => { const picked = Array.from(e.target.files ?? []); e.target.value = ""; const all = [...files, ...picked]; if (all.length > MAX_SHOTS) setNote(fill(t.shots_limit, { n: MAX_SHOTS })); setFiles(all.slice(0, MAX_SHOTS)); }} />
              <svg viewBox="0 0 24 24" aria-hidden><path d="M4 7h3l2-2h6l2 2h3v12H4z M12 17a4 4 0 1 0 0-8 4 4 0 0 0 0 8z" /></svg>
              {files.length ? plural(t, "screenshots_n", files.length) : t.screenshot}
            </label>
          </div>
          {files.length > 0 && (
            <ul className="shots">
              {files.map((f, i) => (
                <li key={`${f.name}-${f.lastModified}-${i}`}><Thumb file={f} n={i + 1} />
                  <button type="button" className="link" disabled={busy} aria-label={`${t.remove} ${i + 1}`} onClick={() => setFiles((had) => had.filter((_, j) => j !== i))}>{t.remove}</button></li>
              ))}
            </ul>
          )}

          {!busy && (
            <details className="context">
              <summary>{t.ctx_title}</summary>
              {([["channel", ["sms", "whatsapp", "call", "voice_note", "social", "email", "in_person"]],
                 ["relation", ["stranger", "claims_known", "known", "organisation"]]] as [keyof Context, string[]][]).map(([k, opts]) => (
                <div key={k} className="ctx-group"><b>{t[`ctx_${k}` as keyof Dict] as string}</b>
                  <div className="chips">{opts.map((o) => (
                    <button key={o} type="button" aria-pressed={ctx[k] === o} className={ctx[k] === o ? "chip on" : "chip"} onClick={() => setCtx((c) => ({ ...c, [k]: c[k] === o ? undefined : o }))}>{t[`ctx_${k}_${o}` as keyof Dict] as string}</button>
                  ))}</div></div>
              ))}
              <div className="ctx-group"><b>{t.ctx_wants}</b>
                <div className="chips">{["money", "code", "link", "call", "documents"].map((o) => (
                  <button key={o} type="button" aria-pressed={!!ctx.wants?.includes(o)} className={ctx.wants?.includes(o) ? "chip on" : "chip"}
                    onClick={() => setCtx((c) => ({ ...c, wants: c.wants?.includes(o) ? c.wants.filter((x) => x !== o) : [...(c.wants ?? []), o] }))}>{t[`ctx_wants_${o}` as keyof Dict] as string}</button>
                ))}</div></div>
            </details>
          )}

          {busy ? (
            <div className="live">
              <ol className="pipeline">
                {t.steps.map((s, i) => <li key={s} className={i < step ? "done" : i === step ? "now" : ""} aria-current={i === step ? "step" : undefined}><i aria-hidden />{s}<span className="sr-only">{i < step ? ` (${t.wait_done})` : i === step ? ` (${t.working})` : ""}</span></li>)}
              </ol>
              {/* the bar is the share of stages the server has finished; before its first report it only shows that we are waiting */}
              <div className={live.length ? "wait-bar" : "wait-bar idle"} aria-hidden><i style={{ width: live.length ? `${Math.round((step / t.steps.length) * 100)}%` : undefined }} /></div>
              <p className="ticker" aria-hidden>
                {latest
                  ? <><span>{fill(t.wait_latest, { agent: who[latest.agent_name], act: acts[latest.action] })}</span><small>{plural(t, "steps_done", live.length)}</small></>
                  : <span>{t.wait_sending}</span>}
              </p>
              <p className="wait-note">{secs >= 25 ? t.wait_long : t.wait_usual} <span className="wait-secs">{fill(t.wait_secs, { n: secs })}</span></p>
              {early && (
                <p className={`early ${early}`} role="status"><b>{t[`verdict_${early}` as keyof Dict] as string}</b> <span>{t.writing_explanation}</span></p>
              )}
            </div>
          ) : (
            <button className="primary" disabled={!text.trim() && !files.length} onClick={() => go()}>{t.check}<span aria-hidden>→</span></button>
          )}
          <p className="sr-only" role="status">{busy ? stage : ""}</p>
          {err && <p className="error" role="alert">{err}</p>}
          {hint && <p className="quick-hint" role="status">{hint === "risky" ? t.offline_hint_risky : t.offline_hint_clear}</p>}
          {note && <p className="note" role="status">{note}</p>}
          {/* the promise in one line; how a scammer's number is kept opens on a tap, so the box stays short on a phone */}
          <div className="privacy">
            <Icon name="lock" />
            <div>
              <p>{t.privacy}</p>
              <details className="privacy-more">
                <summary>{t.privacy_more_label}</summary>
                <p>{t.privacy_more}</p>
              </details>
            </div>
          </div>
          {isIOS && (
            // Apple keeps web apps out of the share menu; a one-time Shortcut puts CheckAm there for every app
            <details className="ios-hint">
              <summary>{t.ios_share_title}</summary>
              <ol>{t.ios_share_steps.map((s) => <li key={s}>{s}</li>)}</ol>
              <p>{t.ios_share_other} <a href={whatsapp(lang)} target="_blank" rel="noopener">WhatsApp</a>.</p>
            </details>
          )}
        </div>
        <p className="lede">{t.hero_sub}</p>
      </div>
    </section>
  );
}

// what is going round this week, from people's own checks: warn before it reaches you
function RadarStrip({ t, radar }: { t: Dict; radar?: PublicStats["radar"] }) {
  if (!radar || !radar.top.length) return null;
  const max = Math.max(...radar.top.map((r) => r.n));
  const names = t.schemes as Record<string, string>;
  return (
    <section className="radar" aria-labelledby="radar-h">
      <div className="radar-head">
        <span className="pulse" aria-hidden />
        <h2 id="radar-h">{t.radar_title}</h2>
        <small>{fill(t.radar_sub, { n: radar.flagged, days: radar.days })}</small>
      </div>
      <ol>
        {radar.top.map((r) => (
          <li key={r.scheme}>
            <span className="radar-name">{names[r.scheme] ?? r.scheme}</span>
            <i style={{ width: `${Math.max(8, (100 * r.n) / max)}%` }} />
            <b>{r.n}</b>
          </li>
        ))}
      </ol>
    </section>
  );
}

function Stats({ t, stats }: { t: Dict; stats: { checks: number; flagged: number; evidence?: number | null } | null }) {
  return (
    <section className="stats">
      <div><b>{stats ? stats.checks.toLocaleString() : "…"}</b><span>{t.stat_checks}</span></div>
      <div><b>{stats ? stats.flagged.toLocaleString() : "…"}</b><span>{t.stat_flagged}</span></div>
      <div><b>{stats?.evidence != null ? stats.evidence.toLocaleString() : "…"}</b><span>{t.stat_reports}</span></div>
    </section>
  );
}

function Thumb({ file, n }: { file: File; n: number }) {
  const [url, setUrl] = useState("");
  useEffect(() => { const u = URL.createObjectURL(file); setUrl(u); return () => URL.revokeObjectURL(u); }, [file]);
  return <>{url ? <img src={url} alt="" /> : <b>{n}</b>}<span>{file.name.slice(0, 22)}</span></>;
}

function How({ t }: { t: Dict }) {
  return (
    <section className="how" id="how">
      <h2>{t.nav_how}</h2>
      <p className="lede">{t.how_sub}</p>
      <ol className="steps3">
        {([1, 2, 3] as const).map((n) => (
          <li key={n}>
            <span className="n">0{n}</span>
            <h3>{t[`how_${n}_t` as keyof Dict] as string}</h3>
            <p>{t[`how_${n}_d` as keyof Dict] as string}</p>
          </li>
        ))}
      </ol>
    </section>
  );
}

function PrivacyPage({ t, keep, archive }: { t: Dict; keep: number; archive: number }) {
  const parts = [1, 2, 3, 4, 5, 6, 7] as const;
  return (
    <section className="legal">
      <h1>{t.privacy_title}</h1>
      <p className="lede">{t.privacy_intro}</p>
      {parts.map((n) => (
        <div key={n}>
          <h2>{t[`privacy_h${n}` as keyof Dict] as string}</h2>
          <p>{fill((n === 4 && archive === 0 ? t.privacy_p4_none : t[`privacy_p${n}` as keyof Dict]) as string, { keep, archive, years: Math.round(archive / 12) })}</p>
        </div>
      ))}
      <p><a className="ghost" href="/">{t.privacy_back}</a></p>
    </section>
  );
}

function TermsPage({ t }: { t: Dict }) {
  const parts = [1, 2, 3, 4, 5, 6, 7, 8, 9] as const;
  return (
    <section className="legal">
      <h1>{t.terms_title}</h1>
      <p className="lede">{t.terms_intro}</p>
      {parts.map((n) => (
        <div key={n}>
          <h2>{t[`terms_h${n}` as keyof Dict] as string}</h2>
          <p>{t[`terms_p${n}` as keyof Dict] as string}</p>
        </div>
      ))}
      <p><a className="ghost" href="/">{t.privacy_back}</a></p>
    </section>
  );
}

function Alerts({ t, lang }: { t: Dict; lang: Lang }) {
  const [alerts, setAlerts] = useState<any[] | null>(null);
  useEffect(() => { api.alerts().then((r) => setAlerts(r.alerts)).catch(() => setAlerts([])); }, []);
  const body = (a: any) => (lang === "fr" && a.body_fr) || a.body_en;
  return (
    <section className="alerts" id="alerts">
      <h2>{t.alerts_title}</h2>
      <p className="lede">{t.alerts_sub}</p>
      {alerts?.length === 0 && <p className="muted">{t.alerts_empty}</p>}
      <div className="alert-grid">
        {alerts?.filter((a, i, all) => !a.campaign_id || all.findIndex((b) => b.campaign_id === a.campaign_id) === i).slice(0, 6).map((a) => (
          <article key={a.id} className="alert">
            <header><time>{a.created.slice(0, 10)}</time>{a.signature ? <span className="sig" title={a.signature}>✓ {t.verified}</span> : <span className="unsig">{t.not_signed}</span>}</header>
            <h3>{(lang === "fr" && a.title_fr) || a.title}</h3>
            <p>{body(a)}</p>
            {a.numbers?.length > 0 && <footer>{a.numbers.map((n: string) => <code key={n}>{n}</code>)}</footer>}
          </article>
        ))}
      </div>
    </section>
  );
}

export { fill };
