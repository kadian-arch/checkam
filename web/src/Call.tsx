import { SpeakPick } from "./SpeakPick";
import { useEffect, useRef, useState } from "react";
import type { Dict, Lang } from "./i18n";
import type { Context } from "./api";
import type { Speech } from "./voice";
import { useCheckRun } from "./checkRun";
import { canDictate, useDictation } from "./dictation";
import VoiceHelp from "./VoiceHelp";
import VerdictReport from "./VerdictReport";
import { callQuestion } from "./payQuestions";
import { callRisk } from "./callRisk";

// "I am on a call": a suspicious call is happening now. Nothing here records or listens to the call; the person taps what
// the caller is asking for, or types it, or says it into the microphone if the phone allows it during a call. The answer comes first in three words, then one line why
// and the one question to put to the caller.
const ASKS = ["money", "code", "link", "app", "agent", "secret"] as const;
type Ask = (typeof ASKS)[number];
// what each quick button tells the agents, in the context fields they already read
const WANTS: Partial<Record<Ask, string>> = { money: "money", code: "code", link: "link", agent: "money" };

const SHORT = { scam: "stop", suspicious: "careful", cant_tell: "careful", looks_genuine: "normal" } as const;

export default function Call({ t, lang }: { t: Dict; lang: Lang }) {
  const [text, setText] = useState("");
  const [asks, setAsks] = useState<Ask[]>([]);
  const [dictated, setDictated] = useState(false);
  const [full, setFull] = useState(false);
  const { busy, stage, card, setCard, err, run } = useCheckRun(t);
  const { dictate, mic, choosing, listening, voiceMsg, speech, voiceHelp, setVoiceHelp } =
    useDictation(t, lang, (said) => { setDictated(true); setText((was) => (was ? was + " " : "") + said); });
  const answer = useRef<HTMLHeadingElement>(null);
  const formTop = useRef<HTMLHeadingElement>(null);
  useEffect(() => { if (card && !full) answer.current?.focus(); }, [card, full]);
  const label = (a: Ask) => t[`call_ask_${a}` as keyof Dict] as string;
  const ready = !!(text.trim() || asks.length);
  const risk = callRisk(asks);

  function submit(e: React.FormEvent) {
    e.preventDefault();
    if (!ready || busy) return;
    const parts = [t.call_c_intro];
    if (asks.length) parts.push(`${t.call_c_asks} ${asks.map(label).join("; ")}.`);
    if (text.trim()) parts.push(`${t.call_c_says} ${text.trim()}`);
    const wants = [...new Set(asks.map((a) => WANTS[a]).filter(Boolean) as string[])];
    const context: Context = { channel: "call" };
    if (wants.length) context.wants = wants;
    if (dictated) context.dictated = true;
    void run({ text: parts.join(" ").slice(0, 4000), sender: "", language: lang, context });
  }

  function again() {
    setCard(null);
    setFull(false);
    setText("");
    setAsks([]);
    setDictated(false);
    requestAnimationFrame(() => formTop.current?.focus());
  }

  if (card && full) {
    return <section className="report-wrap" id="check"><VerdictReport card={card} t={t} onAgain={again} /></section>;
  }

  if (card) {
    const kind = card.quiet ? "normal" : SHORT[card.verdict];
    const why = card.why[0]?.text || card.headline;
    const q = (t.pay_q as Record<string, string>)[callQuestion(card.scheme)];
    return (
      <section className="call-page">
        <div className={`call-answer ${kind}`}>
          <h1 tabIndex={-1} ref={answer}>{t[`call_short_${kind}` as keyof Dict] as string}</h1>
          <p className="call-why">{why}</p>
          {/* after "hang up" the page never asks the person to keep talking: the question is only for a careful or unsure answer */}
          {kind === "stop" ? <p className="call-q">{t.call_hangup}</p> : <p className="call-q"><b>{t.call_ask_them}</b> {q}</p>}
        </div>
        <div className="call-actions">
          <button className="primary" type="button" onClick={again}>{t.call_again}</button>
          <button className="ghost" type="button" onClick={() => setFull(true)}>{t.call_full}</button>
        </div>
        <p className="call-privacy">{t.call_no_record}</p>
      </section>
    );
  }

  return (
    <section className="call-page">
      <h1 tabIndex={-1} ref={formTop}>{t.call_title}</h1>
      <p className="call-privacy">{t.call_no_record}</p>
      <form className="task-form" onSubmit={submit} aria-busy={busy}>
        {/* the buttons come first: many phones will not let a page use the microphone while a call is going on */}
        <fieldset className="field call-asks">
          <legend>{t.call_asks}</legend>
          <div className="chips">
            {ASKS.map((a) => (
              <button key={a} type="button" aria-pressed={asks.includes(a)} className={asks.includes(a) ? "chip on" : "chip"} disabled={busy}
                onClick={() => setAsks((had) => (had.includes(a) ? had.filter((x) => x !== a) : [...had, a]))}>{label(a)}</button>
            ))}
          </div>
          <div className={`call-meter ${risk}`} role="status">
            <span className="call-meter-bar" aria-hidden><i /><i /><i /></span>
            <p>{t[`call_meter_${risk}` as keyof Dict] as string}</p>
          </div>
        </fieldset>
        <label className="field">
          <span>{t.call_what}</span>
          <textarea value={text} onChange={(e) => setText(e.target.value)} rows={3} maxLength={3000} placeholder={t.call_what_ph} disabled={busy} />
        </label>
        {canDictate && (
          <div className="call-mic">
            <p className="call-mic-note">{t.call_mic_note}</p>
            <button type="button" className={listening ? "tool mic on" : "tool mic"} disabled={busy} aria-pressed={listening} aria-expanded={choosing} aria-label={listening ? t.voice_stop : t.call_speak} onClick={mic}>
              <svg viewBox="0 0 24 24" aria-hidden><path d="M12 3a3 3 0 0 1 3 3v6a3 3 0 0 1-6 0V6a3 3 0 0 1 3-3z M5 11a7 7 0 0 0 14 0 M12 18v3" /></svg>
              <span>{listening ? t.voice_stop : t.call_speak}</span>
            </button>
            {choosing && <SpeakPick t={t} speech={speech} disabled={busy} pick={(l) => { void dictate(l); }} />}
          </div>
        )}
        {voiceHelp && <VoiceHelp t={t} help={voiceHelp} retry={() => { setVoiceHelp(null); void dictate(); }} close={() => setVoiceHelp(null)} />}
        {(voiceMsg || !canDictate) && <p className="voice-msg" role="status" aria-live="polite">{voiceMsg || t.voice_hint}</p>}
        <button className="primary big" type="submit" disabled={!ready || busy}>{busy ? t.checking : t.check}<span aria-hidden>→</span></button>
        <p className="sr-only" role="status">{busy ? stage : ""}</p>
        {busy && <p className="muted" aria-hidden>{stage}…</p>}
        {err && <p className="error" role="alert">{err}</p>}
      </form>
    </section>
  );
}
