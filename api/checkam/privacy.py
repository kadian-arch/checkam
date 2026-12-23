"""Phones, links and masking. Same HMAC pseudonym scheme as the Stop Arnaque 237 release,
so a number pasted by a citizen matches the codes in the published data without anyone
ever seeing the real number."""
import base64
import hashlib
import hmac
import re
import json
from functools import lru_cache
from pathlib import Path

from . import config

_SEP = r"[ .\-]?"
CM_PHONE = re.compile(
    r"(?<![\d\w+])(?:(?:\((?:\+|00)?237\)|(?:\+|00)?237)\+?" + _SEP + r")?0?" + _SEP + r"([26](?:" + _SEP + r"\d){8})(?!\d)(?!\s*(?:f?cfa|xaf|francs?|frs)\b)",
    re.I,
)
TOKEN = re.compile(r"\[PHONE:([0-9a-z]{3}-[a-z]{6}|intl-[a-z]{6})\]")
URL = re.compile(r"(?i)\b((?:https?://|www\.)[^\s<>\"']+|(?:[a-z0-9-]+(?:\[\.\]|\.))+(?:com|cm|net|org|click|xyz|top|info|online|site|link|me|io|app|ly|gl|co|gd|cc|tk|ml|ga|cf|gq|ws|biz|live|shop|store|vip|fr|ng|ca|us|uk|gle|microsoft|gov|edu|eu|africa|cn)\b(?:/[^\s]*)?)")
INVISIBLE = re.compile(r"[\U000E0000-\U000E007F\U000E0100-\U000E01EF\uFE00-\uFE0E\u200B\u200C\u200E\u200F\u2060-\u2064\uFEFF\u00AD\u202A-\u202E\u2066-\u2069]"
                       r"|(?<=\w)\u200D|(?<=\w)\uFE0F(?!\u20E3)")  # not the joiner and selector of an emoji (1\uFE0F\u20E3, family emoji)
PIN_ASK = re.compile(r"(?i)\b(pin|code secret|mot de passe|password|otp|code de (?:confirmation|v[ée]rification)|\*126\*|#150)\b")

# public operator lines printed in their own messages (kept as they are)
OFFICIAL = {"650528787", "698717171", "690009500", "690009300", "690009200", "670362187"}
DOMAINS = {"mtn.cm", "orange.cm", "camtel.cm", "mtnonline.com"}
SENDER_NAMES: set[str] = set()


CHANNELS_FILE = Path(__file__).parent / "data" / "official_channels.json"


def channel_problems(data) -> list[str]:
    """Everything that makes a channel list unsafe to trust. A wrong official number sends people to a
    scammer, so one problem rejects the whole file; the built-in lists stay in force."""
    if not isinstance(data, dict) or not data:
        return ["the file must be an object with one entry per operator"]
    problems, seen = [], {}
    for name, op in data.items():
        if not isinstance(op, dict):
            problems.append(f"{name}: must be an object")
            continue
        if not [s for s in op.get("sources", []) if isinstance(s, str) and s.startswith(("https://", "SMS received"))]:
            problems.append(f"{name}: every operator needs at least one source link or 'SMS received on (date)'")
        for key in ("sender_names", "short_codes", "whatsapp", "numbers", "websites", "sources"):
            v = op.get(key, [])
            if not isinstance(v, list) or not all(isinstance(x, str) for x in v):
                problems.append(f"{name}.{key}: must be a list of text values")
        for n in op.get("whatsapp", []) + op.get("numbers", []):
            digits = re.sub(r"\D", "", str(n))
            if len(digits) == 12 and digits.startswith("237"):
                digits = digits[3:]
            if not re.fullmatch(r"[26]\d{8}", digits):
                problems.append(f"{name}: {n} is not a 9-digit Cameroon number")
            elif digits in seen and seen[digits] != name:
                problems.append(f"{name}: {digits} is also listed for {seen[digits]}; one number cannot belong to two operators")
            seen.setdefault(digits, name)
        for code in op.get("short_codes", []):
            if not re.fullmatch(r"[*#]\d{2,4}(?:\*\d+)*\*?#|\d{3,5}", str(code).strip()):
                problems.append(f"{name}: '{code}' must be one code per item, like *126#")
        for d in op.get("websites", []):
            host = str(d).lower().removeprefix("https://").removeprefix("http://").removeprefix("www.").strip("/")
            if name.lower() not in host:
                problems.append(f"{name}: website {d} does not belong to {name}")
    return problems


def load_channels(path: Path = CHANNELS_FILE) -> list[str]:
    """Sourced operator channels add to the built-in lists, never replace them. A broken or unsafe file is
    ignored as a whole and reported; it never stops the app."""
    if not path.exists():
        return []
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (ValueError, OSError) as e:
        return [f"not valid JSON: {e}"]
    problems = channel_problems(data)
    if problems:
        return problems
    for op in data.values():
        OFFICIAL.update(re.sub(r"\D", "", n)[-9:] for n in op.get("whatsapp", []) + op.get("numbers", []))
        DOMAINS.update(d.lower().removeprefix("https://").removeprefix("www.").strip("/") for d in op.get("websites", []))
        SENDER_NAMES.update(re.sub(r"[\s'_-]", "", s).lower() for s in op.get("sender_names", []) if s.strip())
    return []


CHANNEL_PROBLEMS = load_channels()
OFFICIAL_DOMAINS = re.compile(r"(?i)(^|\.)(" + "|".join(re.escape(d) for d in sorted(DOMAINS)) + r")$")


@lru_cache(maxsize=1)
def _key() -> bytes | None:
    if config.PSEUDONYM_KEY_B64:
        return base64.b64decode(config.PSEUDONYM_KEY_B64)
    if config.PSEUDONYM_KEY_FILE and Path(config.PSEUDONYM_KEY_FILE).exists():
        return Path(config.PSEUDONYM_KEY_FILE).read_bytes().strip()
    return None


def _code(value: str, key: bytes) -> str:
    digest = hmac.new(key, value.encode(), hashlib.sha256).digest()
    return "".join("abcdefghjkmnpqrstuvwxyz"[b % 23] for b in digest[:6])


def normalize_cm(raw: str):
    d = re.sub(r"\D", "", raw)
    if d.startswith("00237"):
        d = d[5:]
    elif d.startswith("237") and len(d) == 12:
        d = d[3:]
    if len(d) == 10 and d[0] == "0" and d[1] in "26":
        d = d[1:]  # written with a leading zero
    return d if len(d) == 9 and d[0] in "26" else None


def pseudonym(digits: str) -> str | None:
    key = _key()
    return f"{digits[:3]}-{_code(digits, key)}" if key else None


def raw_numbers(text: str) -> list[tuple[str, str]]:
    """(code, digits) for each ordinary phone number in a message. Used only to seal the numbers of a message judged a scam."""
    clean, _ = strip_invisible(text)
    out: dict[str, str] = {}
    for m in CM_PHONE.finditer(clean):
        d = normalize_cm(m.group(0))
        if d and d not in OFFICIAL and pseudonym(d):
            out[pseudonym(d)] = d
    return list(out.items())


# letters dressed in another form, read as the plain letter: mathematical bold 𝐌𝐓𝐍 as MTN, full-width ６７７ as 677.
# Only these blocks: NFKC on everything would also rewrite ordinary punctuation people type.
STYLED = re.compile(r"[\U0001D400-\U0001D7FF\uFF01-\uFF5E\u2460-\u24FF\U0001F130-\U0001F189]")


def strip_invisible(text: str) -> tuple[str, int]:
    """Invisible characters (zero-width, direction overrides that reverse how an address reads) are removed and counted;
    styled letters are read as plain ones."""
    import unicodedata
    found = len(INVISIBLE.findall(text or ""))
    plain = STYLED.sub(lambda m: unicodedata.normalize("NFKC", m.group(0)), INVISIBLE.sub("", text or ""))
    return plain, found


EMAIL = re.compile(r"(?i)[a-z0-9][\w.+-]*@((?:[a-z0-9-]+\.)+[a-z]{2,})")
# the last line of a one-time code SMS ("@login.example.com #123456", the Web OTP format) names the site allowed to
# read the code by itself; it is not a link anyone is asked to open
# "gagne 750F-2000F.Top 17/semaine": an amount, a full stop and the next sentence with no space between them, not a site
AMOUNT_THEN_SENTENCE = re.compile(r"(?:\d[\d,]*(?:[Ff]|[Ff]?[Cc][Ff][Aa]|[Xx][Aa][Ff]|[Uu]|[Kk]|[GgMm][Bb])-?)+\.[A-Z][a-z]+")
WEB_OTP = re.compile(r"(?im)(?:^|\s)@?((?:[a-z0-9-]+(?:\.|\[\.\]))+[a-z]{2,})\s+#\S+\s*$")


# "https://mtn.cm@login-verif.net/momo": a browser ignores everything before the @, so the link opens login-verif.net.
# The part before it is a decoy, written to look like the real site. Read the address the way the browser does.
USERINFO = re.compile(r"(?i)(https?://|\bwww\.)([^\s/@<>\"']{1,200})@(?=[a-z0-9\[])")


def _without_decoys(text: str) -> tuple[str, list[str]]:
    decoys = [m.group(2).lower() for m in USERINFO.finditer(text)]
    return USERINFO.sub(lambda m: m.group(1), text), decoys


def disguised_links(text: str) -> list[dict]:
    """Each address that shows one site before an @ and opens another after it."""
    out = []
    for m in USERINFO.finditer(text):
        opens = _host(re.split(r"[\s<>\"']", text[m.end():], maxsplit=1)[0])
        if opens:
            out.append({"shows": m.group(2).lower().removeprefix("www."), "opens": opens})
    return out


def _host(address: str) -> str:
    return re.sub(r"(?i)^https?://", "", address).replace("[.]", ".").split("/")[0].lower().removeprefix("www.").rstrip(".,;:!?)")


def addresses(text: str) -> dict[str, str]:
    """The full address behind each site named in a message, to open it. Never stored: an address can carry a person's own code."""
    found: dict[str, str] = {}
    for m in URL.findall(WEB_OTP.sub(" ", EMAIL.sub(" ", _without_decoys(strip_invisible(text)[0])[0]))):
        if not AMOUNT_THEN_SENTENCE.fullmatch(m) and _host(m):
            found.setdefault(_host(m), m.rstrip(".,;:!?)"))
    return found


def extract(text: str) -> dict:
    """Numbers (as dataset codes), links and evasion signals found in a message."""
    clean, hidden = strip_invisible(text)
    clean = clean.replace("\u2019", "'").replace("\u02bc", "'")  # phones type a curly apostrophe; every French rule is written with a straight one
    numbers, official = [], []
    for m in CM_PHONE.finditer(clean):
        d = normalize_cm(m.group(0))
        if not d:
            continue
        if d in OFFICIAL:
            official.append(d)
            continue
        code = pseudonym(d)
        numbers.append({"code": code, "prefix": d[:3]})
    numbers += [{"code": c, "prefix": c[:3]} for c in TOKEN.findall(clean)]
    # an email address is a way to write to someone, not a site the message sends you to
    linkable, decoys = _without_decoys(clean)
    emails = []
    for m in EMAIL.finditer(linkable):
        if m.group(1).lower() not in emails:
            emails.append(m.group(1).lower())
    links = []
    for m in URL.findall(WEB_OTP.sub(" ", EMAIL.sub(" ", linkable))):
        if AMOUNT_THEN_SENTENCE.fullmatch(m):
            continue
        host = _host(m)
        if host and host not in links:
            links.append(host)
    return {
        "text": clean,
        "numbers": numbers,
        "official_numbers": official,
        "links": [h for h in links if not OFFICIAL_DOMAINS.search(h)],
        "official_links": [h for h in links if OFFICIAL_DOMAINS.search(h)],
        "email_domains": emails,
        "hidden_characters": hidden,
        "disguised_links": disguised_links(clean),
        "asks_for_secret": bool(PIN_ASK.search(clean)),
    }


# a secret typed into a message ("my PIN is 4821", "code: 552190") is never stored
SECRET_CODE = re.compile(r"(?i)\b(pin|otp|code(?: secret)?|mot de passe|password|passcode|cvv)\b(\W{0,4}(?:is|est|:|=)?\W{0,3})(\d{4,8})\b")


def mask(text: str, keep=None) -> str:
    """What gets stored for a citizen check: real numbers replaced by their codes, secret codes removed, and emails, accounts, cards
    and identity numbers replaced by tokens (sealed in the vault when `keep` is given)."""
    clean, _ = strip_invisible(text)
    clean = SECRET_CODE.sub(lambda m: f"{m.group(1)}{m.group(2)}[CODE]", clean)

    def rep(m):
        d = normalize_cm(m.group(0))
        if not d or d in OFFICIAL:
            return m.group(0)
        code = pseudonym(d)
        return f"[PHONE:{code}]" if code else "[PHONE]"

    return hide_identifiers(CM_PHONE.sub(rep, clean), keep)


# ---------------------------------------------------------------------------------------------------------------
# What else identifies a person in a message: an email address, a bank account, a card, an identity document number. These are
# recognised by their form, which is what they are (an address has an @, an account follows the IBAN layout, a card number passes
# the Luhn check). A name is found only where an operator receipt prints it in a fixed place; a name or a street anywhere else needs the model
# and is not claimed here.
EMAIL_ANY = re.compile(r"(?i)\b[a-z0-9][\w.+-]*@(?:[a-z0-9-]+\.)+[a-z]{2,}\b")
IBAN = re.compile(r"\b[A-Z]{2}\d{2}(?: ?[A-Z0-9]){11,30}\b")
CARD = re.compile(r"(?<![\d])(?:\d[ -]?){12,18}\d(?![\d])")
# Operator receipts print the other person's name in capitals in fixed places: "withdrawn ... at JOHN MBAH on 2026-12-22",
# "Cash in of 550 XAF to JOHN MBAH (2376...)". That position is a form, so it is hidden like the number beside it.
RECEIPT_NAME = re.compile(r"\b(at|to|from|by|à|de|par|chez)\s+([A-ZÀ-Ý][A-ZÀ-Ý'\-]+(?:\s+[A-ZÀ-Ý][A-ZÀ-Ý'\-]+){1,4})"
                          r"(?=\s*\(\s*(?:\+?237|\[PHONE)|\s+(?:on|le)\s+\d{4}-\d{2}-\d{2})")
ID_DOC = re.compile(r"(?i)\b(c\.?n\.?i\.?|carte (?:nationale )?d'identit[ée]|national id(?: card)?|id card|passport|passeport)\b[^\d\n\[]{0,14}((?:[A-Z]{0,3}\d[A-Z0-9 \-]{5,16}[A-Z0-9]))", re.I)


def _luhn(digits: str) -> bool:
    total, flip = 0, False
    for ch in reversed(digits):
        n = int(ch)
        if flip:
            n = n * 2 - 9 if n * 2 > 9 else n * 2
        total += n
        flip = not flip
    return total % 10 == 0


def hide_identifiers(text: str, keep=None) -> str:
    """Replace emails, bank accounts, cards and identity numbers by a token that is the same every time for the same value.
    `keep(kind, token, original)` is called for each, so the original can be sealed in the vault and recovered later for a stated reason."""
    key = _key()

    def token(kind: str, value: str) -> str:
        norm = re.sub(r"[\s\-]", "", value).lower()
        t = f"[{kind}:{_code(norm, key)[:8]}]" if key else f"[{kind}]"
        if keep and key:
            keep(kind, t, value)
        return t

    text = EMAIL_ANY.sub(lambda m: token("EMAIL", m.group(0)), text)
    text = IBAN.sub(lambda m: token("ACCOUNT", m.group(0)) if len(re.sub(r"\s", "", m.group(0))) >= 15 else m.group(0), text)
    text = CARD.sub(lambda m: token("CARD", m.group(0)) if _luhn(re.sub(r"\D", "", m.group(0))) else m.group(0), text)
    text = ID_DOC.sub(lambda m: m.group(0).replace(m.group(2), token("ID", m.group(2))), text)
    text = RECEIPT_NAME.sub(lambda m: f"{m.group(1)} {token('NAME', m.group(2))}", text)
    return text


# ---------------------------------------------------------------------------------------------------------------
# Speech recognition writes what it hears: a phone number comes out as "six five five one one two two three three" and
# an amount as "fifty thousand francs". The checks read digits, so spoken numbers become digits first (English and French).
_UNITS = {"zero": 0, "zéro": 0, "oh": 0, "one": 1, "un": 1, "two": 2, "deux": 2, "three": 3, "trois": 3, "four": 4, "quatre": 4, "five": 5, "cinq": 5, "six": 6,
          "seven": 7, "sept": 7, "eight": 8, "huit": 8, "nine": 9, "neuf": 9, "ten": 10, "dix": 10, "eleven": 11, "onze": 11, "twelve": 12, "douze": 12,
          "thirteen": 13, "treize": 13, "fourteen": 14, "quatorze": 14, "fifteen": 15, "quinze": 15, "sixteen": 16, "seize": 16, "seventeen": 17, "eighteen": 18,
          "nineteen": 19}
_TENS = {"twenty": 20, "vingt": 20, "thirty": 30, "trente": 30, "forty": 40, "quarante": 40, "fifty": 50, "cinquante": 50, "sixty": 60, "soixante": 60,
         "seventy": 70, "eighty": 80, "ninety": 90}
_DIGIT_WORDS = r"(?:zero|zéro|oh|one|two|three|four|five|six|seven|eight|nine|un|deux|trois|quatre|cinq|sept|huit|neuf)"
_RUN = re.compile(rf"(?i)\b{_DIGIT_WORDS}(?:[\s,.\-]+{_DIGIT_WORDS}){{5,}}\b")
_NUMBER_WORDS = "|".join(sorted(list(_UNITS) + list(_TENS) + ["hundred", "cent", "cents", "thousand", "mille", "million", "millions", "and", "et", "vingts"], key=len, reverse=True))
_AMOUNT = re.compile(rf"(?i)\b((?:(?:{_NUMBER_WORDS})(?:[\s\-]+|\b))+)(?:(?=\s*(?:francs?|fcfa|f cfa|cfa|xaf|frs?\b))|(?<=thousand\s)|(?<=mille\s)|(?<=million\s)|(?<=millions\s)|(?<=thousand)|(?<=mille)|(?<=million))")


def _words_to_int(chunk: str) -> int | None:
    total, current = 0, 0
    toks = [t for t in re.split(r"[\s\-]+", chunk.lower().strip()) if t and t not in ("and", "et")]
    if not toks:
        return None
    for t in toks:
        if t in _UNITS:
            current += _UNITS[t]
        elif t in _TENS:
            current += _TENS[t]
        elif t in ("vingt", "vingts") and current == 4:
            current = 80
        elif t in ("hundred", "cent", "cents"):
            current = (current or 1) * 100
        elif t in ("thousand", "mille"):
            total += (current or 1) * 1000
            current = 0
        elif t in ("million", "millions"):
            total += (current or 1) * 1_000_000
            current = 0
        else:
            return None
    return total + current


def normalize_spoken(text: str) -> str:
    """Numbers spoken aloud become digits. Six or more digit words in a row are a phone number; a number in words followed by
    thousand, mille, million or a currency word is an amount. Ordinary sentences are left alone."""
    if not text:
        return text
    text = _RUN.sub(lambda m: "".join(str(_UNITS[w.lower()]) for w in re.findall(_DIGIT_WORDS, m.group(0), flags=re.I)), text)

    def amount(m: re.Match) -> str:
        chunk = m.group(1)
        n = _words_to_int(chunk)
        if n is None or n < 100 and not re.search(r"(?i)thousand|mille|million", chunk):
            return m.group(0)
        return f"{n} "

    return _AMOUNT.sub(amount, text)
