"""Vet a link the way an analyst would: how old is the site, and does it belong to whoever the message
claims to be? Age comes from the public domain registry (RDAP, no key). Fails quiet: no answer, no claim."""
import re
import socket
import threading
import time
from concurrent.futures import ThreadPoolExecutor, TimeoutError as Late
from datetime import datetime, timezone

import httpx

from .. import config

_client = httpx.Client(timeout=httpx.Timeout(4.0, connect=2.0), follow_redirects=True, headers={"Accept": "application/rdap+json"})
_cache: dict[str, tuple[float, dict]] = {}
_lock = threading.Lock()
TWO_LEVEL = {"co.uk", "org.uk", "ac.uk", "gov.uk", "com.ng", "gov.ng", "co.za", "gov.cm", "com.cm", "co.cm", "gouv.fr", "gc.ca", "com.au", "gov.au", "co.ke", "go.ke"}

# A country named as a place ("Host Country: Canada", "study in France") is not its government speaking. It is when an office
# of that country stands within a few words of the name: "Canada visa lottery", "ambassade du Canada", "the British government"
_OFFICE = r"(?:govern\w+|gouvernement\w*|gov'?t|embass\w+|ambassade|consul\w+|immigration|high commission|haut[- ]commissariat|visas?|ircc|minist\w+)"


def _state(country: str, *always: str) -> str:
    near = rf"\b{country}\W+(?:\w+\W+){{0,3}}{_OFFICE}\b|\b{_OFFICE}\W+(?:\w+\W+){{0,3}}{country}"
    return "|".join((near, *always))


INTERNATIONAL = "an international organisation"

# who a message may claim to be, and the only places their links can point to
INSTITUTIONS = [
    (_state(r"canad\w*"), "the Canadian government", "le gouvernement canadien", ("canada.ca", "gc.ca")),
    (_state(r"(?:usa|(?-i:US)|u\.s\.|united states|[ée]tats[- ]unis|american|am[ée]ricaine?)", r"\b(?:us embassy|dv ?lottery|green card)\b"), "the US government", "le gouvernement américain", ("state.gov", "usembassy.gov", "usa.gov", "uscis.gov")),
    (_state(r"(?:uk|united kingdom|royaume[- ]uni|british|britannique)", r"\bchevening\b"), "the UK government", "le gouvernement britannique", ("gov.uk", "chevening.org")),
    (_state(r"(?:france|fran[çc]aise?)", r"\bcampus ?france\b"), "the French government", "le gouvernement français", ("campusfrance.org", "gouv.fr", "france-visas.gouv.fr")),
    (r"\b(cnps|caisse nationale de pr[ée]voyance sociale)\b", "CNPS", "la CNPS", ("cnps.cm",)),
    (r"\b(dgi|direction g[ée]n[ée]rale des imp[ôo]ts|directorate general of taxation)\b", "the tax office (DGI)", "les impôts (DGI)", ("impots.cm", "dgi.cm")),
    (r"(?-i:\bANTIC\b)", "ANTIC", "l'ANTIC", ("antic.cm",)),
    (r"\b(minesup|minfopra|minesec|minsant|minefop|minpostel|minproff|minjec|gouvernement camerounais|government of cameroon|r[ée]publique du cameroun|prime minister|premier ministre|pr[ée]sidence)\b",
     "the Cameroon government", "le gouvernement camerounais", ("gov.cm", "minesup.gov.cm", "minfopra.gov.cm", "prc.cm", "spm.gov.cm")),
    (r"\bmtn\b|momo|mobile ?money", "MTN", "MTN", ("mtn.cm", "mtnonline.com", "mtn.com")),
    (r"\borange\b", "Orange", "Orange", ("orange.cm", "orange.com")),
    (r"\bcamtel\b", "Camtel", "Camtel", ("camtel.cm",)),
    (r"\beneo\b", "Eneo", "Eneo", ("eneo.cm", "eneocameroon.cm")),
    (r"\bcamwater\b", "Camwater", "Camwater", ("camwater.cm",)),
    (r"\bexpress ?union\b", "Express Union", "Express Union", ("expressunion.net",)),
    (r"\bsoci[ée]t[ée] g[ée]n[ée]rale\b", "Société Générale", "Société Générale", ("societegenerale.cm", "societegenerale.com")),
    (r"\bcampost\b", "Campost", "Campost", ("campost.cm",)),
    (r"\becobank\b", "Ecobank", "Ecobank", ("ecobank.com",)),
    (r"(?-i:\bUBA\b)", "UBA", "UBA", ("ubacameroon.com", "ubagroup.com")),
    (r"\bafriland\b", "Afriland First Bank", "Afriland First Bank", ("afrilandfirstbank.com",)),
    (r"\bbicec\b", "BICEC", "BICEC", ("bicec.com",)),
    (r"\b(unicef|unesco|united nations|nations unies|world bank|banque mondiale|daad|erasmus|mastercard foundation)\b|(?-i:\b(?:UN|WHO|OMS)\b)",
     INTERNATIONAL, "une organisation internationale", ("un.org", "unicef.org", "unesco.org", "who.int", "worldbank.org", "daad.de", "erasmus-plus.ec.europa.eu", "europa.eu", "mastercardfdn.org")),
]


LOCAL_SITES = ("ubacameroon.com", "afrilandfirstbank.com", "bicec.com", "expressunion.net", "ecobank.com")  # used here, with an address that does not end in .cm


def enabled() -> bool:
    return config.flag("CHECKAM_LINKCHECK", True)


def registrable(host: str) -> str:
    parts = host.lower().strip(".").split(".")
    if len(parts) >= 3 and ".".join(parts[-2:]) in TWO_LEVEL:
        return ".".join(parts[-3:])
    return ".".join(parts[-2:])


_pool = ThreadPoolExecutor(max_workers=4)
_jobs: dict[str, object] = {}
_bootstrap: dict[str, str] = {}


def _registry_for(domain: str) -> str:
    """The registry's own RDAP address for this ending (IANA directory, read once); rdap.org when unknown."""
    if not _bootstrap:
        try:
            for tlds, urls in _client.get("https://data.iana.org/rdap/dns.json").json().get("services", []):
                for tld in tlds:
                    _bootstrap[tld.lower()] = urls[0].rstrip("/") + "/"
        except (httpx.HTTPError, ValueError):
            pass
    return _bootstrap.get(domain.rsplit(".", 1)[-1], "https://rdap.org/")


_whois_server: dict[str, str] = {}
CREATED = re.compile(r"(?im)^\W*(?:creation date|created(?: on| date)?|registration (?:time|date)|registered(?: on)?|domain registration date)\W*?:\s*(\d{4})[-./](\d{2})[-./](\d{2})")


def _whois(server: str, question: str) -> str:
    with socket.create_connection((server, 43), timeout=3) as c:
        c.settimeout(3)
        c.sendall((question + "\r\n").encode())
        parts = []
        while len(parts) < 32 and (got := c.recv(4096)):
            parts.append(got)
    return b"".join(parts).decode("utf-8", "replace")


def _born_whois(domain: str) -> datetime | None:
    """The older registry service. Country endings such as .cm and .cn answer here and not on RDAP."""
    ending = domain.rsplit(".", 1)[-1]
    if ending not in _whois_server:
        hit = re.search(r"(?im)^whois:\s*(\S+)", _whois("whois.iana.org", ending))
        _whois_server[ending] = hit.group(1) if hit else ""
    hit = CREATED.search(_whois(_whois_server[ending], domain)) if _whois_server[ending] else None
    return datetime(*map(int, hit.groups()), tzinfo=timezone.utc) if hit else None


def prefetch(hosts: list[str]) -> None:
    """Start the registry lookups as soon as the links are known, while the other agents work."""
    for h in hosts:
        d = registrable(h)
        with _lock:
            if d not in _jobs:
                _jobs[d] = _pool.submit(_age, d)


def age_days(host: str, budget: float = 5.0) -> int | None:
    """Days since the site was registered, or None when the registry does not answer within the budget."""
    d = registrable(host)
    prefetch([host])
    try:
        return _jobs[d].result(timeout=budget)
    except Late:
        return None
    finally:
        with _lock:
            job = _jobs.get(d)
            if job is not None and job.done():
                _jobs.pop(d, None)


def _age(domain: str) -> int | None:
    with _lock:
        hit = _cache.get(domain)
        if hit and time.time() - hit[0] < 6 * 3600:
            return hit[1].get("age")
    age = None
    try:
        for last in (False, True):  # a busy registry gets one more chance: an old site must not look unknown because of one refusal
            r = _client.get(f"{_registry_for(domain)}domain/{domain}")
            busy = r.status_code == 429 or r.status_code >= 500
            if not busy or last:
                break
            time.sleep(0.5)
        if busy:
            return None  # a refusal is not an answer, so it is not remembered
        if r.status_code == 200:
            for e in r.json().get("events", []):
                if e.get("eventAction") == "registration":
                    born = datetime.fromisoformat(e["eventDate"].replace("Z", "+00:00"))
                    age = (datetime.now(timezone.utc) - born).days
                    break
        if age is None and domain.rsplit(".", 1)[-1] not in _bootstrap:
            born = _born_whois(domain)
            age = (datetime.now(timezone.utc) - born).days if born else None
    except (httpx.HTTPError, OSError, ValueError, KeyError):
        return None  # not remembered: the next check asks again
    with _lock:
        _cache[domain] = (time.time(), {"age": age})
    return age


STRICT_NAME = {"MTN": r"\bmtn\b"}  # "MoMo" or "mobile money" named as the way to pay is not MTN speaking


def claimed(text: str, lang: str = "en", strict: bool = False) -> tuple[str, tuple[str, ...]] | None:
    """Who the message claims to be. strict: only an organisation it actually names, for advice; the default also counts the payment
    channel it mentions, which is what a link check needs (a "MoMo" message must lead to MTN's own site)."""
    for rx, en, fr, domains in INSTITUTIONS:
        if strict and en in STRICT_NAME:
            rx = STRICT_NAME[en]
        if re.search(rx, text, flags=re.I):
            return (fr if lang == "fr" else en), domains
    return None


def belongs(host: str, domains: tuple[str, ...]) -> bool:
    host = host.lower()
    return any(host == d or host.endswith("." + d) for d in domains)


# ---------------------------------------------------------------------------------------------------------------
# What the address itself gives away, before any lookup: a look-alike of a known name, foreign letters made to look
# like ours, a bare number instead of a name, a free page builder, an ending scam sites buy because it costs nothing.
BRANDS = {"mtn": ("mtn.cm", "mtnonline.com", "mtn.com"), "momo": ("mtn.cm", "mtnonline.com", "mtn.com"), "orange": ("orange.cm", "orange.com"),
          "campost": ("campost.cm",), "eneo": ("eneo.cm", "eneocameroon.cm"), "camtel": ("camtel.cm",), "nexttel": ("nexttel.cm",), "canada": ("canada.ca", "gc.ca"),
          "minesup": ("minesup.gov.cm",), "unicef": ("unicef.org",), "whatsapp": ("whatsapp.com", "wa.me"), "facebook": ("facebook.com", "fb.com"),
          "paypal": ("paypal.com",), "afriland": ("afrilandfirstbank.com",), "ecobank": ("ecobank.com",), "uba": ("ubagroup.com",), "bicec": ("bicec.com",)}
CHEAP_ENDINGS = {"xyz", "top", "click", "icu", "buzz", "sbs", "cyou", "monster", "tk", "ml", "ga", "cf", "gq", "rest", "cfd", "lol", "work", "shop", "site", "online", "live", "vip"}
# forms: the address is the form maker's, so it says nothing about who is asking
FORM_HOSTS = ("forms.gle", "docs.google.com", "forms.office.com", "forms.microsoft.com", "forms.cloud.microsoft", "typeform.com", "tally.so", "jotform.com",
              "surveymonkey.com", "kobotoolbox.org", "cognitoforms.com", "zohopublic.com", "airtable.com")
FREE_BUILDERS = FORM_HOSTS + ("blogspot.", "wixsite.com", "weebly.com", "github.io", "firebaseapp.com", "web.app", "netlify.app", "vercel.app", "glitch.me", "000webhostapp.com",
                 "godaddysites.com", "google.com/forms", "sites.google.com", "wordpress.com", "carrd.co", "webflow.io", "pages.dev")


# Endings whose registry gives a name only to the kind of body it is for, after checking it. A plain .cm, .com or .org is sold to
# anyone, so it proves nothing. Such a site can still be broken into: this says whose page it is, never that a message is true.
# Sources: the registries' rules as summarised on Wikipedia (.gov, .edu, .int, .uk, .ng, .cn, .cm), read 12 December 2026;
# gouv.fr and gc.ca are the two governments' own zones
CLOSED_ENDINGS = ("gov", "mil", "edu", "int", "gov.cm", "gouv.fr", "gc.ca", "gov.uk", "ac.uk", "gov.ng", "edu.ng", "gov.cn", "edu.cn")


def closed(host: str) -> bool:
    return host.lower().strip(".").endswith(tuple("." + e for e in CLOSED_ENDINGS))


def is_form(host: str) -> bool:
    return any(host == h or host.endswith("." + h) for h in FORM_HOSTS)


def built_free(host: str) -> bool:
    """A page anyone can put up on somebody else's site: the age of that site says nothing about the page."""
    return any(host == f.rstrip(".") or host.endswith("." + f.rstrip(".")) or f in host for f in FREE_BUILDERS if "/" not in f)


# Cyrillic and Greek letters that print like Latin ones, the ones look-alike addresses are made of
LOOKALIKE = str.maketrans({"а": "a", "е": "e", "о": "o", "р": "p", "с": "c", "у": "y", "х": "x", "і": "i", "ј": "j", "ѕ": "s",
                           "ԁ": "d", "һ": "h", "к": "k", "м": "m", "н": "h", "т": "t", "в": "b", "ո": "n", "ı": "i",
                           "α": "a", "ο": "o", "ρ": "p", "ν": "v", "τ": "t", "κ": "k", "ι": "i", "μ": "u", "ε": "e"})


def _readable(host: str) -> str:
    try:
        return host.encode("ascii").decode("idna") if "xn--" in host else host
    except UnicodeError:
        return host


def foreign_letters(host: str) -> bool:
    """Any letter outside plain a-z in an address, written out or as xn--: another alphabet (Cyrillic о, Greek ο) or an
    accented copy (ý, ń). The addresses people in Cameroon really use are written in plain letters, and these are how a
    real name is copied."""
    return "xn--" in host or not host.isascii()


def misspelt(token: str, brand: str) -> bool:
    """"mtnn", "orrange", "oragne", "0range": a brand name one keystroke away. Short names (mtn, uba) only by a doubled or
    added letter, since one changed letter turns them into other ordinary words."""
    if token == brand or not token.isalpha() and not any(c.isdigit() for c in token):
        return False
    t = token.replace("0", "o").replace("1", "l")
    if t == brand:
        return True
    if not t or t[0] != brand[0]:
        return False  # a copy keeps the first letter people read: "range" and "arange" are words, not copies of orange
    if len(brand) <= 4:
        return len(t) == len(brand) + 1 and any(t[:i] + t[i + 1:] == brand for i in range(len(t)))
    if abs(len(t) - len(brand)) > 1:
        return False
    if len(t) == len(brand):
        diff = [i for i in range(len(t)) if t[i] != brand[i]]
        return len(diff) == 1 or (len(diff) == 2 and diff[1] == diff[0] + 1 and t[diff[0]] == brand[diff[1]] and t[diff[1]] == brand[diff[0]])
    longer, shorter = (t, brand) if len(t) > len(brand) else (brand, t)
    return any(longer[:i] + longer[i + 1:] == shorter for i in range(len(longer)))


def shape(host: str) -> list[tuple[str, str, str]]:
    """(strength, English, French) for each thing the address itself gives away. strength is 'strong' or 'weak'."""
    host = host.lower().strip(".")
    out: list[tuple[str, str, str]] = []
    if re.fullmatch(r"\d{1,3}(?:\.\d{1,3}){3}", host):
        return [("strong", "It sends you to a bare number address instead of a website name, which real companies do not do",
                 "Il vous envoie vers une adresse faite de chiffres au lieu d'un nom de site, ce que les vraies entreprises ne font pas")]
    if foreign_letters(host):
        out.append(("strong", "The address uses foreign letters made to look like ours, a way to copy a real name",
                    "L'adresse utilise des lettres étrangères faites pour ressembler aux nôtres, une façon de copier un vrai nom"))
    # read look-alike letters as the letters they imitate (Cyrillic о as o, т as t): "оrange-money.cm" is checked as orange-money.cm
    import unicodedata
    # and accents dropped: "mtń.cm" is checked as mtn.cm
    host = "".join(c for c in unicodedata.normalize("NFKD", _readable(host).translate(LOOKALIKE)) if not unicodedata.combining(c))
    dom = registrable(host)
    tokens = [t for t in re.split(r"[.\-_0-9]+", host) if t]
    for brand, official in BRANDS.items():
        if any(t == brand or (len(brand) >= 4 and t.startswith(brand) and len(t) <= len(brand) + 9) for t in tokens):
            if not any(host == d or host.endswith("." + d) for d in official):
                out.append(("strong", f"The address contains the name {brand.upper() if len(brand) < 5 else brand.title()} but is not their site (theirs ends in {official[0]})",
                            f"L'adresse contient le nom {brand.upper() if len(brand) < 5 else brand.title()} mais n'est pas leur site (le leur finit par {official[0]})"))
                break
    else:
        # digits standing for letters ("0range", "paypa1") are read as the letters
        typed = [t for t in re.split(r"[.\-_]+", host.replace("0", "o").replace("1", "l")) if t]
        copied = next(((b, o) for b, o in BRANDS.items() for t in typed if misspelt(t, b) or (t == b and t not in tokens)), None)
        if copied and not any(host == d or host.endswith("." + d) for d in copied[1]):
            b = copied[0].upper() if len(copied[0]) < 5 else copied[0].title()
            out.append(("strong", f"The address copies the name {b} with one letter changed, added or doubled (theirs ends in {copied[1][0]})",
                        f"L'adresse copie le nom {b} avec une lettre changée, ajoutée ou doublée (le leur finit par {copied[1][0]})"))
    if built_free(host):
        out.append(("weak", "It is a page anyone can build for free, not a company's own website",
                    "C'est une page que n'importe qui peut créer gratuitement, pas le site propre d'une entreprise"))
    elif dom.rsplit(".", 1)[-1] in CHEAP_ENDINGS and dom not in {"live", "online"}:
        out.append(("weak", f"The ending .{dom.rsplit('.', 1)[-1]} costs almost nothing, which is why scam sites favour it",
                    f"La terminaison .{dom.rsplit('.', 1)[-1]} ne coûte presque rien, c'est pourquoi les sites d'arnaque l'aiment"))
    if host.count("-") >= 3:
        out.append(("weak", "The address is stuffed with hyphens, a common way to make a fake name look official",
                    "L'adresse est pleine de tirets, une façon courante de faire passer un faux nom pour officiel"))
    return out
