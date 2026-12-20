// Every sentence of the workspace must have its French, and no sentence may be written straight into a page.
// Run: node scripts/desk-words-selftest.mjs   (add --list to print the missing ones as JSON)
import fs from "node:fs";
import ts from "typescript";

const FILES = ["Portal.tsx", "DeskFrame.tsx", "TraceView.tsx"];
const fr = JSON.parse(fs.readFileSync("src/i18n/desk.fr.json", "utf8"));
const used = new Map(), loose = [];
const SAYS = new Set(["L", "say", "notify", "setErr", "setDone", "setMsg"]); // these translate what they are given
const K = ts.SyntaxKind;
const strings = (n, out = []) => { // the literals a call may end up with: "a", x ? "a" : "b", x ?? "a"
  if (ts.isStringLiteral(n) || ts.isNoSubstitutionTemplateLiteral(n)) out.push(n.text);
  else if (ts.isConditionalExpression(n)) { strings(n.whenTrue, out); strings(n.whenFalse, out); }
  else if (ts.isBinaryExpression(n) && [K.QuestionQuestionToken, K.BarBarToken].includes(n.operatorToken.kind)) { strings(n.left, out); strings(n.right, out); }
  else if (ts.isParenthesizedExpression(n)) strings(n.expression, out);
  return out;
};
for (const f of FILES) {
  const sf = ts.createSourceFile(f, fs.readFileSync(`src/${f}`, "utf8"), ts.ScriptTarget.Latest, true, ts.ScriptKind.TSX);
  const at = (n) => `${f}:${sf.getLineAndCharacterOfPosition(n.getStart()).line + 1}`;
  const add = (s, n) => { if (/[A-Za-z]{2}/.test(s)) used.set(s, at(n)); };
  (function walk(n) {
    if (ts.isCallExpression(n) && ts.isIdentifier(n.expression) && SAYS.has(n.expression.text) && n.arguments[0]) strings(n.arguments[0]).forEach((s) => add(s, n));
    if (ts.isCallExpression(n) && ts.isIdentifier(n.expression) && n.expression.text === "run" && n.arguments[1]) strings(n.arguments[1]).forEach((s) => add(s, n));
    if (ts.isJsxText(n) && /[A-Za-zÀ-ÿ]{3}/.test(n.text) && !/^\s*(Check|Intel|English|Français|FCFA)\s*$/.test(n.text)) loose.push(`${at(n)} ${n.text.trim()}`);
    if (ts.isJsxAttribute(n) && ["title", "placeholder", "aria-label", "alt", "label", "sub", "hint"].includes(n.name.getText()) && n.initializer && ts.isStringLiteral(n.initializer)
      && / |^[A-Z][a-z]+$/.test(n.initializer.text) && !/^(English|\[EMAIL)/.test(n.initializer.text)) loose.push(`${at(n)} ${n.getText()}`);
    // the lists of words kept at the top of the file: every value is shown through L
    if (ts.isVariableDeclaration(n) && /^(ROLE_LABEL|VLABEL|CLABEL|LANG_NAME|KIND|DESC|SETTING_LABELS|OPS|SPONSOR)$/.test(n.name.getText()) && n.initializer) {
      (function deep(m) {
        if (ts.isPropertyAssignment(m)) return deep(m.initializer);
        if (ts.isArrayLiteralExpression(m) && m.elements.every(ts.isStringLiteral)) return m.elements.slice(1).forEach((e) => add(e.text, e));
        if (ts.isStringLiteral(m)) add(m.text, m);
        ts.forEachChild(m, deep);
      })(n.initializer);
    }
    // the menu's pages: group names and labels start with a capital; page and permission keys do not
    if (ts.isVariableDeclaration(n) && n.name.getText() === "PAGES" && n.initializer) (function deep(m) { if (ts.isStringLiteral(m) && /^[A-Z]/.test(m.text)) add(m.text, m); ts.forEachChild(m, deep); })(n.initializer);
    if (ts.isFunctionDeclaration(n) && n.name?.text === "menu") (function deep(m) { if (ts.isStringLiteral(m) && /^[A-Z]/.test(m.text)) add(m.text, m); ts.forEachChild(m, deep); })(n.body);
    ts.forEachChild(n, walk);
  })(sf);
}
const same = new Set(["MTN", "Orange", "Nexttel", "Camtel", "Pidgin", "Contributions", "Notifications", "Administration", "Code", "Note", "Source", "Contact", "Message"]);
const missing = [...used].filter(([s]) => !(s in fr) && !same.has(s));
// both languages carry the same values; "{n:day|days}" carries n like "{n}" does
const holes = [...used.keys()].filter((s) => fr[s]).filter((s) => { const v = (x) => [...x.matchAll(/\{(\w+)(?::[^}]*)?\}/g)].map((m) => m[1]).sort().join(); return v(s) !== v(fr[s]); });
// a number written before a plural word reads "1 days": the word must be counted with {n:day|days}
const uncounted = [...used.keys()].filter((s) => /\{\w+\} (?:[a-z-]+ )?(?!(?:s|is|was|has|its|this)\b)[a-z]+s\b/.test(s));
if (process.argv.includes("--list")) { console.log(JSON.stringify(missing.map(([s]) => s), null, 1)); }
else {
  for (const [s, where] of missing) console.error(`no French: ${where} ${JSON.stringify(s)}`);
  for (const l of loose) console.error(`not translated: ${l}`);
  for (const h of holes) console.error(`the values differ between the two languages: ${JSON.stringify(h)}`);
  for (const u of uncounted) console.error(`a number before a plural word, write it {n:one|many}: ${JSON.stringify(u)}`);
  if (missing.length || loose.length || holes.length || uncounted.length) process.exit(1);
  console.log(`workspace words: ${used.size} sentences, all in English and French`);
}
