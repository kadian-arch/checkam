// Words, numbers and dates of the workspace, in the reader's language. The English sentence is the key and desk.fr.json holds its
// French, so a page never shows a bare code. scripts/desk-words-selftest.mjs fails the build check when a sentence has no French.
import { useEffect, useState } from "react";
import { pickLang, type Lang } from "./i18n";
import fr from "./i18n/desk.fr.json";
import tags from "./i18n/tags.json";

const FR = fr as Record<string, string>;
const TAGS = tags as unknown as Record<string, [string, string]>;
const heard = new Set<() => void>();
let lang: Lang = pickLang();

export const deskLang = () => lang;

export function setDeskLang(next: Lang) {
  lang = next;
  try { localStorage.setItem("checkam.lang", next); } catch {}
  document.documentElement.lang = next;
  heard.forEach((f) => f());
}

// the root of the workspace listens, so a change of language redraws every page without signing out or losing the place
export function useDeskLang(): Lang {
  const [, draw] = useState(0);
  useEffect(() => {
    const f = () => draw((n) => n + 1);
    heard.add(f);
    document.documentElement.lang = lang;
    return () => { heard.delete(f); };
  }, []);
  return lang;
}

type Vars = Record<string, string | number>;

// what the server writes with a value inside: the English shape, and the French sentence around the same values
const SHAPES: [RegExp, string][] = [
  [/^Too many tries\. Try again in (\d+) s\.$/, "Trop d'essais. Réessayez dans $1 s."],
  [/^Too many requests\. Try again in (\d+) s\.$/, "Trop de demandes. Réessayez dans $1 s."],
  [/^same (\S+) (.+)$/, "même $1 : $2"],
  [/^wording overlap ([\d.]+)$/, "textes semblables ($1)"],
  [/^meaning similarity ([\d.]+).*$/, "sens proche ($1)"],
  [/^opened as (\w+)$/, "ouvert comme $1"],
  [/^(status|priority|owner|due) changed from (.+) to (.+)$/, "$1 : de $2 à $3"],
  [/^(\d+) of (\d+) independent reporters$/, "$1 personnes indépendantes sur $2 nécessaires"],
  [/^reports all within (\d+) day, need (\d+) days or an analyst$/, "signalements en $1 jour, il en faut $2 ou un analyste"],
  [/^(\S+_PASSWORD) on the host was not applied: it needs (\d+) characters or more\. The old password still works\.$/, "$1 sur l'hébergeur n'a pas été appliqué : il faut $2 caractères ou plus. L'ancien mot de passe fonctionne encore."],
  [/^The backup failed: (\w+)\. Nothing was changed\.$/, "La sauvegarde a échoué : $1. Rien n'a été modifié."],
];

/** The sentence in the reader's language, with {names} filled in. A text with no French is shown as it is. */
export function L(text: string, vars?: Vars): string {
  let out = text;
  if (lang === "fr") out = FR[text] ?? said(text);
  return vars ? out.replace(/\{(\w+)(?::([^|}]*)\|([^}]*))?\}/g, (_, k, one, many) => {
    const v = vars[k], shown = typeof v === "number" ? num(v) : String(v ?? "");
    return one === undefined ? shown : `${shown} ${isOne(v) ? one : many}`;
  }) : out;
}

/** "{n:day|days}" counts a word: French takes the singular for 0 and 1, English for 1 alone. */
const isOne = (v: unknown) => typeof v === "number" && (lang === "fr" ? Math.abs(v) < 2 : v === 1);

/** A sentence the server wrote, values included. */
export function said(text: string): string {
  if (lang !== "fr" || !text) return text;
  if (FR[text]) return FR[text];
  for (const [shape, to] of SHAPES) {
    const m = text.match(shape);
    if (m) return to.replace(/\$(\d)/g, (_, i) => FR[m[+i]] ?? m[+i]);
  }
  return text;
}

const locale = () => (lang === "fr" ? "fr-FR" : "en-GB");
export const cap = (s: string) => (s ? s[0].toUpperCase() + s.slice(1) : s);
export const num = (n: number) => Number(n ?? 0).toLocaleString(locale());
/** 71234567 becomes ["71.2", "million"]: the tile that uses it prints the exact figure below. French counts in
 *  milliards above a thousand million; its own "billion" means a thousand times the English one, so it is not used. */
export function short(n: number): [string, string] {
  const steps: [number, string, string][] = lang === "fr" ? [[1e9, "milliard", "milliards"], [1e6, "million", "millions"]] : [[1e12, "trillion", "trillion"], [1e9, "billion", "billion"], [1e6, "million", "million"]];
  const step = steps.find(([size]) => Math.abs(n) >= size);
  if (!step) return [num(n), ""];
  const v = n / step[0];
  return [v.toLocaleString(locale(), { maximumFractionDigits: Math.abs(v) < 1000 ? 1 : 0 }), Math.abs(v) < 2 ? step[1] : step[2]];
}

// stored times are UTC; they are shown as stored, with the month in words so 03/04 is never read two ways
function date(iso: string | null | undefined, opt: Intl.DateTimeFormatOptions): string {
  if (!iso) return "–";
  const d = new Date(iso.length <= 10 ? `${iso}T00:00:00Z` : /Z|[+-]\d\d:?\d\d$/.test(iso) ? iso : `${iso}Z`);
  return isNaN(+d) ? iso : new Intl.DateTimeFormat(locale(), { timeZone: "UTC", ...opt }).format(d);
}
export const day = (iso?: string | null) => date(iso, { day: "numeric", month: "short", year: "numeric" });
export const when = (iso?: string | null) => date(iso, { day: "numeric", month: "short", year: "numeric", hour: "2-digit", minute: "2-digit" });

/** A kind of scam, from the same list the server uses (tags.json, checked by a test). */
export const tag = (key: string) => (TAGS[key] ? cap(TAGS[key][lang === "fr" ? 1 : 0]) : cap(key.replace(/_/g, " ")));
export const opName = (k: string) => ({ mtn: "MTN", orange: "Orange", nexttel: "Nexttel", camtel: "Camtel" } as Record<string, string>)[k] ?? L(cap(k));
export const signal = (s: string) => said(s === "wording overlap" || s === "meaning similarity" ? s : s.replace(/^same (\S+)$/, (_, x) => `same ${x}`));
export const kindCount = (k: string, n: number) => L(n === 1 ? `{n} ${k}` : `{n} ${k}s`, { n });
/** A line of the administration log: "watch_blocked" is written as a sentence when we have one, else in plain words. */
const ACTIONS: Record<string, string> = { vault_reveal: "Opened a sealed detail", vault_lookup: "Looked up a sealed detail", mark_test: "Marked as a team trial",
  unmark_test: "Counted again", publish_unconfirmed: "Published from an unconfirmed campaign" };
export const action = (a: string) => L(ACTIONS[a] ?? cap(a.replace(/_/g, " ")));
