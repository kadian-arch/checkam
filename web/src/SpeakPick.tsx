import type { Dict } from "./i18n";
import type { Speech } from "./voice";

// shown after the microphone is tapped: the person says which language they will speak, and that tap starts listening
export function SpeakPick({ t, speech, disabled, pick }: { t: Dict; speech: Speech; disabled: boolean; pick: (l: Speech) => void }) {
  return (
    <div className="speak-pick" role="group" aria-label={t.voice_language}>
      <span>{t.voice_language}</span>
      <div className="seg">
        {([["en", "English"], ["fr", "Français"], ["pcm", t.voice_pidgin]] as [Speech, string][]).map(([l, name]) => (
          <button key={l} type="button" lang={l === "pcm" ? "en" : l} aria-pressed={speech === l} className={speech === l ? "on" : ""} disabled={disabled} onClick={() => pick(l)}>{name}</button>
        ))}
      </div>
    </div>
  );
}
