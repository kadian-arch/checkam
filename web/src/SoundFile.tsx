import type { Dict } from "./i18n";
import { SOUND_FILES } from "./dictation";

// A voice note that was received or saved, picked from the phone. It needs no microphone, so it also works inside other apps.
export default function SoundFile({ t, disabled, pick }: { t: Dict; disabled: boolean; pick: (f: File) => void }) {
  return (
    <label className={disabled ? "tool sound off" : "tool sound"}>
      <input type="file" accept={SOUND_FILES} className="sr-only" disabled={disabled}
        onChange={(e) => { const f = e.target.files?.[0]; e.target.value = ""; if (f) pick(f); }} />
      <svg viewBox="0 0 24 24" aria-hidden><path d="M4 10v4 M8 7v10 M12 4v16 M16 8v8 M20 10v4" /></svg>
      <span>{t.voice_note}</span>
    </label>
  );
}
