"""Who may do what.

Four kinds of account sign in to the desk. What each may do is written here once, as data, and every route asks this module instead
of comparing role names by itself:

  admin      runs the service: everything, including accounts, settings and retention.
  analyst    the CheckAm desk: reads everything, reviews, publishes alerts and keeps the memory.
  regulator  an authority such as ANTIC or MINPOSTEL: reads everything across all operators, can compare operators and
             download reports, and changes nothing.
  operator   the fraud team of one operator (MTN, Orange, Camtel): reads only the checks of its own operator and keeps
             that operator's own case files.

A new kind of account is one more entry in ROLES, not a new comparison in a route."""
import re
from dataclasses import dataclass
from enum import Enum


class Perm(str, Enum):
    READ_CHECKS = "read_checks"          # the checks list, one check, number histories
    READ_CAMPAIGNS = "read_campaigns"    # the campaign graph: it joins numbers across operators, so it is never scoped
    OVERSIGHT = "oversight"              # the comparison of operators
    WATCH_READ = "watch_read"
    WATCH_WRITE = "watch_write"
    REPORTS = "reports"                  # signed PDF reports
    REVIEW = "review"                    # confirm or dismiss what people flag, correct a check
    PUBLISH = "publish"                  # public alerts, on any subject
    PUBLISH_OWN = "publish_own"          # public alerts that concern only the account's own operator
    MEMORY = "memory"
    CONTRIBUTIONS = "contributions"
    ADMIN = "admin"
    RISK_API = "risk_api"                # the merchant and fintech risk API, by API key (merchant.py)


ALL = frozenset(Perm)
ROLES: dict[str, frozenset[Perm]] = {
    "admin": ALL,
    "analyst": ALL - {Perm.ADMIN},
    # an authority reads everything and issues alerts for the public in its own name; case files stay with operators and the desk
    "regulator": frozenset({Perm.READ_CHECKS, Perm.READ_CAMPAIGNS, Perm.OVERSIGHT, Perm.WATCH_READ, Perm.REPORTS, Perm.PUBLISH}),
    "operator": frozenset({Perm.READ_CHECKS, Perm.WATCH_READ, Perm.WATCH_WRITE, Perm.REPORTS, Perm.PUBLISH_OWN}),
    # the public judge account: looks at everything a reviewer needs and changes nothing on the live site
    "judge": frozenset({Perm.READ_CHECKS, Perm.READ_CAMPAIGNS, Perm.OVERSIGHT, Perm.WATCH_READ, Perm.REPORTS}),
    # a merchant or fintech system calling the risk API with a key. It never signs in: only the administrator issues and revokes its keys
    "api_client": frozenset({Perm.RISK_API}),
}
# accounts that belong to another organisation and so always sign in with a second step
EXTERNAL = ("regulator", "operator")
LABEL = {"admin": "Administrator", "analyst": "CheckAm desk", "regulator": "Authority", "operator": "Operator fraud team", "judge": "Judge", "api_client": "API client (risk API)"}
OPERATORS = ("mtn", "orange", "nexttel", "camtel", "other")
OPERATOR_NAMES = {"mtn": "MTN", "orange": "Orange", "nexttel": "Nexttel", "camtel": "Camtel", "other": "Other operator"}
# the bodies that may hold an authority account; "Other" lets the administrator name one that is not listed
AUTHORITIES = ("ANTIC", "MINPOSTEL", "ART", "ANIF", "COBAC", "MINCOMMERCE", "DGSN", "Gendarmerie nationale", "MINJUSTICE")


@dataclass(frozen=True)
class Account:
    email: str
    role: str
    org: str = ""

    def can(self, perm: Perm) -> bool:
        return perm in ROLES.get(self.role, frozenset())

    @property
    def operator(self) -> str:
        """The operator this account is limited to, or "" when it may see every operator."""
        return operator_of(self.org) if self.role == "operator" else ""

    def sees(self, operator: str | None) -> bool:
        """May this account see a record that belongs to this operator?"""
        return not self.operator or (operator or "other") == self.operator

    @property
    def desk(self) -> bool:
        """Part of the CheckAm desk: it reviews checks, so it sees every organisation's reports and hears the desk's news.
        A permission and not a role list, so an account kind added later is outside the desk unless it is given REVIEW."""
        return self.can(Perm.REVIEW)

    def permissions(self) -> list[str]:
        return sorted(p.value for p in ROLES.get(self.role, frozenset()))


def operator_of(org: str) -> str:
    """Which operator an operator team's organisation names, read from its first word. "MTN", "MTN: Fraud desk" and "MTN Cameroon"
    are all MTN; "Other: Blue Mobile" and any name that does not start with a listed operator are "other". The one place this is decided,
    so scope, reports and notices agree."""
    first = re.match(r"[a-z]+", (org or "").strip().lower())
    return first.group(0) if first and first.group(0) in OPERATORS else "other"


def org_label(org: str) -> str:
    """The organisation's own name as people read it: "Other operator: Blue Mobile" is Blue Mobile."""
    o = (org or "").strip()
    low = o.lower()
    for head in ("other operator:", "other:"):
        if low.startswith(head):
            return o[len(head):].strip() or o
    return o


def valid_org(role: str, org: str) -> bool:
    """An operator account must name one of the listed operators, or "Other operator: <name>". Any other kind needs a name."""
    o = org.strip().lower()
    if role == "operator":
        return operator_of(o) != "other" or o.startswith("other")
    return bool(o)


def valid_role(role: str) -> bool:
    return role in ROLES
