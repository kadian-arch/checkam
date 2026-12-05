import { useEffect } from "react";
import data from "./content/results.json";
import "./content/content.css";

type Lang = "en" | "fr";

const T = {
  en: {
    title: "Measured results",
    lede: "How well CheckAm tells scams from genuine messages, as measured. We show the blind run next to the tuned runs, because the tuned ones flatter us.",
    set: "Test set: the {size} labelled messages of the Stop Arnaque 237 data ({scams} scams, {genuine} genuine).",
    cta: "Check a message",
    defs_title: "What the numbers mean",
    d_prec: "Precision", d_prec_t: "Of the messages we flagged, the share that were scams.",
    d_rec: "Recall", d_rec_t: "Of the scams, the share we flagged.",
    d_fa: "False alarm", d_fa_t: "A genuine message we flagged. Lower is better.",
    d_flag: "Flagged", d_flag_t: "Our answer was Scam or Be careful.",
    table_title: "Blind and tuned runs",
    c_run: "Run", c_msgs: "Messages", c_date: "Date", c_prec: "Precision", c_rec: "Recall", c_fa: "False alarms",
    blind: "blind", tuned: "tuned",
    r_blind: "First blind run: messages never studied", r_tuned_rules_model: "Tuned: rules and hosted model (current)", r_tuned_rules_only: "Tuned: rules only, no model",
    of: "{a} of {b}",
    tuned_means: "Tuned means we read our mistakes on these same messages and changed the rules until they passed. So the tuned figures are optimistic for messages unlike these. The blind run scored messages nobody had looked at while writing the rules, so it is the fairer guide.",
    notes_title: "How it was measured",
    n1: "Each message is checked by the full system with its own record hidden, and every near copy of it hidden too (75 percent or more of the same wording). The sender shown on the phone is given.",
    n2: "The blind run is the training part of the data minus the 70 messages we studied while writing rules: {n} messages ({scams} scams, {genuine} genuine).",
    n3: "The 180 genuine messages are operator, bank and service messages. We have no measured false alarm rate yet for everyday messages from friends, schools or shops.",
    n4: "A set of real messages from outside the team is being collected. Its result will be shown here once, whatever it is.",
    forensics_title: "Screenshot tamper hints",
    synthetic: "synthetic",
    f_lede: "These figures come from images we made ourselves, not from real forgeries. They show what the signals catch on careless edits. A careful forgery can pass.",
    c_case: "Kind of image", c_flagged: "Flagged as edited",
    cases: {
      clean: "Clean JPEG", clean_forwarded: "Clean JPEG, forwarded (saved twice)", pasted: "Text pasted over a region",
      pasted_resaved: "Pasted, then saved again", copy_move: "Region copied to another place", exif_editor: "Editor name in the file data",
      pasted_with_matching_grain: "Pasted with matching grain", png_clean: "Clean PNG", png_pasted: "PNG with pasted text",
      png_same_message_twice: "Clean PNG showing the same message twice", jpeg_same_message_twice: "Clean JPEG showing the same message twice",
      photo_png_copy_move: "Photo PNG, region copied to another place",
    } as Record<string, string>,
    f_good_clean: "lower is better", f_good_edit: "higher is better",
    source: "Source file", updated: "Page data built on {date}.",
  },
  fr: {
    title: "Résultats mesurés",
    lede: "À quel point CheckAm distingue les arnaques des vrais messages, tel que mesuré. Nous montrons le test à l'aveugle à côté des tests ajustés, car ceux-ci nous flattent.",
    set: "Jeu de test : les {size} messages étiquetés des données Stop Arnaque 237 ({scams} arnaques, {genuine} vrais messages).",
    cta: "Vérifier un message",
    defs_title: "Ce que veulent dire les chiffres",
    d_prec: "Précision", d_prec_t: "Parmi les messages signalés, la part qui étaient des arnaques.",
    d_rec: "Rappel", d_rec_t: "Parmi les arnaques, la part que nous avons signalée.",
    d_fa: "Fausse alerte", d_fa_t: "Un vrai message que nous avons signalé. Moins, c'est mieux.",
    d_flag: "Signalé", d_flag_t: "Notre réponse était Arnaque ou Prudence.",
    table_title: "Tests à l'aveugle et tests ajustés",
    c_run: "Test", c_msgs: "Messages", c_date: "Date", c_prec: "Précision", c_rec: "Rappel", c_fa: "Fausses alertes",
    blind: "aveugle", tuned: "ajusté",
    r_blind: "Premier test à l'aveugle : messages jamais étudiés", r_tuned_rules_model: "Ajusté : règles et modèle hébergé (actuel)", r_tuned_rules_only: "Ajusté : règles seules, sans modèle",
    of: "{a} sur {b}",
    tuned_means: "Ajusté veut dire que nous avons lu nos erreurs sur ces mêmes messages et modifié les règles jusqu'à ce qu'elles passent. Les chiffres ajustés sont donc optimistes pour des messages différents. Le test à l'aveugle a porté sur des messages que personne n'avait regardés en écrivant les règles : c'est le repère le plus juste.",
    notes_title: "Comment c'est mesuré",
    n1: "Chaque message est vérifié par le système complet, avec sa propre fiche cachée, et toutes ses copies proches cachées aussi (75 % ou plus de mots en commun). L'expéditeur affiché sur le téléphone est donné.",
    n2: "Le test à l'aveugle porte sur la partie entraînement des données, moins les 70 messages étudiés en écrivant les règles : {n} messages ({scams} arnaques, {genuine} vrais messages).",
    n3: "Les 180 vrais messages sont des messages d'opérateurs, de banques et de services. Nous n'avons pas encore de taux de fausses alertes mesuré pour les messages ordinaires d'amis, d'écoles ou de boutiques.",
    n4: "Un jeu de vrais messages venus de l'extérieur de l'équipe est en cours de collecte. Son résultat sera affiché ici une seule fois, quel qu'il soit.",
    forensics_title: "Indices de retouche des captures d'écran",
    synthetic: "synthétique",
    f_lede: "Ces chiffres viennent d'images fabriquées par nous, pas de vrais faux. Ils montrent ce que les signaux attrapent sur des retouches grossières. Une retouche soignée peut passer.",
    c_case: "Type d'image", c_flagged: "Signalée comme retouchée",
    cases: {
      clean: "JPEG intact", clean_forwarded: "JPEG intact, transféré (enregistré deux fois)", pasted: "Texte collé sur une zone",
      pasted_resaved: "Collé, puis réenregistré", copy_move: "Zone copiée ailleurs", exif_editor: "Nom d'un logiciel de retouche dans le fichier",
      pasted_with_matching_grain: "Collé avec le même grain", png_clean: "PNG intact", png_pasted: "PNG avec texte collé",
      png_same_message_twice: "PNG intact montrant deux fois le même message", jpeg_same_message_twice: "JPEG intact montrant deux fois le même message",
      photo_png_copy_move: "Photo en PNG, zone copiée ailleurs",
    } as Record<string, string>,
    f_good_clean: "moins, c'est mieux", f_good_edit: "plus, c'est mieux",
    source: "Fichier source", updated: "Données de la page construites le {date}.",
  },
} as const;

type Run = {
  key: string; kind: "blind" | "tuned"; date: string; file: string; n: number; scams: number; genuine: number;
  caught: number; false_alarms: number; precision: number | null; recall: number | null; false_alarm_rate: number | null;
};
type Case = { case: string; tampered: boolean; n: number; flagged: number };
const RES = data as unknown as {
  generated: string; set: { size: number; scams: number; genuine: number }; runs: Run[];
  forensics: { date: string; file: string; cases: Case[] } | null;
};

const fill = (s: string, v: Record<string, string | number>) => s.replace(/\{(\w+)\}/g, (_, k) => String(v[k] ?? ""));
const pct = (x: number | null, lang: Lang) => x == null ? "-" : `${(x * 100).toFixed(1).replace(".", lang === "fr" ? "," : ".")}${lang === "fr" ? " %" : "%"}`;

function day(iso: string, lang: Lang) {
  const d = new Date(`${iso}T12:00:00`);
  return isNaN(d.getTime()) ? iso : d.toLocaleDateString(lang === "fr" ? "fr-FR" : "en-GB", { day: "numeric", month: "short", year: "numeric" });
}

export default function Results({ lang }: { lang: Lang }) {
  const t = T[lang];
  useEffect(() => { document.title = `${t.title} · CheckAm`; }, [t.title]);
  const blind = RES.runs.find((r) => r.kind === "blind");
  const label = (r: Run) => r.kind === "blind" ? t.r_blind : (t as unknown as Record<string, string>)[`r_${r.key}`] ?? r.key;

  return (
    <div className="cx">
      <h1>{t.title}</h1>
      <p className="lede">{t.lede}</p>
      <p className="meta">{fill(t.set, RES.set)}</p>

      <div className="cx-defs">
        <div><b>{t.d_prec}</b>{t.d_prec_t}</div>
        <div><b>{t.d_rec}</b>{t.d_rec_t}</div>
        <div><b>{t.d_fa}</b>{t.d_fa_t}</div>
        <div><b>{t.d_flag}</b>{t.d_flag_t}</div>
      </div>

      <h2>{t.table_title}</h2>
      <div className="cx-tablewrap">
        <table className="cx-table">
          <thead>
            <tr><th scope="col">{t.c_run}</th><th scope="col">{t.c_msgs}</th><th scope="col">{t.c_date}</th><th scope="col">{t.c_prec}</th><th scope="col">{t.c_rec}</th><th scope="col">{t.c_fa}</th></tr>
          </thead>
          <tbody>
            {RES.runs.map((r) => (
              <tr key={r.key} className={r.kind}>
                <th scope="row">{label(r)}<span className={`cx-badge ${r.kind}`}>{r.kind === "blind" ? t.blind : t.tuned}</span><div className="cx-src">{r.file}</div></th>
                <td className="num">{r.n}</td>
                <td className="num">{day(r.date, lang)}</td>
                <td className="num">{pct(r.precision, lang)}</td>
                <td className="num">{pct(r.recall, lang)}<div className="cx-src">{fill(t.of, { a: r.caught, b: r.scams })}</div></td>
                <td className="num">{fill(t.of, { a: r.false_alarms, b: r.genuine })}<div className="cx-src">{pct(r.false_alarm_rate, lang)}</div></td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      <p className="lede" style={{ marginTop: 14 }}>{t.tuned_means}</p>

      <h2>{t.notes_title}</h2>
      <ul className="cx-notes">
        <li>{t.n1}</li>
        {blind && <li>{fill(t.n2, { n: blind.n, scams: blind.scams, genuine: blind.genuine })}</li>}
        <li>{t.n3}</li>
        <li>{t.n4}</li>
      </ul>

      {RES.forensics && (
        <>
          <h2>{t.forensics_title}<span className="cx-badge synthetic">{t.synthetic}</span></h2>
          <p className="lede">{t.f_lede}</p>
          <div className="cx-tablewrap">
            <table className="cx-table">
              <thead><tr><th scope="col">{t.c_case}</th><th scope="col">{t.c_flagged}</th></tr></thead>
              <tbody>
                {RES.forensics.cases.map((c) => (
                  <tr key={c.case}>
                    <th scope="row">{t.cases[c.case] ?? c.case}</th>
                    <td className="num">{fill(t.of, { a: c.flagged, b: c.n })}<div className="cx-src">{c.tampered ? t.f_good_edit : t.f_good_clean}</div></td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          <p className="meta" style={{ marginTop: 8 }}>{t.source}: <span className="cx-src">{RES.forensics.file}</span> · {day(RES.forensics.date, lang)}</p>
        </>
      )}

      <p className="meta" style={{ marginTop: 28 }}>{fill(t.updated, { date: day(RES.generated, lang) })}</p>
      <a className="cx-cta" href="/">{t.cta} →</a>
    </div>
  );
}
