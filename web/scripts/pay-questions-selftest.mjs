// Checks the "Ask them this before you pay" mapping in src/payQuestions.ts: every scam kind the server can name gets
// 2 or 3 questions, an unknown or missing kind gets the neutral ones, and every question has a text in English and French.
// Needs Node 22.6 or later (it reads the TypeScript file directly): npm run test:pay
import { readFileSync } from "node:fs";
import { BY_SCHEME, NEUTRAL, allIds, callQuestion, questionsFor } from "../src/payQuestions.ts";

const read = (f) => JSON.parse(readFileSync(new URL(`../src/i18n/${f}.json`, import.meta.url), "utf8"));
const en = read("en");
const fr = read("fr");
let bad = 0;
const expect = (ok, what) => { if (!ok) bad++; console.log(`${ok ? "ok  " : "FAIL"} ${what}`); };

// the kinds the server names are the keys of its scheme list, which the web app also shows as "schemes"
for (const kind of Object.keys(en.schemes)) {
  const qs = questionsFor(kind);
  expect(kind in BY_SCHEME && qs.length >= 2 && qs.length <= 3, `${kind}: ${qs.length} questions`);
}
expect(JSON.stringify(questionsFor(null)) === JSON.stringify([...NEUTRAL]), "no kind gives the neutral questions");
expect(JSON.stringify(questionsFor("something_new")) === JSON.stringify([...NEUTRAL]), "an unknown kind gives the neutral questions");
expect(callQuestion(null) === "name_office" && callQuestion("family") === "usual_number", "one question for a call");
for (const id of allIds()) {
  expect(typeof en.pay_q?.[id] === "string" && typeof fr.pay_q?.[id] === "string", `text for ${id} in English and French`);
}
for (const [name, d] of [["en", en], ["fr", fr]]) {
  const all = JSON.stringify(d.pay_q);
  expect(!/[–—‘’“”]/.test(all), `${name}: no dashes or curly quotes in the questions`);
}
console.log(bad ? `${bad} check(s) failed` : "pay questions: all checks pass");
process.exit(bad ? 1 : 0);
