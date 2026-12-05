import { useState } from "react";
import { streamCheck, type Card, type Context, type TraceLine } from "./api";
import type { Dict } from "./i18n";

// which of the six visible stages a live agent step belongs to
export function phase(l: TraceLine): number {
  if (l.agent_name === "Intake") return 0;
  if (l.agent_name === "Planner") return 1;
  if (l.agent_name === "Investigator") {
    if (l.action === "genuine_twin") return 2;
    if (l.action.startsWith("world") || l.action === "campaign" || l.action === "model_judgement") return 3;
    return 1;
  }
  if (l.agent_name === "Critic") return 4;
  if (l.agent_name === "Reporter") return 5;
  return 0;
}

// One check for the "Before you pay" and "I am on a call" pages: the same streamed POST as the main box, with the
// stage the server has reached, and the answer or a plain error.
export function useCheckRun(t: Dict) {
  const [busy, setBusy] = useState(false);
  const [step, setStep] = useState(0);
  const [card, setCard] = useState<Card | null>(null);
  const [err, setErr] = useState("");

  async function run(input: { text: string; sender: string; language: string; context: Context }) {
    setBusy(true);
    setErr("");
    setStep(0);
    try {
      const c = await streamCheck(input, (l) => setStep((s) => Math.max(s, phase(l))));
      if (c.nothing || c.error) setErr(c.error || t.error);
      else setCard(c);
    } catch {
      setErr(t.error);
    } finally {
      setBusy(false);
    }
  }

  return { busy, stage: t.steps[Math.min(step, t.steps.length - 1)], card, setCard, err, run };
}
