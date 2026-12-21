"""The weekly report of every partner organisation, made without anybody's work.

An organisation is whoever holds an authority or operator account: opening the first account is all it takes to start its reports, and
closing the last one stops them. Once a day the service asks this module what is due. A report is due when the week that ended on
Sunday has none yet, so a service that was down on Monday still makes it when it comes back, and never makes it twice.

A report belongs to the organisation and to the account that stands for it, so renaming the organisation does not make it look new and
start a second report for the same week. An organisation opened during a week gets its first report on the Monday after.

Every report is made in English and in French, two documents with their own numbers, and each reader opens the one in their language.

An operator's report covers only its own records (access.py decides which), an authority's covers all of them."""
from __future__ import annotations

import logging
from datetime import datetime, timedelta, timezone

from . import access, config, reports, store

log = logging.getLogger("checkam.weekly")
BY = "CheckAm"
LOCAL = timezone(timedelta(hours=1))  # Cameroon


def this_monday(now: datetime | None = None) -> str:
    today = (now or datetime.now(timezone.utc)).astimezone(LOCAL).date()
    return (today - timedelta(days=today.weekday())).isoformat()


def organisations() -> list[access.Account]:
    """One account per partner organisation: the first one opened stands for it."""
    seen: dict[tuple[str, str], access.Account] = {}
    for a in store.list_analysts():
        if a["role"] in access.EXTERNAL and (a["org"] or "").strip():
            seen.setdefault((a["role"], a["org"].strip().lower()), access.Account(a["email"], a["role"], a["org"].strip()))
    return list(seen.values())


def opened(email: str) -> str:
    """The day the account that stands for an organisation was opened, as stored."""
    return next((a.get("created") or "" for a in store.list_analysts() if a["email"] == email), "")


def due(org: str, monday: str, lang: str = "en", email: str = "") -> bool:
    """A report without a language was made before French existed, so it was in English. A report issued to the same account counts too,
    whatever the organisation was called then. An account opened this week waits for next Monday."""
    if email and (opened(email) or "")[:10] >= monday:
        return False
    made = [r for r in store.reports_list(org, limit=200) + ([r for r in store.reports_list(None, limit=500) if r.get("issued_to") == email] if email else [])]
    return not any(r["kind"] == "weekly" and r["created"][:10] >= monday and (r["lang"] or "en") == lang for r in made)


def summary(acc: access.Account, monday: str) -> dict:
    """What the email says about the week: the same stored figures the report is made from."""
    start = store.day_before(7, monday)
    a = store.analytics(operator=acc.operator, since=start, until=monday)
    b = store.analytics(operator=acc.operator, since=store.day_before(14, monday), until=start)
    flagged = sum(a["by_verdict"].get(v, 0) for v in ("scam", "suspicious"))
    return {"start": start, "end": store.day_before(1, monday), "total": a["total"], "before": b["total"], "flagged": flagged,
            "scheme": (a["top_schemes"][0]["key"] if a["top_schemes"] else "")}


def week_span(lang: str, start: str, end: str) -> str:
    """7 to 13 December 2026, 28 December 2026 to 3 January 2027: the month and year said once when they are shared."""
    L = reports.Words(lang)
    d1, d2 = L.day(start), L.day(end)
    if start[:7] == end[:7]:
        first = d1.split(" ")[0]
    elif start[:4] == end[:4]:
        first = " ".join(d1.split(" ")[:2])
    else:
        first = d1
    return L(f"{first} to {d2}", f"du {first} au {d2}")


def notices(acc: access.Account, w: dict) -> dict:
    """The weekly email in both languages. It names the organisation, the week and what happened in it, and never quotes a message."""
    out = {}
    org = access.org_label(acc.org)
    for lang in reports.LANGS:
        L = reports.Words(lang)
        span = week_span(lang, w["start"], w["end"])
        who = (access.OPERATOR_NAMES.get(acc.operator) if acc.operator != "other" else org) if acc.operator else ""
        scope = (L(f"It covers the messages about {who} that people checked with CheckAm last week. In short:",
                   f"Il porte sur les messages concernant {who} que des personnes ont vérifiés avec CheckAm la semaine dernière. En bref :")
                 if who else L("It covers every message people checked with CheckAm last week, across Cameroon. In short:",
                               "Il porte sur tous les messages vérifiés avec CheckAm la semaine dernière, partout au Cameroun. En bref :"))
        facts = [(L("Messages checked", "Messages vérifiés"), L.num(w["total"]), L(f"{L.num(w['before'])} the week before", f"{L.num(w['before'])} la semaine précédente")),
                 (L("Scams or risky", "Arnaques ou à risque"), L.num(w["flagged"]))]
        if w["scheme"]:
            facts.append((L("Most common scheme", "Arnaque la plus fréquente"), reports.scheme_name(w["scheme"], lang)))
        out[lang] = {
            "subject": L(f"Your weekly fraud report: {span}", f"Votre rapport hebdomadaire sur la fraude : {span}"),
            "label": L(f"Weekly report for {org}", f"Rapport hebdomadaire, {org}"),
            "title": L(f"Your report for {span} is ready.", f"Votre rapport {span} est prêt."),
            "lines": [scope],
            "facts": facts,
            "button": L("Read the report", "Lire le rapport"),
            "after": L("The full report also gives the fraud types, the indicators, recommended actions and a public advisory. "
                       "A new report comes every Monday for the week that ended the day before.",
                       "Le rapport complet donne aussi les types de fraude, les indicateurs, les actions recommandées et un avis public. "
                       "Un nouveau rapport arrive chaque lundi pour la semaine qui s'est terminée la veille."),
        }
    return out


def run(tell=store.notify, now: datetime | None = None) -> list[str]:
    """Make every report that is due. tell(audience, text, fr=...) is the bell, and the email when a mail channel is set up."""
    if not config.flag("CHECKAM_WEEKLY_REPORTS", True):
        return []
    monday, made, told = this_monday(now), [], 0
    for acc in organisations():
        try:
            todo = [lang for lang in reports.LANGS if due(acc.org, monday, lang, acc.email)]
            for lang in todo:
                made.append(reports.issue(reports.weekly(acc.org, acc.operator, monday, lang), acc.email, BY, acc.org, acc.role, acc.operator or "all")[0])
            if todo:
                w = summary(acc, monday)
                mail = notices(acc, w)
                tell("org:" + acc.org.lower(), mail["en"]["subject"], link="reports", fr=mail["fr"]["subject"], notices=mail)
                told += 1
        except Exception as e:  # one organisation's report must not stop the others
            log.warning("weekly report for %s failed: %s", acc.org, type(e).__name__)
    if told:
        tell("admin", f"Weekly reports made for {told} partner organisation{'s' if told != 1 else ''}, in English and French.",
             fr=f"Rapports hebdomadaires produits pour {told} organisation{'s' if told != 1 else ''} partenaire{'s' if told != 1 else ''}, en anglais et en français.")
    return made
