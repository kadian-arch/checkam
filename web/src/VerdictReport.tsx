import Contribute from "./Contribute";
import Icon from "./icons";
import { useEffect, useRef, useState } from "react";
import { api, type Card, type Evidence } from "./api";
import { fill, plural, type Dict } from "./i18n";

const TONE: Record<Card["verdict"], string> = { scam: "danger", suspicious: "caution", looks_genuine: "safe", cant_tell: "unsure" };

// evidence in words anyone can read; table names, ids and scores stay in the trace for analysts
function source(e: Evidence, t: Dict): string {
  const key = (e.table === "message" ? (e.id === "sender" ? "src_sender" : "src_route") : `src_${e.table}`) as keyof Dict;
  const label = (t[key] as string) || t.evidence;
  return e.table === "genuine_messages" && e.operator ? `${label} (${e.operator.toUpperCase()})` : label;
}

function plain(e: Evidence, t: Dict): string {
  if (e.table === "world_model") return plural(t, "n_linked", (e.count ?? 0) + 1);
  if (e.table === "genuine_messages") return e.text ? `"${e.text.slice(0, 140)}"` : "";
  if (e.table === "messages" || e.table === "nemotron") return e.detail ? `"${e.detail}"` : "";
  return e.detail ?? "";
}

export default function VerdictReport({ card, t, onAgain, askSender, followUp, extra }: { card: Card; t: Dict; onAgain: () => void; askSender?: boolean; followUp?: (who: string, answers: Record<string, string>) => void; extra?: React.ReactNode }) {
  const [who, setWho] = useState("");
  const [answers, setAnswers] = useState<Record<string, string>>({});
  const asks = followUp ? (card.asks_back ?? []) : [];
  const answered = Object.values(answers).some((a) => a.trim());
  const ready = (askSender && who.trim().length > 0) || answered;
  const answer = (id: string, a: string) => setAnswers((x) => ({ ...x, [id]: a }));
  const [flagOpen, setFlagOpen] = useState(false);
  const [flagged, setFlagged] = useState(false);
  const [flagNote, setFlagNote] = useState("");
  const [acted, setActed] = useState("");
  const [after, setAfter] = useState<string[]>([]);
  const [loadingAfter, setLoadingAfter] = useState(false);
  const titleRef = useRef<HTMLHeadingElement>(null);
  useEffect(() => { titleRef.current?.focus({ preventScroll: true }); }, []);   // the result is announced and keyboard users land on it
  const pickActed = (a: string) => {
    setActed(a);
    if (a === "nothing") { setAfter([]); return; }
    setLoadingAfter(true);
    const brands = ((card as unknown as { facts?: { brands?: string[] } }).facts?.brands) ?? [];
    api.afterAction({ acted: a, verdict: card.verdict, scheme: card.scheme ?? "", brands, why: card.why.map((w) => w.text), language: card.language })
      .then((r) => setAfter(r.steps)).catch(() => setAfter([])).finally(() => setLoadingAfter(false));
  };
  const sendFlag = (suggested: string) =>
    api.flag(card.check_id, suggested, flagNote).then(() => setFlagged(true)).catch(() => setFlagged(true));
  const showActed = card.verdict !== "looks_genuine" && !card.quiet;
  const label = (card.quiet ? t.verdict_quiet : t[`verdict_${card.verdict}` as keyof Dict]) as string;
  const twin = card.genuine_twin;
  const risky = !card.quiet && (card.verdict === "scam" || card.verdict === "suspicious");
  const share = () => {
    // the signed answer travels with the warning, so the person receiving it can check it is real
    const warn = risky ? `${t.warn_text} ` : "";
    const msg = warn + (card.receipt ? `${fill(t.share_receipt, { verdict: label })} ${card.receipt.url}` : `${fill(t.share_text, { verdict: label })} ${location.origin}`);
    if (navigator.share) navigator.share({ text: msg }).catch(() => {});
    else window.open(`https://wa.me/?text=${encodeURIComponent(msg)}`, "_blank", "noopener");
  };
  return (
    <article className={`report ${card.quiet ? "unsure" : TONE[card.verdict]}`}>
      <header className="report-head">
        <div className="stamp"><span>{label}</span></div>
        {/* the bar is as long as answers like this were right when we measured them (cautious lower bound); an answer that claims
            nothing ("can't tell", nothing risky) has no measured rate, so its bar stays short and the words say why */}
        <div className="meter" title={card.measured ? fill(t.measured_tip, { right: card.measured.right, n: card.measured.n }) : undefined}>
          <i style={{ width: `${card.measured ? Math.round(card.measured.at_least * 100) : { strong: 90, positive: 75, limited: 45, none: 20, quiet: 30 }[card.evidence_level ?? "limited"]}%` }} />
          <small>{t[`evidence_${card.evidence_level ?? "limited"}` as keyof Dict] as string}
            {card.measured && <> · {fill(t.measured_short, { pct: Math.round(card.measured.at_least * 100), right: card.measured.right, n: card.measured.n })}</>}</small>
        </div>
      </header>

      <h1 className="report-title" tabIndex={-1} ref={titleRef}>{card.headline}</h1>
      <p className="report-explain">{card.explain}</p>
      {card.qr_note && <p className="image-note" role="note">{card.qr_note}</p>}
      {card.image_note && <p className="image-note" role="note">{card.image_note}</p>}
      {card.campaign && <p className="campaign"><span className="pulse" />{fill(t.campaign_badge, { n: card.campaign.size })}</p>}
      {/* a page that opened this check can add its own box right under the answer (Before you pay: the questions to ask) */}
      {extra}

      {followUp && (askSender || asks.length > 0) && (
        // one form, one button: the sender and every answer go back together, each answer tied to its question
        <form className="sheet ask" onSubmit={(e) => { e.preventDefault(); if (ready) followUp(who.trim(), Object.fromEntries(Object.entries(answers).filter(([, a]) => a.trim()))); }}>
          {askSender && (
            <div className="ask-block">
              <h2>{t.ask_sender_title}</h2>
              <p className="muted">{t.ask_sender_sub}</p>
              <input value={who} onChange={(e) => setWho(e.target.value)} maxLength={80} placeholder={t.sender_placeholder} aria-label={t.ask_sender_title} />
            </div>
          )}
          {asks.length > 0 && (
            <div className="ask-block">
              <h2>{t.followup_title}</h2>
              <ul className="questions">
                {asks.map((q) => (
                  <li key={q.id}>
                    <p>{q.text}</p>
                    {q.kind === "yesno" ? (
                      <div className="chips" role="group" aria-label={q.text}>
                        {(["yes", "no", "unsure"] as const).map((v) => (
                          <button key={v} type="button" aria-pressed={answers[q.id] === v} className={answers[q.id] === v ? "chip on" : "chip"}
                            onClick={() => answer(q.id, answers[q.id] === v ? "" : v)}>{t[`answer_${v}` as keyof Dict] as string}</button>
                        ))}
                      </div>
                    ) : (
                      <textarea value={answers[q.id] ?? ""} onChange={(e) => answer(q.id, e.target.value)} rows={2} maxLength={q.id === "rest" ? 3000 : 300}
                        placeholder={t.followup_placeholder} aria-label={q.text} />
                    )}
                  </li>
                ))}
              </ul>
            </div>
          )}
          <button className={ready ? "primary inline ready" : "primary inline"} disabled={!ready}>{t.check_again}</button>
        </form>
      )}

      {/* the answer first: what to do comes before the reasons, so a person who reads only the top knows how to stay safe */}
      <div className={showActed ? "report-grid" : "report-grid one"}>
        {(after.length === 0 || card.dont.length > 0) && (
          <section className="sheet steps">
            {after.length === 0 && <h2>{t.do_now}</h2>}
            {after.length === 0 && <ul className="do">{card.do_now.map((d) => <li key={d}>{d}</li>)}</ul>}
            {card.dont.length > 0 && (<><h2>{t.dont}</h2><ul className="dont">{card.dont.map((d) => <li key={d}>{d}</li>)}</ul></>)}
          </section>
        )}

        {showActed && (
          <section className="sheet acted">
            <h2>{t.acted_q}</h2>
            <div className="chips">
              {(["nothing", "clicked", "code", "money", "documents", "installed"] as const).map((a) => (
                <button key={a} type="button" aria-pressed={acted === a} className={acted === a ? "chip on" : "chip"} onClick={() => pickActed(a)}>{t[`acted_${a}` as keyof Dict] as string}</button>
              ))}
            </div>
            {loadingAfter && <p className="muted small" role="status">{t.working_steps}</p>}
            {after.length > 0 && <ul className="do">{after.map((d) => <li key={d}>{d}</li>)}</ul>}
            {/* money or a code already gone: the full steps (proof, case sheet, report, warn the family) are on their own page */}
            {after.length > 0 && (acted === "money" || acted === "code") && <p className="paid-link"><a href={`/paid?for=${acted}`}>{t.paid_from_verdict} →</a></p>}
          </section>
        )}
      </div>

      {card.why.length > 0 && (
        <section className="sheet why">
          <h2>{t.why}</h2>
          <ol>
            {card.why.map((w, i) => (
              <li key={i} className={w.weight}>
                <p>{w.text}</p>
                {w.evidence.length > 0 && (
                  <details>
                    <summary>{w.evidence.length} {w.evidence.length === 1 ? t.evidence_one : t.evidence_many}</summary>
                    <ul>{w.evidence.map((e, j) => <li key={j}><b>{source(e, t)}</b>{plain(e, t) ? <span> {plain(e, t)}</span> : null}</li>)}</ul>
                  </details>
                )}
              </li>
            ))}
          </ol>
        </section>
      )}

      {twin?.text && (
        <section className="sheet twin">
          <h2>{t.twin_title} <small>{twin.operator?.toUpperCase()}</small></h2>
          <blockquote>{twin.text}</blockquote>
          {twin.only_in_yours && twin.only_in_yours.length > 0 && (
            <p className="diff"><span>{t.twin_only_yours}</span>{twin.only_in_yours.map((w) => <mark key={w}>{w}</mark>)}</p>
          )}
        </section>
      )}

      <footer className="report-actions">
        <button className="ghost" onClick={share}><Icon name="share" />{risky ? t.warn_someone : t.share}</button>
        {card.receipt && <a className="ghost" href={new URL(card.receipt.url).pathname} target="_blank" rel="noopener"><Icon name="seal" />{t.signed_answer}</a>}
        <button className="primary inline" onClick={onAgain}>{t.check_another}</button>
      </footer>
      {/* the two ways to help after an answer sit together, quieter than the answer and its actions */}
      {card.check_id && (
        <div className="report-help">
          <Contribute t={t} checkId={card.check_id} />
          <div className={flagOpen && !flagged ? "flag open" : "flag"}>
            {flagged ? <p className="muted small">{t.flag_thanks}</p> : !flagOpen ? (
              <button className="act flag-it" onClick={() => setFlagOpen(true)}><Icon name="flag" />{t.flag_open}</button>
            ) : (
              <div className="flag-box">
                <p className="small">{t.flag_ask}</p>
                <input value={flagNote} onChange={(e) => setFlagNote(e.target.value)} maxLength={300} placeholder={t.flag_note} aria-label={t.flag_note} />
                <div className="row">
                  <button className="ghost small tone-scam" onClick={() => sendFlag("scam")}>{t.flag_is_scam}</button>
                  <button className="ghost small tone-genuine" onClick={() => sendFlag("looks_genuine")}>{t.flag_is_genuine}</button>
                  <button className="ghost small tone-unsure" onClick={() => sendFlag("not_sure")}>{t.flag_not_sure}</button>
                </div>
              </div>
            )}
          </div>
        </div>
      )}
    </article>
  );
}
