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
SAID = {"scam": "a scam", "suspicious": "suspicious", "looks_genuine": "genuine", "cant_tell": "can't tell"}
LIMIT = 500   # the note field's own limit
FIGURE = re.compile(r"\[[A-Z_]+(?::[^\]]*)?\]|[0-9a-z]{3}-[a-z]{6}|(?:[a-z0-9-]+\.)+[a-z]{2,}|\d+(?:[.,]\d+)*", re.I)
OPPOSITE = {"scam": re.compile(r"(?i)\b(genuine|legitimate|not a scam|safe)\b"), "looks_genuine": re.compile(r"(?i)\b(confirmed as a scam|is a scam|fraudulent)\b")}


def facts(check: dict, decision: str, flags: list[dict], seen: dict[str, int]) -> list[str]:
    """Each sentence is one thing the record shows. Nothing is inferred."""
    out = [f"{DECISION[decision]}."]
    if check.get("verdict") and check["verdict"] != decision:
        out.append(f"CheckAm had answered {SAID.get(check['verdict'], check['verdict'])}.")
    if decision != "looks_genuine" and check.get("scheme"):
        out.append(f"Kind: {advice.label(check['scheme'], 'en') or check['scheme']}.")
    for code, n in seen.items():
        out.append(f"Number {code}" + (f" appears in {n} other check{'s' if n != 1 else ''}." if n else " has no other check."))
    if check.get("links"):
        out.append("Link: " + ", ".join(check["links"][:3]) + ".")
    if check.get("amount_fcfa"):
        out.append(f"Amount in the message: {check['amount_fcfa']} FCFA.")
    if flags:
        out.append(f"{len(flags)} report{'s' if len(flags) != 1 else ''} from the public said the answer was wrong.")
    return out


def faithful(text: str, given: str, decision: str) -> bool:
    """Every figure, code and address comes from what we gave, and the decision is not turned round."""
    have = {x.lower().strip(".") for x in FIGURE.findall(given)}
    return (8 <= len(text) <= LIMIT and all(x.lower().strip(".") in have for x in FIGURE.findall(text))
            and not (decision in OPPOSITE and OPPOSITE[decision].search(text)))


def draft(check: dict, decision: str, flags: list[dict], seen: dict[str, int]) -> dict:
    said = facts(check, decision, flags, seen)
    plain = ""
    for s in said:   # whole sentences only, as many as the field holds
        if len(plain) + len(s) + 1 > LIMIT:
            break
        plain = f"{plain} {s}".strip()
    if nvidia.enabled():
        told = nvidia.chat([
            {"role": "system", "content": "You help a fraud analyst write the note kept beside a decision. Rewrite the facts as one or two plain sentences in English. "
                                          "Use only the facts given. Add no reason, guess, name, number or advice. Output only the note."},
            {"role": "user", "content": json.dumps({"facts": said}, ensure_ascii=False)}], agent="Desk", action="draft_note", max_tokens=160, timeout=20)
        told = privacy.mask(re.sub(r"(?s)<think>.*?</think>", "", told or "").strip().strip('"'))
        if told and faithful(told, plain, decision):
            return {"note": told, "by": "model"}
    return {"note": plain, "by": "rules"}
