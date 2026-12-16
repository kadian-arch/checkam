"""The weekly report of every partner organisation, made without anybody's work.

An organisation is whoever holds an authority or operator account: opening the first account is all it takes to start its reports, and
closing the last one stops them. Once a day the service asks this module what is due. A report is due when the week that ended on
Sunday has none yet, so a service that was down on Monday still makes it when it comes back, and never makes it twice.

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


def due(org: str, monday: str) -> bool:
    return not any(r["kind"] == "weekly" and r["created"][:10] >= monday for r in store.reports_list(org, limit=200))


def run(tell=store.notify, now: datetime | None = None) -> list[str]:
    """Make every report that is due. tell(audience, text) is the bell, and the email when a mail channel is set up."""
    if not config.flag("CHECKAM_WEEKLY_REPORTS", True):
        return []
    monday, made = this_monday(now), []
    for acc in organisations():
        try:
            if not due(acc.org, monday):
                continue
            rid, _ = reports.issue(reports.weekly(acc.org, acc.operator, monday), acc.email, BY, acc.org, acc.role, acc.operator or "all")
            made.append(rid)
            week = datetime.fromisoformat(monday).date() - timedelta(days=7)
            tell("org:" + acc.org.lower(), f"Your weekly fraud report for {acc.org}, week of {week.strftime('%d %B %Y')}, is ready under Reports ({rid}).")
        except Exception as e:  # one organisation's report must not stop the others
            log.warning("weekly report for %s failed: %s", acc.org, type(e).__name__)
    if made:
        tell("admin", f"{len(made)} weekly report(s) made for partner organisations this Monday.")
    return made
