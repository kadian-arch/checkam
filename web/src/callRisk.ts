// The live meter on the call page: it moves as the person taps what the caller wants, before any check is sent.
// It only ever rises. With nothing dangerous tapped it says so in words, never "safe", because the call has not been checked.
export type CallAsk = "money" | "code" | "link" | "app" | "agent" | "secret";
export type CallRisk = "none" | "careful" | "stop";

// a code, an app put on the phone, or secrecy: no honest caller needs these
const ALONE = new Set<CallAsk>(["code", "app", "secret"]);

export function callRisk(asks: readonly CallAsk[]): CallRisk {
  if (!asks.length) return "none";
  return asks.length > 1 || asks.some((a) => ALONE.has(a)) ? "stop" : "careful";
}
