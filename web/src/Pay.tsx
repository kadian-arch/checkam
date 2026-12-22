import { inLanguage } from "./api";
import { useRef, useState } from "react";
import { fill, type Dict, type Lang } from "./i18n";
import { useCheckRun } from "./checkRun";
import VerdictReport from "./VerdictReport";
import { questionsFor } from "./payQuestions";

// "Before you pay": the person is about to send money. A few facts about the demand become one check, so the loss is
// stopped before money moves. The words go to the normal pipeline: the demand to pay, the amount and the channel are
// written out in the text, and the channel and "wants money" also go in the context the agents already read.
const HOW = ["sms", "whatsapp", "call", "in_person", "social", "other"] as const;
type How = (typeof HOW)[number];

export default function Pay({ t, lang }: { t: Dict; lang: Lang }) {
  const [who, setWho] = useState("");
  const [amount, setAmount] = useState("");
  const [how, setHow] = useState<How | "">("");
  const [reason, setReason] = useState("");
  const [paste, setPaste] = useState("");
  const { busy, stage, card, setCard, err, run } = useCheckRun(t);
  const formTop = useRef<HTMLHeadingElement>(null);
  const label = (h: How) => t[`pay_how_${h}` as keyof Dict] as string;
  const ready = !!(amount.trim() || reason.trim() || paste.trim());

  function compose(): string {
    const sum = amount.trim().replace(/[^0-9 .,]/g, "").trim();
    const parts = [
      sum ? fill(t.pay_c_ask, { amount: `${sum} FCFA` }) : t.pay_c_ask_any,
      who.trim() && fill(t.pay_c_who, { who: who.trim() }),
      how && fill(t.pay_c_how, { how: label(how) }),
      reason.trim() && fill(t.pay_c_reason, { reason: reason.trim().replace(/[.\s]+$/, "") }),
    ].filter(Boolean).join(" ");
    // a pasted message is the main evidence; what the person told us about the demand goes with it, like a follow-up note
    return paste.trim() ? `${paste.trim()}\n\n(${parts})` : parts;
  }

  function submit(e: React.FormEvent) {
    e.preventDefault();
    if (!ready || busy) return;
    void run({ text: compose().slice(0, 4000), sender: who.trim().slice(0, 80), language: lang, context: { channel: how || undefined, wants: ["money"] } });
  }

  if (card) {
    const qs = questionsFor(card.scheme);
    const qtext = t.pay_q as Record<string, string>;
    return (
      <section className="pay-page report-wrap" id="check">
        <VerdictReport card={inLanguage(card, lang)} t={t}
          onAgain={() => { setCard(null); setReason(""); setPaste(""); setAmount(""); setWho(""); setHow(""); requestAnimationFrame(() => formTop.current?.focus()); }}
          extra={
            <div className="pay-box">
              <p className="pay-unsure"><b>{t.pay_unsure}</b></p>
              <section className="sheet pay-ask" aria-labelledby="pay-ask-h">
                <h2 id="pay-ask-h">{t.pay_ask_title}</h2>
                <ol>{qs.map((id) => <li key={id}>{qtext[id]}</li>)}</ol>
                <p className="muted small">{t.pay_ask_note}</p>
              </section>
            </div>
          } />
      </section>
    );
  }

  return (
    <section className="pay-page">
      <h1 tabIndex={-1} ref={formTop}>{t.pay_title}</h1>
      <p className="lede">{t.pay_sub}</p>
      <form className="task-form" onSubmit={submit} aria-busy={busy}>
        <label className="field">
          <span>{t.pay_who}</span>
          <input value={who} onChange={(e) => setWho(e.target.value)} maxLength={80} placeholder={t.pay_who_ph} disabled={busy} autoComplete="off" />
        </label>
        <label className="field">
          <span>{t.pay_amount}</span>
          <input value={amount} onChange={(e) => setAmount(e.target.value)} maxLength={20} inputMode="numeric" placeholder={t.pay_amount_ph} disabled={busy} autoComplete="off" />
        </label>
        <fieldset className="field how">
          <legend>{t.pay_how}</legend>
          <div className="chips">
            {HOW.map((h) => (
              <button key={h} type="button" aria-pressed={how === h} className={how === h ? "chip on" : "chip"} disabled={busy}
                onClick={() => setHow(how === h ? "" : h)}>{label(h)}</button>
            ))}
          </div>
        </fieldset>
        <label className="field">
          <span>{t.pay_reason}</span>
          <input value={reason} onChange={(e) => setReason(e.target.value)} maxLength={300} placeholder={t.pay_reason_ph} disabled={busy} />
        </label>
        <label className="field">
          <span>{t.pay_paste}</span>
          <textarea value={paste} onChange={(e) => setPaste(e.target.value)} maxLength={3000} rows={4} placeholder={t.pay_paste_ph} disabled={busy} />
        </label>
        <p className="pay-unsure"><b>{t.pay_unsure}</b></p>
        <button className="primary" type="submit" disabled={!ready || busy}>{busy ? t.checking : t.pay_submit}<span aria-hidden>→</span></button>
        {!ready && !busy && <p className="muted small">{t.pay_need}</p>}
        <p className="sr-only" role="status">{busy ? stage : ""}</p>
        {busy && <p className="muted" aria-hidden>{stage}…</p>}
        {err && <p className="error" role="alert">{err}</p>}
      </form>
    </section>
  );
}
