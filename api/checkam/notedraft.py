"""A first draft of the note an analyst writes beside a decision.

It is written from what the case already holds: the analyst's own decision, the kind of scam, the numbers as codes, the links,
the amount and the earlier checks. A hosted model may only reword that. Its version is kept when every number, code and
address in it is one we gave it and it does not say the opposite of the decision; otherwise the plain version is used. The
draft is never saved by itself: the analyst reads it, changes it and presses the decision button."""
from __future__ import annotations

import json
import re

from . import advice, privacy
from .adapters import nvidia

DECISION = {"scam": "Confirmed as a scam", "suspicious": "Kept as suspicious", "looks_genuine": "Judged genuine"}
WORDS = {
    "en": {"decision": DECISION, "said": {"scam": "a scam", "suspicious": "suspicious", "looks_genuine": "genuine", "cant_tell": "can't tell"},
           "answered": "CheckAm had answered {v}.", "kind": "Kind: {v}.", "seen": "Number {c} appears in {n} other checks.", "seen_one": "Number {c} appears in {n} other check.",
           "unseen": "Number {c} has no other check.", "link": "Link: {v}.", "amount": "Amount in the message: {v} FCFA.",
           "flags": "{n} reports from the public said the answer was wrong.", "flags_one": "{n} report from the public said the answer was wrong."},
    "fr": {"decision": {"scam": "Arnaque confirmée", "suspicious": "Maintenu comme suspect", "looks_genuine": "Jugé authentique"},
           "said": {"scam": "arnaque", "suspicious": "suspect", "looks_genuine": "authentique", "cant_tell": "impossible à dire"},
           "answered": "CheckAm avait répondu : {v}.", "kind": "Type : {v}.", "seen": "Le numéro {c} apparaît dans {n} autres vérifications.", "seen_one": "Le numéro {c} apparaît dans {n} autre vérification.",
           "unseen": "Le numéro {c} n'apparaît dans aucune autre vérification.", "link": "Lien : {v}.", "amount": "Montant dans le message : {v} FCFA.",
           "flags": "{n} signalements du public ont dit que la réponse était fausse.", "flags_one": "{n} signalement du public a dit que la réponse était fausse."},
}
LIMIT = 500   # the note field's own limit
FIGURE = re.compile(r"\[[A-Z_]+(?::[^\]]*)?\]|[0-9a-z]{3}-[a-z]{6}|(?:[a-z0-9-]+\.)+[a-z]{2,}|\d+(?:[.,]\d+)*", re.I)
OPPOSITE = {"scam": re.compile(r"(?i)\b(genuine|legitimate|not a scam|safe|authentique|légitime|pas une arnaque|sans danger)\b"),
            "looks_genuine": re.compile(r"(?i)\b(confirmed as a scam|is a scam|fraudulent|arnaque confirmée|est une arnaque|frauduleux|frauduleuse)\b")}


def facts(check: dict, decision: str, flags: list[dict], seen: dict[str, int], lang: str = "en") -> list[str]:
    """Each sentence is one thing the record shows. Nothing is inferred."""
    w = WORDS[lang if lang in WORDS else "en"]
    out = [f"{w['decision'][decision]}."]
    if check.get("verdict") and check["verdict"] != decision:
        out.append(w["answered"].format(v=w["said"].get(check["verdict"], check["verdict"])))
    if decision != "looks_genuine" and check.get("scheme"):
        out.append(w["kind"].format(v=advice.label(check["scheme"], lang) or check["scheme"]))
    for code, n in seen.items():
        out.append(w["unseen" if not n else "seen_one" if n == 1 else "seen"].format(c=code, n=n))
    if check.get("links"):
        out.append(w["link"].format(v=", ".join(check["links"][:3])))
    if check.get("amount_fcfa"):
        out.append(w["amount"].format(v=check["amount_fcfa"]))
    if flags:
        out.append(w["flags_one" if len(flags) == 1 else "flags"].format(n=len(flags)))
    return out


def faithful(text: str, given: str, decision: str) -> bool:
    """Every figure, code and address comes from what we gave, and the decision is not turned round."""
    have = {x.lower().strip(".") for x in FIGURE.findall(given)}
    return (8 <= len(text) <= LIMIT and all(x.lower().strip(".") in have for x in FIGURE.findall(text))
            and not (decision in OPPOSITE and OPPOSITE[decision].search(text)))


def draft(check: dict, decision: str, flags: list[dict], seen: dict[str, int], lang: str = "en") -> dict:
    said = facts(check, decision, flags, seen, lang)
    plain = ""
    for s in said:   # whole sentences only, as many as the field holds
        if len(plain) + len(s) + 1 > LIMIT:
            break
        plain = f"{plain} {s}".strip()
    if nvidia.enabled():
        told = nvidia.chat([
            {"role": "system", "content": "You help a fraud analyst write the note kept beside a decision. Rewrite the facts as one or two plain sentences in " + ("French" if lang == "fr" else "English") + ". "
                                          "Use only the facts given. Add no reason, guess, name, number or advice. Output only the note."},
            {"role": "user", "content": json.dumps({"facts": said}, ensure_ascii=False)}], agent="Desk", action="draft_note", max_tokens=160, timeout=20)
        told = privacy.mask(re.sub(r"(?s)<think>.*?</think>", "", told or "").strip().strip('"'))
        if told and faithful(told, plain, decision):
            return {"note": told, "by": "model"}
    return {"note": plain, "by": "rules"}
