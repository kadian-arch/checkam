import { useEffect, useRef, useState } from "react";
import type { Dict } from "./i18n";
import { Microphone } from "./voice";
import type { VoiceHelpState } from "./VoiceHelp";
import { hearRecording, type Heard } from "./api";

// Speak instead of typing, or add a voice note someone sent. The page records the sound and the server writes down the words, so
// it is the same on every phone and browser; the language is recognised, never asked. The words go into the box, where the person
// corrects them before anything is checked. Used by the main check and by the "I am on a call" page.
export const canDictate = typeof window !== "undefined" && typeof MediaRecorder !== "undefined" && !!navigator.mediaDevices?.getUserMedia;
export const SOUND_FILES = "audio/*,video/*,.ogg,.opus,.oga,.m4a,.mp3,.wav,.amr,.aac,.3gp,.webm,.mp4,.caf,.aiff,.flac";
const MAX_MS = 180_000;
const MAX_BYTES = 12_000_000;

/** What to tell the person about a recording: the words are in the box, or why there are none. */
export function heardNote(h: Pick<Heard, "text" | "cut" | "problem">): "voice_done" | "voice_done_cut" | "voice_nospeech" | "voice_unreadable" | "voice_failed" {
  if (h.problem === "silent") return "voice_nospeech";
  if (h.problem === "unreadable") return "voice_unreadable";
  if (h.problem || !h.text) return "voice_failed";
  return h.cut ? "voice_done_cut" : "voice_done";
}

export function useDictation(t: Dict, onHeard: (said: string) => void) {
  const [listening, setListening] = useState(false);
  const [hearing, setHearing] = useState(false);  // recorded, and the words are being written down
  const [voiceMsg, setVoiceMsg] = useState("");
  const [voiceHelp, setVoiceHelp] = useState<VoiceHelpState | null>(null);
  const recorder = useRef<MediaRecorder | null>(null);
  const alive = useRef(true);
  useEffect(() => {
    alive.current = true;
    return () => { alive.current = false; if (recorder.current?.state === "recording") recorder.current.stop(); };  // leaving the page frees the microphone
  }, []);

  async function hear(sound: Blob, name: string) {
    setVoiceHelp(null);
    if (sound.size > MAX_BYTES) { setVoiceMsg(t.voice_too_big); return; }
    setHearing(true);
    setVoiceMsg(t.voice_hearing);
    try {
      const h = await hearRecording(sound, name);
      if (!alive.current) return;
      if (h.text) onHeard(h.text);
      setVoiceMsg(t[heardNote(h)]);
    } catch {
      if (alive.current) setVoiceMsg(t.voice_network);
    } finally {
      if (alive.current) setHearing(false);
    }
  }

  // started from the tap itself, so the browser shows its own microphone prompt; a second tap stops
  async function mic() {
    if (recorder.current?.state === "recording") { recorder.current.stop(); return; }
    if (hearing) return;
    setVoiceMsg("");
    setVoiceHelp(null);
    const m = await Microphone.open();
    if (!m.stream) {
      const { kind, error, siteState, policyAllows } = m.report;
      if (kind === "nomic") setVoiceMsg(t.voice_nomic);
      else setVoiceHelp({ kind: kind === "unknown" || kind === "ok" ? "phone" : kind, detail: `${error || "NotAllowedError"}, site setting ${siteState}${policyAllows === false ? ", page policy blocks it" : ""}` });
      return;
    }
    const stream = m.stream;
    const parts: Blob[] = [];
    let r: MediaRecorder;
    try { r = new MediaRecorder(stream, { audioBitsPerSecond: 32_000 }); } catch { stream.getTracks().forEach((x) => x.stop()); setVoiceMsg(t.voice_failed); return; }
    const limit = window.setTimeout(() => { if (r.state === "recording") r.stop(); }, MAX_MS);
    r.ondataavailable = (e) => { if (e.data.size) parts.push(e.data); };
    r.onstop = () => {
      window.clearTimeout(limit);
      stream.getTracks().forEach((x) => x.stop());
      if (!alive.current) return;
      setListening(false);
      if (parts.length) void hear(new Blob(parts, { type: r.mimeType }), "recording"); else setVoiceMsg(t.voice_nospeech);
    };
    recorder.current = r;
    r.start();
    setListening(true);
    setVoiceMsg(t.voice_listening);
  }

  return { mic, hearFile: (f: File) => hear(f, f.name || "voice-note"), listening, hearing, voiceMsg, setVoiceMsg, voiceHelp, setVoiceHelp };
}
