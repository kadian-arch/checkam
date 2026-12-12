import difflib
import re
import unicodedata
from functools import lru_cache

_TOKEN = re.compile(r"\[[A-Z_]+(?::[^\]]*)?\]")


def norm(text: str) -> str:
    t = (text or "").lower()
    if not t.isascii():
        t = "".join(c for c in unicodedata.normalize("NFKD", t) if not unicodedata.combining(c))
    t = _TOKEN.sub(" ", t)
    t = re.sub(r"\d+", "#", t)
    return re.sub(r"[^a-z#]+", " ", t).strip()


def shingles(text: str, k: int = 5) -> set[str]:
    t = norm(text)
    return {t[i:i + k] for i in range(len(t) - k + 1)}


@lru_cache(maxsize=4096)
def stored_shingles(text: str) -> frozenset[str]:
    """For our own stored messages, which every check compares against and which do not change between checks. Never for what a
    person sends: that must not stay in memory after the answer."""
    return frozenset(shingles(text))


def jaccard(a: set, b: set) -> float:
    if not a or not b:
        return 0.0
    i = len(a & b)
    return i / (len(a) + len(b) - i)


def containment(small: set, big: set) -> float:
    """How much of the shorter text appears in the longer one: forwarded snippets of a kit still match."""
    if not small or not big:
        return 0.0
    if len(small) > len(big):
        small, big = big, small
    return len(small & big) / len(small)


def cosine(a: list[float], b: list[float]) -> float:
    dot = sum(x * y for x, y in zip(a, b))
    na = sum(x * x for x in a) ** 0.5
    nb = sum(y * y for y in b) ** 0.5
    return dot / (na * nb) if na and nb else 0.0


def words(text: str) -> set[str]:
    return {w for w in norm(text).split() if len(w) > 2}


NEAR_COPY = 0.75


def _plain(text: str) -> str:
    return re.sub(r"\[[A-Z_]+(?::[^\]]*)?\]|[^\w]+", " ", text or "").lower().strip()


def is_near_copy(a: str, b: str, threshold: float = NEAR_COPY) -> bool:
    """Two messages share most of their wording. autojunk must stay off: on texts over 200 characters difflib
    otherwise drops every common character as junk and the ratio collapses, so long copies looked unrelated."""
    x, y = _plain(a), _plain(b)
    if not x or not y:
        return False
    m = difflib.SequenceMatcher(None, x, y, autojunk=False)
    return m.quick_ratio() >= threshold and m.ratio() >= threshold
