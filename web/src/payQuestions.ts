// Questions to put to the person asking for money, picked by the kind of scam the check named (card.scheme).
// Each one is something a real seller, employer, office or relative can answer easily and a scammer cannot.
// The ids are i18n keys under "pay_q"; scripts/pay-questions-selftest.mjs checks every id has a text in both languages.

export const NEUTRAL = ["official", "why_first", "wait"] as const;

export const BY_SCHEME: Record<string, readonly string[]> = {
  job: ["company", "why_first", "official"],
  visa_scholarship: ["published", "why_first", "official"],
  exam: ["published", "why_first", "official"],
  investment: ["licence", "withdraw", "wait"],
  loan: ["fee_from_loan", "licence", "official"],
  reversal: ["txn_id", "operator", "wait"],
  credential: ["branch", "why_code", "official"],
  prize: ["entered", "why_first", "official"],
  seller: ["see_first", "receipt", "pay_on_delivery"],
  rental: ["see_first", "owner_papers", "receipt"],
  parcel: ["tracking", "why_first", "official"],
  family: ["usual_number", "only_they_know", "wait"],
  romance: ["video", "why_first", "wait"],
  official: ["name_office", "branch", "receipt"],
  advance_fee: ["why_first", "official", "receipt"],
  phishing: ["branch", "official", "wait"],
  fake_page: ["official", "branch", "wait"],
  charity: ["registered", "branch", "receipt"],
  // blackmail is not a deal to verify: the advice is to stop talking, so only the neutral checks apply
  extortion: ["wait", "official"],
};

// On a call there is time for one question: the first one for the kind, or a neutral one that ends most scams.
export const CALL_DEFAULT = "name_office";

export function questionsFor(scheme: string | null | undefined, max = 3): string[] {
  const picked = (scheme && BY_SCHEME[scheme]) || NEUTRAL;
  return picked.slice(0, max);
}

export function callQuestion(scheme: string | null | undefined): string {
  return (scheme && BY_SCHEME[scheme]?.[0]) || CALL_DEFAULT;
}

// every id the mapping can return, for the self-test and for the translation files
export function allIds(): string[] {
  return [...new Set([...NEUTRAL, CALL_DEFAULT, ...Object.values(BY_SCHEME).flat()])];
}
