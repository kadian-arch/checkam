"""What the chat apps say around a voice note. The words heard are always shown before the answer, because a speech model can
miss one ("you don win" in Pidgin may be heard as "you don't win") and only the person knows what was really said."""
from . import agents

CONTEXT = {"channel": "voice_note", "dictated": True}
SHOWN = 900

TEXT = {
    "en": {"wait": "🎧 Listening…", "heard": "🎧 I heard: “{said}”", "cut": "It is a long one: I heard the first {m} minutes.",
           "fix": "If a word is wrong, send me the right words and I check again.",
           "silent": "I could not hear any words in it. Try again closer to the phone, or type what was said.",
           "unreadable": "I could not open this recording. Send it as a voice note, or type what was said.",
           "busy": "I cannot listen right now. Try again in a minute, or type what was said and I check it.",
           "off": "I cannot listen right now. Try again in a minute, or type what was said and I check it.",
           "big": "This file is too big for me. Send a shorter voice note, or type what was said."},
    "fr": {"wait": "🎧 J'écoute…", "heard": "🎧 J'ai entendu : « {said} »", "cut": "Il est long : j'ai écouté les {m} premières minutes.",
           "fix": "Si un mot est faux, envoyez-moi les bons mots et je vérifie à nouveau.",
           "silent": "Je n'y entends aucune parole. Réessayez plus près du téléphone, ou écrivez ce qui a été dit.",
           "unreadable": "Je n'arrive pas à ouvrir cet enregistrement. Envoyez un message vocal, ou écrivez ce qui a été dit.",
           "busy": "Je ne peux pas écouter pour l'instant. Réessayez dans une minute, ou écrivez ce qui a été dit et je vérifie.",
           "off": "Je ne peux pas écouter pour l'instant. Réessayez dans une minute, ou écrivez ce qui a été dit et je vérifie.",
           "big": "Ce fichier est trop lourd pour moi. Envoyez un message vocal plus court, ou écrivez ce qui a été dit."},
}


def words(result: dict, ui: str, max_seconds: int) -> str:
    """The message to send once the sound was heard, or the reason it was not."""
    if result["problem"]:
        return TEXT[ui][result["problem"]]
    t = TEXT["fr" if agents._guess_lang(result["text"]) == "fr" else ui]
    said = result["text"][:SHOWN] + ("…" if len(result["text"]) > SHOWN else "")
    return "\n".join([t["heard"].format(said=said)] + ([t["cut"].format(m=max_seconds // 60)] if result["cut"] else []) + [t["fix"]])
