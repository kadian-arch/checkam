import { useRef, useState } from "react";
import type { Dict, Lang } from "./i18n";
import { Microphone, SPEECH_LANG, type Speech } from "./voice";
import type { VoiceHelpState } from "./VoiceHelp";

// Dictate in your own words: the browser turns speech into text, which is checked like a pasted message.
// The recogniser is started from the tap itself, so the browser shows its own microphone prompt; every way it can
// fail says so on screen with the steps that fix it for this kind of phone: a silent button is worse than no button.
// Used by the main check and by the "I am on a call" page.
export const canDictate = typeof window !== "undefined" && !!((window as any).SpeechRecognition || (window as any).webkitSpeechRecognition);

export function useDictation(t: Dict, lang: Lang, onHeard: (said: string) => void) {
  const [listening, setListening] = useState(false);
  const [voiceMsg, setVoiceMsg] = useState("");
  const [speech, setSpeech] = useState<Speech>(lang);  // the language the person speaks, which may differ from the site's
  const [voiceHelp, setVoiceHelp] = useState<VoiceHelpState | null>(null);
  const [choosing, setChoosing] = useState(false);  // the language buttons show only after the microphone is tapped
  const recog = useRef<{ stop: () => void } | null>(null);

  // the microphone tap: stop if listening, otherwise show (or hide) the language buttons
  function mic() {
    if (listening) { recog.current?.stop(); return; }
    setChoosing((c) => !c);
  }

  // a language tap starts listening in that language, from the tap itself so the browser shows its own prompt
  async function dictate(as: Speech = speech) {
    if (listening) { recog.current?.stop(); return; }
    setSpeech(as);
    setChoosing(false);
    setVoiceMsg("");
    setVoiceHelp(null);
    if (Microphone.inApp()) { setVoiceHelp({ kind: "inapp", detail: "" }); return; }
    const R = (window as unknown as { SpeechRecognition?: new () => any; webkitSpeechRecognition?: new () => any }).SpeechRecognition
      ?? (window as unknown as { webkitSpeechRecognition?: new () => any }).webkitSpeechRecognition;
    if (!R) { setVoiceMsg(t.voice_unsupported); return; }
    let heard = false;
    let failed = false;
    const r = new R();
    r.lang = SPEECH_LANG[as];
    r.interimResults = false;
    r.continuous = false;
    r.onstart = () => setVoiceMsg(t.voice_listening);
    r.onresult = (e: any) => {
      const said = Array.from(e.results as ArrayLike<any>).slice(e.resultIndex).map((x: any) => x[0].transcript).join(" ").trim();
      if (said) { heard = true; onHeard(said); }
    };
    r.onerror = (e: any) => {
      failed = true;
      const code = String(e?.error ?? "");
      setListening(false);
      if (code === "not-allowed") {
        // the browser's own prompt is the first thing that should appear; only when it refused do we look at why
        setVoiceMsg("");
        void Microphone.probe().then((mic) => {
          if (mic.kind === "nomic") setVoiceMsg(t.voice_nomic);
          else if (mic.kind === "ok") setVoiceHelp({ kind: "service", detail: "speech recognition: not-allowed, microphone itself allowed" });
          else setVoiceHelp({ kind: mic.kind === "unknown" ? "phone" : (mic.kind as "policy" | "site" | "phone" | "busy"), detail: `${mic.error || "NotAllowedError"}, site setting ${mic.siteState}${mic.policyAllows === false ? ", page policy blocks it" : ""}` });
        });
        return;
      }
      if (code === "service-not-allowed") { setVoiceHelp({ kind: "service", detail: "speech recognition: service-not-allowed" }); setVoiceMsg(""); return; }
      setVoiceMsg(code === "no-speech" ? t.voice_nospeech : code === "audio-capture" ? t.voice_nomic : code === "network" ? t.voice_network : code === "aborted" ? "" : t.voice_failed);
    };
    r.onend = () => {
      setListening(false);
      if (!heard && !failed) setVoiceMsg(t.voice_nospeech);
      else if (heard) setVoiceMsg(as === "pcm" ? t.voice_pidgin_note : t.voice_done);
    };
    recog.current = r;
    setListening(true);
    try { r.start(); } catch { setListening(false); setVoiceMsg(t.voice_failed); }
  }

  return { dictate, mic, choosing, listening, voiceMsg, setVoiceMsg, speech, setSpeech, voiceHelp, setVoiceHelp };
}
