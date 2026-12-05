import { useEffect, useMemo, useState } from "react";
import data from "./content/library.json";
import "./content/content.css";

type Lang = "en" | "fr";

const T = {
  en: {
    title: "Scam scripts seen in Cameroon",
    lede: "These are the scams in our labelled data, grouped by how they work. Each card says how it starts, why people fall for it, the red flags and what to do.",
    meta: "{scams} scam messages out of {total} labelled messages from the Stop Arnaque 237 data. Updated {date}.",
    cta: "Got one of these? Check it",
    all: "All", search: "Search the scripts", searchLabel: "Search by word", filter: "Filter by scheme",
    seen: "{n} messages in our data", seen_one: "1 message in our data",
    starts: "How it starts", why: "Why it works", flags: "Red flags", todo: "What to do",
    example: "Real example", examples: "Real examples", original: "Original", translation: "Translation",
    langs: { en: "English", fr: "French", pidgin: "Pidgin", mixed: "Mixed" } as Record<string, string>,
    retold: "told by the person who got it",
    empty: "No script matches. Try another word, or check your message directly.",
    privacy: "Numbers, names and links were removed from the examples. A number shows as 6XX XXX XXX.",
    small: "Some groups hold only one or two messages. They are real cases, but our data is small.",
  },
  fr: {
    title: "Les scénarios d'arnaque vus au Cameroun",
    lede: "Voici les arnaques de nos données étiquetées, regroupées selon leur fonctionnement. Chaque fiche dit comment ça commence, pourquoi on se fait avoir, les signaux d'alerte et quoi faire.",
    meta: "{scams} messages d'arnaque sur {total} messages étiquetés des données Stop Arnaque 237. Mis à jour le {date}.",
    cta: "Vous avez reçu un message comme ça ? Vérifiez-le",
    all: "Tous", search: "Chercher dans les scénarios", searchLabel: "Chercher par mot", filter: "Filtrer par type d'arnaque",
    seen: "{n} messages dans nos données", seen_one: "1 message dans nos données",
    starts: "Comment ça commence", why: "Pourquoi ça marche", flags: "Signaux d'alerte", todo: "Quoi faire",
    example: "Exemple réel", examples: "Exemples réels", original: "Original", translation: "Traduction",
    langs: { en: "anglais", fr: "français", pidgin: "pidgin", mixed: "mélangé" } as Record<string, string>,
    retold: "raconté par la personne qui l'a reçu",
    empty: "Aucun scénario ne correspond. Essayez un autre mot, ou vérifiez directement votre message.",
    privacy: "Les numéros, noms et liens ont été retirés des exemples. Un numéro apparaît comme 6XX XXX XXX.",
    small: "Certains groupes n'ont qu'un ou deux messages. Ce sont de vrais cas, mais nos données sont peu nombreuses.",
  },
} as const;

type Text = { name: string; starts: string; why: string; flags: string[]; todo: string[] };
type Example = { lang: string; channel: string; kind: string; text: string; translation: Partial<Record<Lang, string>> };
type Scheme = { key: string; count: number; en: Text; fr: Text; examples: Example[] };
const LIB = data as { generated: string; labelled_messages: number; scam_messages: number; schemes: Scheme[] };

const fold = (s: string) => s.normalize("NFD").replace(/[̀-ͯ]/g, "").toLowerCase();
const fill = (s: string, v: Record<string, string | number>) => s.replace(/\{(\w+)\}/g, (_, k) => String(v[k] ?? ""));

function day(iso: string, lang: Lang) {
  const d = new Date(`${iso}T12:00:00`);
  return isNaN(d.getTime()) ? iso : d.toLocaleDateString(lang === "fr" ? "fr-FR" : "en-GB", { day: "numeric", month: "long", year: "numeric" });
}

function haystack(s: Scheme, lang: Lang) {
  const x = s[lang];
  return fold([x.name, x.starts, x.why, ...x.flags, ...x.todo, ...s.examples.flatMap((e) => [e.text, e.translation[lang] ?? ""])].join(" "));
}

export default function Library({ lang }: { lang: Lang }) {
  const t = T[lang];
  const [pick, setPick] = useState("all");
  const [q, setQ] = useState("");
  useEffect(() => { document.title = `${t.title} · CheckAm`; }, [t.title]);

  const index = useMemo(() => LIB.schemes.map((s) => ({ s, hay: haystack(s, lang) })), [lang]);
  const words = fold(q).split(/\s+/).filter(Boolean);
  const shown = index.filter(({ s, hay }) => (pick === "all" || s.key === pick) && words.every((w) => hay.includes(w))).map(({ s }) => s);

  return (
    <div className="cx">
      <h1>{t.title}</h1>
      <p className="lede">{t.lede}</p>
      <p className="meta">{fill(t.meta, { scams: LIB.scam_messages, total: LIB.labelled_messages, date: day(LIB.generated, lang) })}</p>
      <a className="cx-cta" href="/">{t.cta} →</a>

      <div className="cx-tools">
        <input className="cx-search" type="search" value={q} onChange={(e) => setQ(e.target.value)} placeholder={t.search} aria-label={t.searchLabel} />
      </div>
      <div className="cx-chips" role="group" aria-label={t.filter}>
        <button type="button" className="cx-chip" aria-pressed={pick === "all"} onClick={() => setPick("all")}>{t.all}</button>
        {LIB.schemes.map((s) => (
          <button key={s.key} type="button" className="cx-chip" aria-pressed={pick === s.key} onClick={() => setPick(pick === s.key ? "all" : s.key)}>
            {s[lang].name}<small>{s.count}</small>
          </button>
        ))}
      </div>

      <div aria-live="polite">
        {shown.length === 0 ? <p className="cx-empty">{t.empty}</p> : (
          <div className="cx-grid">
            {shown.map((s) => <Card key={s.key} s={s} lang={lang} />)}
          </div>
        )}
      </div>

      <p className="meta" style={{ marginTop: 24 }}>{t.privacy} {t.small}</p>
      <a className="cx-cta" href="/">{t.cta} →</a>
    </div>
  );
}

function Card({ s, lang }: { s: Scheme; lang: Lang }) {
  const t = T[lang];
  const x = s[lang];
  return (
    <article className="cx-card" id={s.key}>
      <h3>{x.name}</h3>
      <p className="cx-count">{s.count === 1 ? t.seen_one : fill(t.seen, { n: s.count })}</p>
      <h4>{t.starts}</h4>
      <p>{x.starts}</p>
      <h4>{t.why}</h4>
      <p>{x.why}</p>
      <h4>{t.flags}</h4>
      <ul className="cx-flags">{x.flags.map((f) => <li key={f}>{f}</li>)}</ul>
      <h4>{t.todo}</h4>
      <ul className="cx-todo">{x.todo.map((f) => <li key={f}>{f}</li>)}</ul>
      {s.examples.length > 0 && <h4>{s.examples.length === 1 ? t.example : t.examples}</h4>}
      {s.examples.map((e, i) => {
        const tr = e.lang !== lang ? e.translation[lang] : undefined;
        const from = t.langs[e.lang] ?? e.lang;
        return (
          <blockquote className="cx-ex" key={i}>
            <span className="cx-tag">{tr ? `${t.original}, ${from}` : from}{e.kind === "retold" ? ` · ${t.retold}` : ""}</span>
            <span lang={e.lang === "fr" ? "fr" : "en"}>{e.text}</span>
            {tr && <span className="cx-tr" lang={lang}><span className="cx-tag">{t.translation}</span>{tr}</span>}
          </blockquote>
        );
      })}
    </article>
  );
}
