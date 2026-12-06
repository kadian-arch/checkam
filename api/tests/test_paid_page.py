"""The "I already paid" page (/paid) names phone numbers and codes to a person who has just lost money. Every one of them
must be an official line recorded in huawei_ict/design/ALREADY_PAID.md or in advice.py, and the page must promise no time
window, since no operator publishes one."""
import json
import re
from pathlib import Path

from checkam import advice

WEB = Path(__file__).resolve().parents[2] / "web" / "src"

# read from mtn.cm, orange.cm and orangemoney.orange.cm on 5 Dec 2026 (see ALREADY_PAID.md, table a)
VERIFIED = {"8787", "650528787", "683008787", "*126#", "8900", "698717171", "690009500", "690009300", "690009200"}
NEVER = {"7400", "+223", "901110 10", "90111010"}  # Orange's victim page shows another country's lines

_NUM = re.compile(r"\+?\d[\d ]{2,}\d|\*\d[\d*]*#|#\d[\d*]*#")


def page_text() -> list[str]:
    # the numbers in the page code are its string literals; timers and sizes are not lines to call
    out = re.findall(r'"([^"\n]*)"', (WEB / "Paid.tsx").read_text(encoding="utf-8"))
    for lang in ("en", "fr"):
        d = json.loads((WEB / "i18n" / f"{lang}.json").read_text(encoding="utf-8"))
        out += [json.dumps(v, ensure_ascii=False) for k, v in d.items() if k.startswith("paid_") or k == "nav_paid"]
    return out


def test_every_number_on_the_paid_page_is_an_official_line():
    ok = VERIFIED | advice.allowed_tokens()
    for text in page_text():
        text = re.sub(r"\b15000\b", "", text)  # the amount in the example placeholder, not a line to call
        for m in _NUM.findall(text):
            n = re.sub(r"\s", "", m)
            assert n in ok, f"{m!r} is not a recorded official number"
        assert not any(bad in text for bad in NEVER)


def test_the_paid_page_promises_no_time_window_and_keeps_the_house_style():
    for text in page_text():
        assert not re.search(r"(?i)within (?:the|an|\d)|\b\d+\s?(?:h|hours?|heures?|minutes?|days?|jours?)\b|dans l'heure", text), text[:80]
        assert not re.search("[\u2013\u2014]", text)
