import { useRef, useState } from "react";
import { fill, type Dict, type Lang } from "./i18n";
import Icon from "./icons";

// "I already paid": money or a code has already gone. One page, one first tap, then the steps in the order that can still
// save money: the operator or bank, the proof, the case sheet, the second scam, the family, the report.
// Every number here is an official line recorded in huawei_ict/design/ALREADY_PAID.md or api/checkam/advice.py.
// Nothing typed on this page is sent anywhere: the case sheet and the warning are built on the phone.
const WHAT = ["momo", "bank", "code", "other"] as const;
type What = (typeof WHAT)[number];
const WHERE = ["mtn", "orange", "bank"] as const;
type Where = (typeof WHERE)[number];

// a link from a verdict says what the person already did
function fromLink(): What | "" {
  const f = new URLSearchParams(location.search).get("for");
  return f === "money" ? "momo" : f === "code" ? "code" : "";
}

const tel = (n: string) => `tel:${n.replace(/\s/g, "").replace("#", "%23")}`;
const wa = (n: string) => `https://wa.me/237${n.replace(/\s/g, "")}`;

function Call({ n, t }: { n: string; t: Dict }) {
  return <a className="num-link" href={tel(n)}><Icon name="phone" />{fill(t.paid_call, { n })}</a>;
}
function WhatsApp({ n, t }: { n: string; t: Dict }) {
  return <a className="num-link" href={wa(n)} target="_blank" rel="noopener"><Icon name="chat" />{fill(t.paid_wa, { n })}</a>;
}

async function copyText(s: string): Promise<boolean> {
  try { await navigator.clipboard.writeText(s); return true; } catch { return false; }
}

export default function Paid({ t, lang }: { t: Dict; lang: Lang }) {
  const [what, setWhat] = useState<What | "">(fromLink);
  const [where, setWhere] = useState<Where | "">("");
  const [proof, setProof] = useState<number[]>([]);
  const [f, setF] = useState({ number: "", name: "", amount: "", when: "", txn: "", story: "" });
  const [copied, setCopied] = useState<"" | "sheet" | "warn">("");
  const [failed, setFailed] = useState<"" | "sheet" | "warn">("");
  const steps = useRef<HTMLDivElement>(null);
  const set = (k: keyof typeof f) => (e: React.ChangeEvent<HTMLInputElement | HTMLTextAreaElement>) => { setF((had) => ({ ...had, [k]: e.target.value })); setCopied(""); };

  function pick(w: What) {
    setWhat(w);
    setWhere(w === "bank" ? "bank" : "");
    requestAnimationFrame(() => steps.current?.querySelector("h2")?.focus());
  }

  const how = [what && (t[`paid_what_${what}` as keyof Dict] as string), where && (t[`paid_where_${where}` as keyof Dict] as string)].filter(Boolean).join(", ");
  const none = t.paid_none;
  const colon = lang === "fr" ? " :" : ":";  // French puts a non-breaking space before the colon
  const sheetText = [
    t.paid_sheet_title,
    "",
    `${t.paid_f_how}${colon} ${how || none}`,
    `${t.paid_f_number}${colon} ${f.number.trim() || none}`,
    `${t.paid_f_name}${colon} ${f.name.trim() || none}`,
    `${t.paid_f_amount}${colon} ${f.amount.trim() || none}`,
    `${t.paid_f_when}${colon} ${f.when ? f.when.replace("T", " ") : none}`,
    `${t.paid_f_txn}${colon} ${f.txn.trim() || none}`,
    `${t.paid_f_story}${colon}`,
    f.story.trim() || none,
    "",
    t.paid_sheet_note,
  ].join("\n");

  const story = f.story.trim().replace(/[.\s]+$/, "").slice(0, 200);
  const warn = fill(t.paid_warn, {
    number: f.number.trim() ? fill(t.paid_warn_number, { number: f.number.trim() }) : "",
    story: story ? fill(t.paid_warn_story, { story }) : "",
  });

  async function copy(which: "sheet" | "warn") {
    const ok = await copyText(which === "sheet" ? sheetText : warn);
    setCopied(ok ? which : "");
    setFailed(ok ? "" : which);
  }
  function download() {
    const url = URL.createObjectURL(new Blob(["﻿" + sheetText], { type: "text/plain;charset=utf-8" }));
    const a = document.createElement("a");
    a.href = url;
    a.download = t.paid_file;
    document.body.appendChild(a);
    a.click();
    a.remove();
    setTimeout(() => URL.revokeObjectURL(url), 1000);
  }
  function share() {
    if (navigator.share) navigator.share({ text: warn }).catch(() => {});
    else window.open(`https://wa.me/?text=${encodeURIComponent(warn)}`, "_blank", "noopener");
  }

  return (
    <section className="paid-page">
      <h1>{t.paid_title}</h1>
      <p className="lede">{t.paid_sub}</p>

      <fieldset className="paid-what">
        <legend>{t.paid_q}</legend>
        <div className="paid-choices">
          {WHAT.map((w) => (
            <button key={w} type="button" aria-pressed={what === w} className={what === w ? "on" : ""} onClick={() => pick(w)}>
              {t[`paid_what_${w}` as keyof Dict] as string}
            </button>
          ))}
        </div>
      </fieldset>

      {what && (
        <div className="paid-steps" ref={steps}>
          <section className="sheet paid-step first" aria-labelledby="paid-s1">
            <h2 id="paid-s1" tabIndex={-1}><span>1</span>{t.paid_s1}</h2>
            {what === "code" && <ul className="do"><li>{t.paid_code_1}</li><li>{t.paid_code_2}</li></ul>}
            {what === "other" && <p>{t.paid_other_1}</p>}
            <p className="paid-label">{t.paid_where}</p>
            <div className="paid-where" role="group" aria-label={t.paid_where}>
              {WHERE.map((w) => (
                <button key={w} type="button" aria-pressed={where === w} className={where === w ? "chip on" : "chip"} onClick={() => setWhere(w)}>
                  {t[`paid_where_${w}` as keyof Dict] as string}
                </button>
              ))}
            </div>
            {where === "mtn" && (
              <ol className="paid-ops">
                <li>{t.paid_mtn_1} <span className="nums"><a className="num-link" href={tel("*126#")}><Icon name="phone" />{fill(t.paid_dial, { n: "*126#" })}</a></span></li>
                <li>{t.paid_mtn_2} <span className="nums"><Call n="8787" t={t} /><WhatsApp n="650 52 87 87" t={t} /><WhatsApp n="683 00 87 87" t={t} /></span></li>
                <li>{t.paid_mtn_3}</li>
              </ol>
            )}
            {where === "orange" && (
              <ol className="paid-ops">
                <li>{t.paid_orange_1} <span className="nums"><Call n="8900" t={t} /></span></li>
                <li>{t.paid_orange_2} <span className="nums"><WhatsApp n="698 71 71 71" t={t} /></span></li>
                <li>{t.paid_orange_3}</li>
              </ol>
            )}
            {where === "bank" && <ol className="paid-ops"><li>{t.paid_bank_1}</li></ol>}
            {where && <p className="paid-say"><b>{t.paid_say_title}</b> {t.paid_say}</p>}
          </section>

          <section className="sheet paid-step" aria-labelledby="paid-s2">
            <h2 id="paid-s2"><span>2</span>{t.paid_s2}</h2>
            <p>{t.paid_s2_sub}</p>
            <ul className="paid-proof">
              {t.paid_proof.map((p, i) => (
                <li key={p}><label><input type="checkbox" checked={proof.includes(i)} onChange={() => setProof((had) => (had.includes(i) ? had.filter((x) => x !== i) : [...had, i]))} /><span>{p}</span></label></li>
              ))}
            </ul>
          </section>

          <section className="sheet paid-step" aria-labelledby="paid-s3">
            <h2 id="paid-s3"><span>3</span>{t.paid_s3}</h2>
            <p>{t.paid_s3_sub}</p>
            <div className="task-form paid-form">
              <label className="field"><span>{t.paid_f_number}</span><input value={f.number} onChange={set("number")} maxLength={40} inputMode="tel" autoComplete="off" /></label>
              <label className="field"><span>{t.paid_f_name}</span><input value={f.name} onChange={set("name")} maxLength={80} autoComplete="off" /></label>
              <label className="field"><span>{t.paid_f_amount}</span><input value={f.amount} onChange={set("amount")} maxLength={20} inputMode="numeric" autoComplete="off" /></label>
              <label className="field"><span>{t.paid_f_when}</span><input type="datetime-local" value={f.when} onChange={set("when")} /></label>
              <label className="field"><span>{t.paid_f_txn}</span><input value={f.txn} onChange={set("txn")} maxLength={60} autoComplete="off" /></label>
              <label className="field"><span>{t.paid_f_story}</span><textarea value={f.story} onChange={set("story")} maxLength={1500} rows={3} placeholder={t.paid_f_story_ph} /></label>
            </div>
            <pre className="paid-sheet" aria-label={t.paid_sheet_title}>{sheetText}</pre>
            <div className="paid-btns">
              <button type="button" className="ghost" onClick={() => void copy("sheet")}><Icon name="copy" />{copied === "sheet" ? t.paid_copied : t.paid_copy}</button>
              <button type="button" className="ghost" onClick={download}><Icon name="download" />{t.paid_download}</button>
            </div>
            {failed === "sheet" && <p className="error" role="alert">{t.paid_copy_fail}</p>}
            <p className="muted small">{t.paid_private}</p>
          </section>

          <section className="sheet paid-step" aria-labelledby="paid-s4">
            <h2 id="paid-s4"><span>4</span>{t.paid_s4}</h2>
            <p>{t.paid_s4_1}</p>
            <p>{t.paid_s4_2}</p>
            <p>{t.paid_s4_3} <span className="nums">{["690 009 500", "690 009 300", "690 009 200"].map((n) => <code key={n}>{n}</code>)}</span></p>
            <p>{t.paid_s4_4} <span className="nums"><Call n="8787" t={t} /></span></p>
            <p><a href="/">{t.paid_s4_check}</a></p>
          </section>

          <section className="sheet paid-step" aria-labelledby="paid-s5">
            <h2 id="paid-s5"><span>5</span>{t.paid_s5}</h2>
            <p>{t.paid_s5_sub}</p>
            <blockquote className="paid-warn">{warn}</blockquote>
            <div className="paid-btns">
              <button type="button" className="ghost" onClick={() => void copy("warn")}><Icon name="copy" />{copied === "warn" ? t.paid_copied : t.paid_copy}</button>
              <button type="button" className="ghost" onClick={share}><Icon name="share" />{t.paid_share}</button>
            </div>
            {failed === "warn" && <p className="error" role="alert">{t.paid_copy_fail}</p>}
          </section>

          <section className="sheet paid-step" aria-labelledby="paid-s6">
            <h2 id="paid-s6"><span>6</span>{t.paid_s6}</h2>
            <ul className="do">
              <li>{t.paid_s6_1}</li>
              <li>{t.paid_s6_2} <span className="nums"><Call n="8202" t={t} /></span></li>
            </ul>
            <p>{t.paid_s6_3}</p>
          </section>

          <p className="paid-care">{t.paid_care}</p>
          <p className="sr-only" role="status">{copied ? t.paid_copied : ""}</p>
        </div>
      )}
    </section>
  );
}
