import { useCallback, useEffect, useMemo, useRef, useState, type KeyboardEvent } from "react";
import { createPortal } from "react-dom";
import data from "./content/library.json";
import "./content/content.css";
import { LANGS, fill, plural, type Dict, type Lang } from "./i18n";

type Text = { name: string; starts: string; why: string; flags: string[]; todo: string[] };
type Example = { lang: string; channel: string; kind: string; text: string; translation: Partial<Record<Lang, string>> };
type Channel = { channel: string; count: number };
type Ask = { ask: string; count: number };
type Scheme = { key: string; count: number; channels?: Channel[]; asks?: Ask[]; asks_from?: number; en: Text; fr: Text; examples: Example[] };
const LIB = data as { generated: string; labelled_messages: number; scam_messages: number; schemes: Scheme[] };

// channel chips follow the order of how often each channel appears across the whole library
const CHANNELS = (() => {
  const total = new Map<string, number>();
  for (const s of LIB.schemes) for (const c of s.channels ?? []) total.set(c.channel, (total.get(c.channel) ?? 0) + c.count);
  return [...total.entries()].sort((a, b) => b[1] - a[1]).map(([c]) => c);
})();

const fold = (s: string) => s.normalize("NFD").replace(/[̀-ͯ]/g, "").toLowerCase();
const word = (t: Dict, key: string) => (t as unknown as Record<string, string>)[key];
const channelName = (t: Dict, c: string) => word(t, `lib_ch_${c}`) ?? c;
const askName = (t: Dict, a: string) => word(t, `lib_ask_${a}`) ?? a;
const langName = (t: Dict, l: string) => word(t, `lib_lang_${l}`) ?? l;

function day(iso: string, lang: Lang) {
  const d = new Date(`${iso}T12:00:00`);
  return isNaN(d.getTime()) ? iso : d.toLocaleDateString(lang === "fr" ? "fr-FR" : "en-GB", { day: "numeric", month: "long", year: "numeric" });
}

// the tile shows the opening sentence, cut to a few words so every tile stays short
// splits on plain spaces only, so the French no-break spaces before : ? ! and inside « » stay put
function teaser(s: string, max = 16) {
  const first = s.split(/(?<=[.!?]) /)[0];
  const words = first.split(/ +/);
  if (words.length <= max) return first;
  let cut = words.slice(0, max).join(" ");
  // never end on a quote that opens but does not close
  if (cut.lastIndexOf("«") > cut.lastIndexOf("»")) cut = cut.slice(0, cut.lastIndexOf("«"));
  if ((cut.match(/"/g) ?? []).length % 2) cut = cut.slice(0, cut.lastIndexOf('"'));
  if (cut.trim().length < 20) cut = words.slice(0, max).join(" ");
  return `${cut.trimEnd().replace(/[,;:\s]+$/, "")}…`;
}

function haystack(s: Scheme, lang: Lang) {
  const x = s[lang];
  return fold([x.name, x.starts, x.why, ...x.flags, ...x.todo, ...s.examples.flatMap((e) => [e.text, e.translation[lang] ?? ""])].join(" "));
}

export default function Library({ lang }: { lang: Lang }) {
  const t = LANGS[lang];
  const [channel, setChannel] = useState("all");
  const [q, setQ] = useState("");
  const [open, setOpen] = useState<string | null>(() => {
    const h = decodeURIComponent(location.hash.slice(1));
    return LIB.schemes.some((s) => s.key === h) ? h : null;
  });
  const triggers = useRef(new Map<string, HTMLButtonElement>());
  useEffect(() => { document.title = `${t.lib_title} · CheckAm`; }, [t.lib_title]);

  const index = useMemo(() => LIB.schemes.map((s) => ({ s, hay: haystack(s, lang) })), [lang]);
  const words = fold(q).split(/\s+/).filter(Boolean);
  const shown = index
    .filter(({ s, hay }) => (channel === "all" || (s.channels ?? []).some((c) => c.channel === channel)) && words.every((w) => hay.includes(w)))
    .map(({ s }) => s);

  const show = (key: string) => {
    setOpen(key);
    history.replaceState(null, "", `${location.pathname}${location.search}#${key}`);
  };
  const close = useCallback(() => {
    setOpen(null);
    history.replaceState(null, "", `${location.pathname}${location.search}`);
  }, []);
  // once the dialog is gone, focus goes back to the card that opened it
  const last = useRef<string | null>(null);
  useEffect(() => {
    if (open) last.current = open;
    else if (last.current) { triggers.current.get(last.current)?.focus(); last.current = null; }
  }, [open]);

  const scheme = open ? LIB.schemes.find((s) => s.key === open) : undefined;

  return (
    <div className="cx">
      <h1>{t.lib_title}</h1>
      <p className="lede">{t.lib_lede}</p>
      <p className="meta">{fill(t.lib_meta, { scams: LIB.scam_messages, total: LIB.labelled_messages, date: day(LIB.generated, lang) })}</p>
      <a className="cx-cta" href="/">{t.lib_cta} →</a>

      <div className="cx-tools">
        <input className="cx-search" type="search" value={q} onChange={(e) => setQ(e.target.value)} placeholder={t.lib_search} aria-label={t.lib_search_label} />
        <p className="cx-shown" aria-live="polite">{fill(t.lib_shown, { n: shown.length, total: LIB.schemes.length })}</p>
      </div>
      {CHANNELS.length > 1 && (
        <div className="cx-chips" role="group" aria-label={t.lib_channel_filter}>
          <button type="button" className="cx-chip" aria-pressed={channel === "all"} onClick={() => setChannel("all")}>{t.lib_all}</button>
          {CHANNELS.map((c) => (
            <button key={c} type="button" className="cx-chip" aria-pressed={channel === c} onClick={() => setChannel(channel === c ? "all" : c)}>
              {channelName(t, c)}
            </button>
          ))}
        </div>
      )}

      {shown.length === 0 ? (
        <div className="cx-empty">
          <p>{t.lib_empty}</p>
          <button type="button" className="cx-chip" onClick={() => { setQ(""); setChannel("all"); }}>{t.lib_clear}</button>
        </div>
      ) : (
        <ul className="cx-grid" role="list">
          {shown.map((s) => (
            <li key={s.key} className="cx-tile">
              <p className="cx-count">{plural(t, "lib_seen", s.count)}</p>
              <h2>
                <button type="button" ref={(el) => { if (el) triggers.current.set(s.key, el); else triggers.current.delete(s.key); }}
                  aria-haspopup="dialog" onClick={() => show(s.key)}>
                  {s[lang].name}
                </button>
              </h2>
              <p className="cx-teaser">{teaser(s[lang].starts)}</p>
              <p className="cx-tile-foot">
                <span className="cx-tile-ch">{(s.channels ?? []).slice(0, 3).map((c) => channelName(t, c.channel)).join(" · ")}</span>
                <span className="cx-more" aria-hidden="true">{t.lib_more} →</span>
              </p>
            </li>
          ))}
        </ul>
      )}

      <p className="meta cx-foot">{t.lib_privacy} {t.lib_small}</p>
      <a className="cx-cta" href="/">{t.lib_cta} →</a>

      {scheme && createPortal(<Sheet s={scheme} lang={lang} onClose={close} />, document.body)}
    </div>
  );
}

const FOCUSABLE = 'a[href], button:not([disabled]), input:not([disabled]), select, textarea, [tabindex]:not([tabindex="-1"])';

function Sheet({ s, lang, onClose }: { s: Scheme; lang: Lang; onClose: () => void }) {
  const t = LANGS[lang];
  const x = s[lang];
  const box = useRef<HTMLDivElement>(null);
  const id = `cx-sheet-${s.key}`;

  useEffect(() => {
    box.current?.focus();
    // lock the page behind the dialog; the scrollbar gap is padded so the page does not jump
    const root = document.documentElement;
    const gap = window.innerWidth - root.clientWidth;
    const before = { overflow: document.body.style.overflow, pad: document.body.style.paddingRight };
    document.body.style.overflow = "hidden";
    if (gap > 0) document.body.style.paddingRight = `${gap}px`;
    return () => { document.body.style.overflow = before.overflow; document.body.style.paddingRight = before.pad; };
  }, []);

  const onKey = (e: KeyboardEvent) => {
    if (e.key === "Escape") { e.stopPropagation(); onClose(); return; }
    if (e.key !== "Tab" || !box.current) return;
    const items = [...box.current.querySelectorAll<HTMLElement>(FOCUSABLE)].filter((el) => el.offsetParent !== null);
    if (items.length === 0) { e.preventDefault(); return; }
    const first = items[0], last = items[items.length - 1];
    const at = document.activeElement;
    if (e.shiftKey && (at === first || at === box.current)) { e.preventDefault(); last.focus(); }
    else if (!e.shiftKey && at === last) { e.preventDefault(); first.focus(); }
  };

  const channels = s.channels ?? [];
  const asks = s.asks ?? [];
  const asksFrom = s.asks_from ?? 0;
  return (
    <div className="cx-back" onMouseDown={(e) => { if (e.target === e.currentTarget) onClose(); }}>
      <div className="cx-sheet" role="dialog" aria-modal="true" aria-labelledby={`${id}-t`} ref={box} tabIndex={-1} onKeyDown={onKey}>
        <header className="cx-sheet-head">
          <div>
            <p className="cx-count">{plural(t, "lib_seen", s.count)}</p>
            <h2 id={`${id}-t`}>{x.name}</h2>
          </div>
          <button type="button" className="cx-x" onClick={onClose} aria-label={t.lib_close} title={t.lib_close}>
            <svg viewBox="0 0 24 24" width="20" height="20" aria-hidden="true"><path d="M6 6l12 12M18 6L6 18" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" /></svg>
          </button>
        </header>

        <div className="cx-sheet-body">
          <section>
            <h3>{t.lib_starts}</h3>
            <p>{x.starts}</p>
          </section>

          {channels.length > 0 && (
            <section>
              <h3>{t.lib_arrives}</h3>
              <ul className="cx-ch">
                {channels.map((c) => (
                  <li key={c.channel}>
                    <span>{channelName(t, c.channel)}</span>
                    <span className="cx-bar" aria-hidden="true"><i style={{ width: `${Math.round((c.count / s.count) * 100)}%` }} /></span>
                    <b>{c.count}</b>
                  </li>
                ))}
              </ul>
              <p className="cx-note">{plural(t, "lib_arrives_note", s.count)}</p>
            </section>
          )}

          {asks.length > 0 && asksFrom > 0 && (
            <section>
              <h3>{t.lib_asks}</h3>
              <ul className="cx-ch">
                {asks.map((a) => (
                  <li key={a.ask}>
                    <span>{askName(t, a.ask)}</span>
                    <span className="cx-bar" aria-hidden="true"><i style={{ width: `${Math.round((a.count / asksFrom) * 100)}%` }} /></span>
                    <b>{a.count}</b>
                  </li>
                ))}
              </ul>
              <p className="cx-note">{plural(t, "lib_asks_note", asksFrom)}</p>
            </section>
          )}

          <section>
            <h3>{t.lib_why}</h3>
            <p>{x.why}</p>
          </section>

          <div className="cx-pair">
            <section className="cx-box cx-box-flags">
              <h3>{t.lib_flags}</h3>
              <ul className="cx-flags">{x.flags.map((f) => <li key={f}>{f}</li>)}</ul>
            </section>
            <section className="cx-box cx-box-todo">
              <h3>{t.lib_todo}</h3>
              <ul className="cx-todo">{x.todo.map((f) => <li key={f}>{f}</li>)}</ul>
            </section>
          </div>

          <section>
            <h3>{t.lib_report}</h3>
            <p>{t.paid_s6_2}</p>
            <p><a href="/paid">{t.lib_report_link} →</a></p>
          </section>

          {s.examples.length > 0 && (
            <section>
              <h3>{s.examples.length === 1 ? t.lib_example : t.lib_examples}</h3>
              {s.examples.map((e, i) => {
                const tr = e.lang !== lang ? e.translation[lang] : undefined;
                const from = langName(t, e.lang);
                const how = channelName(t, e.channel);
                return (
                  <figure className="cx-ex" key={i}>
                    <figcaption className="cx-tag">{tr ? `${t.lib_original}, ${from}` : from} · {how}{e.kind === "retold" ? ` · ${t.lib_retold}` : ""}</figcaption>
                    <blockquote lang={e.lang === "fr" ? "fr" : "en"}>{e.text}</blockquote>
                    {tr && <p className="cx-tr" lang={lang}><span className="cx-tag">{t.lib_translation}</span>{tr}</p>}
                    <a className="cx-try" href={`/?text=${encodeURIComponent(e.text)}`}>{t.lib_try} →</a>
                  </figure>
                );
              })}
            </section>
          )}
        </div>

        <footer className="cx-sheet-foot">
          <a className="cx-cta" href="/">{t.lib_check_like} →</a>
          <button type="button" className="cx-close" onClick={onClose}>{t.lib_close}</button>
        </footer>
      </div>
    </div>
  );
}
