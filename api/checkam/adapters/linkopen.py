"""Open a link the way a careful person would on somebody else's computer: where does it end, what does the page ask for, and who
owns the form on it. Nothing is typed, clicked, run or saved, and what the page says about itself is never believed.

Safety of the server itself, since the address comes from a stranger:
  - only http and https on their usual ports, and only public addresses. The name is resolved once and the connection goes to
    that very address, so it cannot change between the check and the visit; every redirect is checked again
  - a few redirects, a few seconds, a few hundred kilobytes, no cookies
  - an address that looks like a personal action (confirm, unsubscribe, reset, a token) is not opened: opening it could act for the reader

Who owns a Microsoft Form can be proven: the id in its address starts with the id of the organisation that made it, and Microsoft
publishes which organisation id belongs to which domain. A form made inside MTN's own organisation is MTN's."""
import base64
import html
import ipaddress
import re
import socket
import ssl
import threading
import time
import uuid
from concurrent.futures import ThreadPoolExecutor, TimeoutError as Late
from html.parser import HTMLParser
from urllib.parse import parse_qs, urljoin, urlsplit

import httpx

from .. import config
from ..trace import Trace, timer
from .linkcheck import is_form

HOPS, SECONDS, BYTES, MOST = 5, 6.0, 200_000, 3
AGENT = "Mozilla/5.0 (Linux; Android 13) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/125.0 Mobile Safari/537.36"
PERSONAL = re.compile(r"(?i)unsubscri|opt-?out|d[ée]sabonn|(?:confirm|activate|verify|reset|login|signin|magic)[^/?]*[/?=].{16,}|[?&](?:token|otp|code|auth|key|sig|signature|password|email|phone)=")
MS_FORMS = ("forms.office.com", "forms.microsoft.com", "forms.cloud.microsoft")
MS_PERSONAL = "9188040d-6c67-4c5b-b112-36a304b66dad"   # every free Outlook or Hotmail account
SECRET_FIELD = re.compile(r"(?i)\b(pin|code[ _-]?(?:secret|pin|momo|om)|secret[ _-]?code|mot[ _-]?de[ _-]?passe|otp|cvv|cvc)\b")
APP_FILE = re.compile(r"(?i)\.(apk|xapk|apkm|exe|msi|scr|bat)(?:$|[?#])")

_tls = ssl.create_default_context()
_pool = ThreadPoolExecutor(max_workers=6)
_jobs: dict[str, object] = {}
_seen: dict[str, tuple[float, dict]] = {}
_tenant: dict[str, tuple[float, str]] = {}
_lock = threading.Lock()


def enabled() -> bool:
    return config.flag("CHECKAM_OPEN_LINKS", True)


class _Page(HTMLParser):
    """The words a person would see and the fields to fill in. Nothing is run."""

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.words, self.password, self.secret, self.fields = [], False, False, 0
        self._in = []

    def handle_starttag(self, tag, attrs):
        a = {k: v or "" for k, v in attrs}
        if tag in ("script", "style", "title", "noscript", "template"):
            self._in.append(tag)
        if tag in ("input", "textarea", "select") and a.get("type", "text").lower() not in ("hidden", "submit", "button", "search", "image", "checkbox", "radio"):
            self.fields += 1
            self.password |= a.get("type", "").lower() == "password"
            self.secret |= bool(SECRET_FIELD.search(" ".join(a.get(k, "") for k in ("name", "id", "placeholder", "aria-label")).replace("_", " ")))
        if tag == "meta" and a.get("http-equiv", "").lower() == "refresh" and "url=" in a.get("content", "").lower():
            self.refresh = re.split(r"(?i)url=", a["content"], maxsplit=1)[1].strip(" '\"")

    refresh = ""

    def handle_endtag(self, tag):
        if tag in self._in:
            self._in.remove(tag)

    def handle_data(self, data):
        if not self._in and data.strip() and len(self.words) < 400:
            self.words.append(data.strip())


def _public(host: str) -> str:
    """One public address for this name. Raises when any of its addresses is private, so a name cannot hide one among good ones.
    IPv4 only: the newer kind has several ways to write a private address inside a public one."""
    found = sorted({info[4][0] for info in socket.getaddrinfo(host, None, family=socket.AF_INET, type=socket.SOCK_STREAM)})
    if not found or any(not ipaddress.ip_address(a).is_global or ipaddress.ip_address(a).is_multicast for a in found):
        raise ValueError("not a public address")
    return found[0]


def _get(url: str, left: float) -> tuple[int, dict, bytes]:
    parts = urlsplit(url)
    host = (parts.hostname or "").encode("idna").decode()
    if parts.scheme not in ("http", "https") or not host or parts.username or parts.port not in (None, 80, 443):
        raise ValueError("address not allowed")
    ip = _public(host)
    target = f"{parts.scheme}://{ip}{f':{parts.port}' if parts.port else ''}{parts.path or '/'}{f'?{parts.query}' if parts.query else ''}"
    with httpx.Client(timeout=httpx.Timeout(max(1.0, left), connect=min(3.0, max(1.0, left))), follow_redirects=False, trust_env=False, verify=_tls) as c:
        with c.stream("GET", target, headers={"Host": host, "User-Agent": AGENT, "Accept": "text/html,*/*;q=0.5", "Accept-Language": "fr,en;q=0.8", "Accept-Encoding": "identity"},
                      extensions={"sni_hostname": host}) as r:
            body, until = b"", time.monotonic() + left
            if "html" in r.headers.get("content-type", "html") and "content-encoding" not in r.headers:  # packed bytes can unpack to gigabytes
                for chunk in r.iter_bytes():
                    body += chunk
                    if len(body) >= BYTES or time.monotonic() > until:
                        break
            return r.status_code, dict(r.headers), body[:BYTES]


def _visit(url: str) -> dict:
    """{"ok", "final", "hops", "text", "password", "secret", "fields", "app"}. Never raises."""
    out = {"ok": False, "final": url, "hops": 0, "text": "", "password": False, "secret": False, "fields": 0, "app": False}
    end = time.monotonic() + SECONDS
    try:
        for hop in range(HOPS + 1):
            out["final"], out["hops"] = url, hop
            if APP_FILE.search(url):
                out.update(ok=True, app=True)
                return out
            status, head, body = _get(url, end - time.monotonic())
            go = head.get("location") if status in (301, 302, 303, 307, 308) else ""
            if "android.package-archive" in head.get("content-type", "") or APP_FILE.search(head.get("content-disposition", "").strip('"; ')):
                out.update(ok=True, app=True)
                return out
            page = _Page()
            if not go:
                page.feed(body.decode("utf-8", "replace"))
                go = page.refresh
            if go and hop < HOPS and time.monotonic() < end:
                url = urljoin(url, html.unescape(go))
                if urlsplit(url).scheme not in ("http", "https"):
                    return out
                continue
            out.update(ok=status < 400, text=" ".join(page.words)[:4000], password=page.password, secret=page.secret, fields=page.fields)
            return out
    except Exception:  # unreachable, refused, broken: no answer is no evidence
        pass
    return out


def _full(url: str) -> str:
    url = url.replace("[.]", ".")
    return url if re.match(r"(?i)https?://", url) else "https://" + url


def prefetch(urls: list[str]) -> None:
    """Start opening the links as soon as they are known, while the other agents work."""
    for url in map(_full, urls[:MOST]):
        with _lock:
            if enabled() and not PERSONAL.search(url) and url not in _jobs and url not in _seen:
                _jobs[url] = _pool.submit(_visit, url)


def visit(url: str, trace: Trace | None = None, budget: float = SECONDS + 1) -> dict | None:
    """The page behind one link, or None when it is off, personal or did not answer in time."""
    url = _full(url)
    if not enabled() or PERSONAL.search(url):
        return None
    with _lock:
        hit = _seen.get(url)
    if hit and time.time() - hit[0] < 1800:
        return hit[1]
    prefetch([url])
    with timer() as t:
        job = _jobs.get(url)
        try:
            page = job.result(timeout=budget) if job else None
        except Late:
            page = None
    with _lock:
        _jobs.pop(url, None)
    if page:
        with _lock:
            _seen[url] = (time.time(), page)
            for k in list(_seen)[:-200]:
                del _seen[k]
    if trace:
        trace.log("Investigator", "open_link", input=urlsplit(url).hostname or "", latency_ms=t.ms, status="ok" if page and page["ok"] else "error",
                  output={"ends_at": urlsplit(page["final"]).hostname, "fields": page["fields"], "asks_password": page["password"], "app_file": page["app"]} if page else "no answer",
                  why="where the link really ends and what the page asks for")
    return page


# ------------------------------------------------------------------------------------------------ who made this form
def form_owner(url: str) -> str | None:
    """The id of the Microsoft organisation that made this form, read from the form's own address."""
    parts = urlsplit(url)
    if (parts.hostname or "").lower() not in MS_FORMS:
        return None
    ident = (parse_qs(parts.query).get("id") or [""])[0]
    try:
        return str(uuid.UUID(bytes_le=base64.urlsafe_b64decode(ident[:22] + "==")))
    except ValueError:
        return None


def organisation(domain: str) -> str | None:
    """The Microsoft organisation a domain belongs to, as Microsoft publishes it. None when it has none."""
    with _lock:
        hit = _tenant.get(domain)
    if hit and time.time() - hit[0] < 86_400:
        return hit[1] or None
    try:
        r = httpx.get(f"https://login.microsoftonline.com/{domain}/v2.0/.well-known/openid-configuration", timeout=4, verify=_tls)
        found = re.search(r"[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}", r.json().get("issuer", "")) if r.status_code == 200 else None
        if r.status_code not in (200, 400):
            return None
    except (httpx.HTTPError, ValueError):
        return None
    with _lock:
        _tenant[domain] = (time.time(), found.group(0) if found else "")
    return found.group(0) if found else None


def lands_on(page: dict | None) -> str:
    """The site a link really ends on."""
    return (urlsplit(page["final"]).hostname or "").lower().removeprefix("www.") if page else ""


def owned_by(url: str, domains: tuple[str, ...]) -> bool | None:
    """True: this form was made inside the organisation that holds one of these domains. False: inside another one.
    None: it cannot be told (not a Microsoft form, or the organisation is not on Microsoft)."""
    owner = form_owner(url)
    if not owner:
        return None
    if owner == MS_PERSONAL:
        return False
    with ThreadPoolExecutor(max_workers=4) as pool:
        known = [o for o in pool.map(organisation, domains) if o]
    return (owner in known) if known else None
