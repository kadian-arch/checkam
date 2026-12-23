"""Case store: anonymised citizen checks, analyst accounts, published alerts. SQLite by default; PostgreSQL when
CHECKAM_DATABASE_URL is set (see pgcompat.py)."""
import hashlib
import hmac
import json
import os
import re
import secrets
import sqlite3
import threading
import time
import uuid
from datetime import datetime, timedelta, timezone

from . import config, ids, kv, privacy

_lock = threading.Lock()
SCHEMA = """
CREATE TABLE IF NOT EXISTS checks (
  id TEXT PRIMARY KEY, created TEXT, masked_text TEXT, verdict TEXT, confidence REAL, language TEXT,
  numbers TEXT, links TEXT, scam_types TEXT, campaign_id TEXT, run_id TEXT, channel TEXT
);
CREATE TABLE IF NOT EXISTS analysts (
  email TEXT PRIMARY KEY, name TEXT, org TEXT, role TEXT, salt TEXT, pw_hash TEXT, created TEXT
);
CREATE TABLE IF NOT EXISTS receipts (
  id TEXT PRIMARY KEY, created TEXT, receipt TEXT
);
CREATE TABLE IF NOT EXISTS answers (
  key TEXT PRIMARY KEY, created TEXT, card TEXT, hits INTEGER DEFAULT 0
);
CREATE TABLE IF NOT EXISTS flags (
  id TEXT PRIMARY KEY, created TEXT, check_id TEXT, verdict TEXT, suggested TEXT, note TEXT, status TEXT, reviewed_by TEXT
);
CREATE TABLE IF NOT EXISTS alerts (
  id TEXT PRIMARY KEY, created TEXT, published_by TEXT, campaign_id TEXT, title TEXT, body_en TEXT,
  body_fr TEXT, body_pcm TEXT, numbers TEXT, status TEXT, run_id TEXT
);
CREATE TABLE IF NOT EXISTS settings (key TEXT PRIMARY KEY, value TEXT);
CREATE TABLE IF NOT EXISTS trial_ids (check_id TEXT PRIMARY KEY, at TEXT);
CREATE TABLE IF NOT EXISTS monthly_stats (month TEXT, scheme TEXT, verdict TEXT, n INTEGER, PRIMARY KEY (month, scheme, verdict));
CREATE TABLE IF NOT EXISTS alert_i18n (alert_id TEXT PRIMARY KEY, title_fr TEXT);
CREATE TABLE IF NOT EXISTS alert_hidden (alert_id TEXT PRIMARY KEY, reason TEXT, at TEXT, by TEXT);
CREATE TABLE IF NOT EXISTS admin_2fa (email TEXT PRIMARY KEY, secret_enc TEXT, enrolled_at TEXT, last_step INTEGER DEFAULT 0, recovery TEXT DEFAULT '[]');
CREATE TABLE IF NOT EXISTS admin_audit (id INTEGER PRIMARY KEY AUTOINCREMENT, at TEXT, who TEXT, action TEXT, detail TEXT);
CREATE TABLE IF NOT EXISTS watch (kind TEXT, code TEXT, operator TEXT, status TEXT, note TEXT, updated TEXT, updated_by TEXT, PRIMARY KEY (kind, code, operator));
CREATE TABLE IF NOT EXISTS reports_issued (id TEXT PRIMARY KEY, created TEXT, kind TEXT, subject TEXT, issued_to TEXT, sha256 TEXT, signature TEXT, issued_name TEXT, issued_org TEXT, scope TEXT, lang TEXT);
CREATE TABLE IF NOT EXISTS alert_scope (alert_id TEXT PRIMARY KEY, operators TEXT, source TEXT);
CREATE TABLE IF NOT EXISTS feedback (id TEXT PRIMARY KEY, created TEXT, kind TEXT, message TEXT, contact TEXT, page TEXT, device TEXT, image BLOB, image_type TEXT, status TEXT DEFAULT 'open', handled_by TEXT);
CREATE TABLE IF NOT EXISTS tg_alert_subs (chat_id INTEGER PRIMARY KEY, lang TEXT, created TEXT);
CREATE TABLE IF NOT EXISTS notifications (id INTEGER PRIMARY KEY AUTOINCREMENT, at TEXT, audience TEXT, text TEXT, link TEXT, read_by TEXT DEFAULT '[]', text_fr TEXT);
CREATE TABLE IF NOT EXISTS mail_prefs (email TEXT PRIMARY KEY, lang TEXT, confirmed TEXT, code_hash TEXT, expires TEXT, tries INTEGER DEFAULT 0);
CREATE TABLE IF NOT EXISTS watch_history (id INTEGER PRIMARY KEY AUTOINCREMENT, kind TEXT, code TEXT, operator TEXT, at TEXT, who TEXT, change TEXT);
CREATE TABLE IF NOT EXISTS enrol_codes (email TEXT PRIMARY KEY, code_hash TEXT, expires TEXT);
CREATE TABLE IF NOT EXISTS reset_codes (email TEXT PRIMARY KEY, code_hash TEXT, expires TEXT);
CREATE TABLE IF NOT EXISTS vault (token TEXT PRIMARY KEY, kind TEXT, sealed TEXT, created TEXT);
CREATE TABLE IF NOT EXISTS vault_refs (token TEXT, check_id TEXT, at TEXT, PRIMARY KEY (token, check_id));
CREATE TABLE IF NOT EXISTS contributions (check_id TEXT PRIMARY KEY, created TEXT, label TEXT, language TEXT);
CREATE TABLE IF NOT EXISTS contribution_texts (check_id TEXT PRIMARY KEY, masked_text TEXT, checkam_said TEXT, scheme TEXT, channel TEXT);
CREATE TABLE IF NOT EXISTS report_files (id TEXT PRIMARY KEY, created TEXT, pdf TEXT);
CREATE TABLE IF NOT EXISTS decisions (check_id TEXT PRIMARY KEY, at TEXT, verdict TEXT, masked_text TEXT, language TEXT, checkam_said TEXT, scheme TEXT, analyst TEXT);
"""


def now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def db():
    if config.DATABASE_URL:
        from . import pgcompat
        return pgcompat.Conn(config.DATABASE_URL)
    config.DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    c = _link()
    c.execute("PRAGMA journal_mode=WAL")  # reading goes on while another request writes
    c.executescript(SCHEMA)
    have = {r[1] for r in c.execute("PRAGMA table_info(alerts)")}
    for col in ("contract_id", "prev_hash", "hash", "signature"):
        if col not in have:
            c.execute(f"ALTER TABLE alerts ADD COLUMN {col} TEXT")
    have = {r[1] for r in c.execute("PRAGMA table_info(checks)")}
    for col, kind in (("operator", "TEXT"), ("amount_fcfa", "INTEGER"), ("scheme", "TEXT"), ("carriers", "TEXT"),
                      ("case_id", "TEXT"), ("case_text", "TEXT"), ("superseded_by", "TEXT"), ("test", "TEXT")):
        if col not in have:
            c.execute(f"ALTER TABLE checks ADD COLUMN {col} {kind}")
    for table, cols in (("watch", ("priority", "owner", "due")), ("reports_issued", ("issued_name", "issued_org", "scope", "lang")), ("alert_scope", ("source",)), ("notifications", ("text_fr",))):
        have = {r[1] for r in c.execute(f"PRAGMA table_info({table})")}
        for col in cols:
            if col not in have:
                c.execute(f"ALTER TABLE {table} ADD COLUMN {col} TEXT")
    # checks saved before the operator column existed: read it back from the stored (masked) text
    c.execute("""UPDATE checks SET operator = CASE
        WHEN lower(masked_text) LIKE '%orange%' THEN 'orange'
        WHEN lower(masked_text) LIKE '%camtel%' OR lower(masked_text) LIKE '%blue %' THEN 'camtel'
        WHEN lower(masked_text) LIKE '%mtn%' OR lower(masked_text) LIKE '%momo%' OR lower(masked_text) LIKE '%mobile money%' OR lower(masked_text) LIKE '%mobilemoney%' THEN 'mtn'
        ELSE 'other' END WHERE operator IS NULL""")
    c.execute("DROP VIEW IF EXISTS cases")  # a view fixes its columns when it is made, so it is made again after a new column
    c.execute(CASES)
    c.execute(TRIALS_BACKFILL)
    from . import reputation
    reputation.ensure_schema(c)
    c.commit()
    return c


def _link() -> sqlite3.Connection:
    c = sqlite3.connect(config.DB_PATH, check_same_thread=False, timeout=30)
    c.row_factory = sqlite3.Row
    return c


_conn = None
_opening = threading.RLock()
_mine = threading.local()


def conn() -> sqlite3.Connection:
    """The database, through a connection of this thread's own. On a shared one, two requests asking the same question at the same
    moment could get each other's row. The first connection prepares the tables; PostgreSQL's client already keeps requests apart."""
    global _conn
    if _conn is None:
        with _opening:
            if _conn is None:
                _conn = db()
    if config.DATABASE_URL:
        return _conn
    if getattr(_mine, "of", None) is not _conn:
        _mine.c, _mine.of = _link(), _conn
    return _mine.c


# One row per thing a person asked about. A follow-up (who sent it, an answer to our question) is saved as its own row with its own
# signed answer, and it takes the place of the answer it continues, so every figure counts the case once, with its latest verdict.
# A check made in test mode by the team (testers.py) is kept and answered, and counted nowhere.
CASES = "CREATE VIEW cases AS SELECT * FROM checks WHERE superseded_by IS NULL AND test IS NULL"
# The team's own trials, kept apart for good: a contribution, an analyst decision or a reputation report outlives its check,
# so whether it came from a trial is written here and not only on the check. Every reader of real data leaves these out.
TRIALS_BACKFILL = "INSERT INTO trial_ids (check_id, at) SELECT id, created FROM checks WHERE test IS NOT NULL AND id NOT IN (SELECT check_id FROM trial_ids)"
NOT_TRIAL = "NOT IN (SELECT check_id FROM trial_ids)"
CASE_SECONDS = 24 * 3600


def case_of(follows: str, masked: str, channel: str = "text") -> dict:
    """The case a follow-up continues: {"case_id", "case_text", "follows"}, or {} when it does not really continue that check.
    The id alone is not believed, because it is in every shared link: the follow-up must repeat the message it follows."""
    r = conn().execute("SELECT id, created, masked_text, channel, case_id, case_text, superseded_by FROM checks WHERE id = ?", (follows,)).fetchone() if follows else None
    since = (datetime.now(timezone.utc) - timedelta(seconds=CASE_SECONDS)).isoformat(timespec="seconds")
    if not r or r["superseded_by"] or (r["created"] or "") < since:
        return {}
    flat = lambda s: " ".join((s or "").split())
    if flat(r["masked_text"]) not in flat(masked) and not (channel == r["channel"] == "screenshot"):
        return {}
    return {"case_id": r["case_id"] or r["id"], "case_text": r["case_text"] or r["masked_text"], "follows": r["id"]}


def save_check(row: dict) -> None:
    with _lock:
        if row.get("follows"):
            conn().execute("UPDATE checks SET superseded_by = ? WHERE id = ?", (row["id"], row["follows"]))
        conn().execute(
            "INSERT OR REPLACE INTO checks (id, created, masked_text, verdict, confidence, language, numbers, links, scam_types, campaign_id, run_id, channel, operator, amount_fcfa, scheme, carriers, case_id, case_text, test) "
            "VALUES (:id,:created,:masked_text,:verdict,:confidence,:language,:numbers,:links,:scam_types,:campaign_id,:run_id,:channel,:operator,:amount_fcfa,:scheme,:carriers,:case_id,:case_text,:test)",
            {"operator": "other", "amount_fcfa": None, "scheme": None, "case_id": None, "case_text": None, "test": None, **{k: v for k, v in row.items() if k != "follows"}, "numbers": json.dumps(row.get("numbers", [])), "links": json.dumps(row.get("links", [])),
             "scam_types": json.dumps(row.get("scam_types", [])), "carriers": json.dumps(row.get("carriers", []))})
        if row.get("test"):
            conn().execute(TRIALS_BACKFILL)
        conn().commit()


def set_check_campaign(check_id: str, campaign_id: str | None) -> None:
    with _lock:
        conn().execute("UPDATE checks SET campaign_id=? WHERE id=?", (campaign_id, check_id))
        conn().commit()


def flagged_texts(days: int, limit: int) -> list[dict]:
    """The latest checks answered scam or suspicious, one row a case, as masked text."""
    since = (datetime.now(timezone.utc) - timedelta(days=days)).isoformat(timespec="seconds")
    return [dict(r) for r in conn().execute(
        "SELECT id, created, verdict, masked_text, campaign_id, language FROM cases WHERE verdict IN ('scam', 'suspicious') AND created >= ? "
        "AND length(masked_text) >= 30 ORDER BY created DESC LIMIT ?", (since, limit)).fetchall()]


def checks_with_number(code: str, exclude: str | None = None) -> list[dict]:
    rows = conn().execute("SELECT id, created, verdict, masked_text FROM cases WHERE numbers LIKE ? AND coalesce(case_id, id) != ?",
                          (f'%"{code}"%', exclude or "")).fetchall()
    return [dict(r) for r in rows]


def in_scope(row: dict | None, operator: str) -> bool:
    """May an account limited to this operator see this check? Yes when the message names the operator, or a number in it sits in
    the operator's number range. An account with no operator limit sees every check."""
    if not operator:
        return True
    if not row:
        return False
    if (row.get("operator") or "other") == operator:
        return True
    try:
        return operator in json.loads(row.get("carriers") or "[]")
    except (TypeError, ValueError):
        return False


def _scope_sql(operator: str, where_word: str = "WHERE") -> tuple[str, tuple]:
    if operator not in OPERATORS:
        return "", ()
    return f"{where_word} (operator = ? OR carriers LIKE ?)", (operator, f'%"{operator}"%')


def checks_in_scope(operator: str = "", limit: int = 100, before: str = "", trials: bool = False) -> list[dict]:
    """Recent checks, newest first, only those of one operator when an operator account asks. `before` pages back in time:
    it returns the checks made before that moment, so the whole store can be read a page at a time. The team's trials are
    listed only when `trials` is set, which only the administrator's view does. An answer replaced by a later one in the same
    conversation is not listed: the list shows the checks the figures count, one row a conversation, the latest answer."""
    sql, args = _scope_sql(operator)
    sql = f"{sql} {'AND' if sql else 'WHERE'} superseded_by IS NULL"
    if not trials:
        sql = f"{sql} AND test IS NULL"
    if before:
        sql, args = f"{sql} {'AND' if sql else 'WHERE'} created < ?", (*args, before)
    rows = conn().execute(f"SELECT * FROM checks {sql} ORDER BY created DESC LIMIT ?", (*args, limit)).fetchall()
    return [{**dict(r), "numbers": _list(r["numbers"]), "links": _list(r["links"]), "scam_types": _list(r["scam_types"])} for r in rows]


def checks_with_link(host: str, exclude: str | None = None) -> list[dict]:
    """Earlier checks that carried this link, newest data first, so a campaign can be dated and followed."""
    rows = conn().execute("SELECT id, created, verdict, masked_text FROM cases WHERE links LIKE ? AND coalesce(case_id, id) != ?", (f'%"{host}"%', exclude or "")).fetchall()
    return [dict(r) for r in rows]


def _list(raw) -> list:
    """A stored list column; a row written without one reads as an empty list."""
    return json.loads(raw) if raw else []


def recent_checks(limit: int = 50, trials: bool = False) -> list[dict]:
    """Recent real checks, follow-ups included; the team's trials are never part of a campaign or a dossier. Only the
    operator's own marking tool asks for them too."""
    rows = conn().execute(f"SELECT * FROM checks {'' if trials else 'WHERE test IS NULL '}ORDER BY created DESC LIMIT ?", (limit,)).fetchall()
    return [{**dict(r), "numbers": _list(r["numbers"]), "links": _list(r["links"]),
             "scam_types": _list(r["scam_types"])} for r in rows]


OPERATORS = ("mtn", "orange", "nexttel", "camtel", "other")


def day_before(days: int, until: str = "") -> str:
    """The date that many days before a date (today by default), as stored in the records."""
    last = datetime.fromisoformat(until[:10]) if until else datetime.now(timezone.utc)
    return (last - timedelta(days=days)).strftime("%Y-%m-%d")


def analytics(days: int = 14, operator: str = "", since: str = "", until: str = "") -> dict:
    """Desk figures, for one operator or all. Every number is counted from stored checks; nothing is estimated.
    since and until (dates, the second not included) limit every figure to that period; without them the figures cover everything."""
    c = conn()
    where, args = _scope_sql(operator)
    for word, day in ((">=", since), ("<", until)):
        if day:
            where, args = f"{where} {'AND' if where else 'WHERE'} created {word} ?", (*args, day)
    period = " AND ".join(x for x in ("created >= ?" if since else "", "created < ?" if until else "") if x)
    by_day = [dict(r) for r in c.execute(
        f"SELECT substr(created,1,10) AS day, verdict, count(*) AS n FROM cases {where} GROUP BY day, verdict ORDER BY day DESC LIMIT ?", (*args, days * 4))]
    by_operator = {r[0] or "other": {"checks": r[1], "flagged": r[2]} for r in c.execute(
        f"SELECT operator, count(*), sum(CASE WHEN verdict IN ('scam','suspicious') THEN 1 ELSE 0 END) FROM cases {'WHERE ' + period if period else ''} GROUP BY operator",
        tuple(d for d in (since, until) if d))}
    if operator in OPERATORS:
        # the others' totals are not this account's to see: its own figure counts every check in its scope
        n_all = c.execute(f"SELECT count(*), sum(CASE WHEN verdict IN ('scam','suspicious') THEN 1 ELSE 0 END) FROM cases {where}", args).fetchone()
        by_operator = {operator: {"checks": n_all[0] or 0, "flagged": n_all[1] or 0}}
    kept = c.execute(f"SELECT coalesce(sum(amount_fcfa), 0) FROM cases {where} {'AND' if where else 'WHERE'} verdict IN ('scam','suspicious')", args).fetchone()[0]
    flagged = [{k: r[k] for k in ("id", "created", "verdict", "confidence", "operator", "amount_fcfa", "masked_text", "scheme")} for r in c.execute(
        f"SELECT * FROM cases {where} {'AND' if where else 'WHERE'} verdict IN ('scam','suspicious') ORDER BY created DESC LIMIT 8", args)]
    numbers: dict[str, int] = {}
    types: dict[str, int] = {}
    channels: dict[str, int] = {}
    links: dict[str, int] = {}
    schemes: dict[str, int] = {}  # what each message itself says, one per message; scam_types come from similar old reports
    unclassified = 0  # flagged messages no scheme was named for: counted, so the kinds always add up to the flagged total
    for r in c.execute(f"SELECT numbers, links, scam_types, scheme, channel, verdict FROM cases {where}", args):
        if r["verdict"] in ("scam", "suspicious"):
            if r["scheme"]:
                schemes[r["scheme"]] = schemes.get(r["scheme"], 0) + 1
            else:
                unclassified += 1
            for h in set(json.loads(r["links"] or "[]")):
                links[h] = links.get(h, 0) + 1
            for n in json.loads(r["numbers"] or "[]"):
                numbers[n] = numbers.get(n, 0) + 1
            for t in json.loads(r["scam_types"] or "[]"):
                types[t] = types.get(t, 0) + 1
        channels[r["channel"] or "text"] = channels.get(r["channel"] or "text", 0) + 1
    top = lambda d, k=8: sorted(({"key": a, "n": b} for a, b in d.items()), key=lambda x: -x["n"])[:k]
    total = c.execute(f"SELECT count(*) FROM cases {where}", args).fetchone()[0]
    by = {r[0]: r[1] for r in c.execute(f"SELECT verdict, count(*) FROM cases {where} GROUP BY verdict", args)}
    return {"by_day": by_day, "top_numbers": top(numbers), "top_types": top(types), "top_links": top(links), "top_schemes": top(schemes), "channels": channels, "by_operator": by_operator,
            "kept_fcfa": int(kept or 0), "flagged": flagged, "operator": operator if operator in OPERATORS else "",
            "alerts": visible_alert_count(operator), "total": total, "by_verdict": by, "unclassified": unclassified}


def visible_alert_count(operator: str = "") -> int:
    """Published alerts that are still showing: a retracted alert is not counted. An operator counts only the alerts that touch it."""
    n = 0
    hidden = {r[0] for r in conn().execute("SELECT alert_id FROM alert_hidden")}
    for r in conn().execute("SELECT id FROM alerts WHERE status='published'"):
        if r[0] in hidden:
            continue
        if operator and operator not in alert_scope(r[0]):
            continue
        n += 1
    return n


def alert_scope_set(alert_id: str, operators: list[str], source: str = "") -> None:
    """Which operators an alert concerns and who issued it. It sits beside the signed record, which it does not change. Empty means national."""
    ops = [o for o in operators if o in OPERATORS]
    with _lock:
        conn().execute("INSERT OR REPLACE INTO alert_scope (alert_id, operators, source) VALUES (?,?,?)", (alert_id, json.dumps(ops), source[:80]))
        conn().commit()


def alert_source(alert_id: str) -> str:
    r = conn().execute("SELECT source FROM alert_scope WHERE alert_id = ?", (alert_id,)).fetchone()
    return (r[0] if r else "") or ""


# ---------- notifications: who needs to know that something happened ----------
def notify(audience: str, text: str, link: str = "", fr: str = "") -> None:
    """audience is "desk" (administrator, analysts, authorities, judges), "admin", "operator:<key>" for one operator's team or
    "org:<name>" for one partner organisation. fr is the same sentence in French, when there is one."""
    with _lock:
        conn().execute("INSERT INTO notifications (at, audience, text, link, read_by, text_fr) VALUES (?,?,?,?,'[]',?)", (now(), audience, text[:300], link[:200], fr[:300]))
        conn().commit()


# ---------- email: an account gets mail only after its holder proved the address is theirs ----------
MAIL_TRIES = 5


def _mail_hash(email: str, code: str) -> str:
    return hmac.new(config.SECRET.encode(), f"mail|{email.lower()}|{code}".encode(), hashlib.sha256).hexdigest()


def mail_pref(email: str) -> dict:
    r = conn().execute("SELECT lang, confirmed FROM mail_prefs WHERE email = ?", (email.lower(),)).fetchone()
    return {"on": bool(r and r["confirmed"]), "lang": (r["lang"] if r else "") or "en"}


def mail_code_issue(email: str, lang: str, minutes: int = 15) -> str:
    """A six-digit code for this address. Only its hash is kept. Asking again replaces it, and mail stays off until the code is given back."""
    code = f"{secrets.randbelow(10 ** 6):06d}"
    exp = (datetime.now(timezone.utc) + timedelta(minutes=minutes)).isoformat(timespec="seconds")
    with _lock:
        conn().execute("INSERT OR REPLACE INTO mail_prefs (email, lang, confirmed, code_hash, expires, tries) VALUES (?,?,NULL,?,?,0)", (email.lower(), lang, _mail_hash(email, code), exp))
        conn().commit()
    return code


def mail_confirm(email: str, code: str) -> bool:
    with _lock:
        r = conn().execute("SELECT code_hash, expires, tries FROM mail_prefs WHERE email = ?", (email.lower(),)).fetchone()
        if not r or not r["code_hash"] or r["expires"] < datetime.now(timezone.utc).isoformat(timespec="seconds") or (r["tries"] or 0) >= MAIL_TRIES:
            return False
        ok = hmac.compare_digest(r["code_hash"], _mail_hash(email, code.strip()))
        if ok:
            conn().execute("UPDATE mail_prefs SET confirmed = ?, code_hash = NULL, expires = NULL, tries = 0 WHERE email = ?", (now(), email.lower()))
        else:
            conn().execute("UPDATE mail_prefs SET tries = tries + 1 WHERE email = ?", (email.lower(),))
        conn().commit()
    return ok


def mail_off(email: str) -> None:
    with _lock:
        conn().execute("DELETE FROM mail_prefs WHERE email = ?", (email.lower(),))
        conn().commit()


def mail_lang(email: str, lang: str) -> None:
    with _lock:
        conn().execute("UPDATE mail_prefs SET lang = ? WHERE email = ?", (lang, email.lower()))
        conn().commit()


def feedback_add(kind: str, message: str, contact: str, page: str, device: str, image: bytes | None, image_type: str) -> str:
    """What a tester or a user tells us about the product. The text is masked like any other; a screenshot is kept only when the person chose to send one."""
    fid = ids.new_id("FB")
    with _lock:
        conn().execute("INSERT INTO feedback (id, created, kind, message, contact, page, device, image, image_type, status) VALUES (?,?,?,?,?,?,?,?,?,'open')",
                       (fid, now(), kind, privacy.mask(message)[:1500], contact[:120], page[:80], device[:160], image, image_type))
        conn().commit()
    return fid


def feedback_list(status: str = "open", limit: int = 100) -> list[dict]:
    rows = conn().execute("SELECT id, created, kind, message, contact, page, device, image_type, status, handled_by, (image IS NOT NULL) AS has_image FROM feedback WHERE status = ? ORDER BY created DESC LIMIT ?", (status, limit)).fetchall()
    return [dict(r) | {"has_image": bool(r["has_image"])} for r in rows]


def feedback_image(fid: str) -> tuple[bytes, str] | None:
    r = conn().execute("SELECT image, image_type FROM feedback WHERE id = ?", (fid,)).fetchone()
    return (bytes(r["image"]), r["image_type"]) if r and r["image"] else None


def feedback_done(fid: str, who: str) -> bool:
    with _lock:
        n = conn().execute("UPDATE feedback SET status = 'done', handled_by = ?, image = NULL, contact = '' WHERE id = ?", (who, fid)).rowcount
        conn().commit()
    return bool(n)


def tg_sub_set(chat_id: int, lang: str) -> None:
    """A person who asked the Telegram bot to message them when a public alert goes out. Only the chat id and the language are kept."""
    with _lock:
        conn().execute("INSERT OR REPLACE INTO tg_alert_subs (chat_id, lang, created) VALUES (?,?,?)", (chat_id, lang, now()))
        conn().commit()


def tg_sub_del(chat_id: int) -> bool:
    with _lock:
        n = conn().execute("DELETE FROM tg_alert_subs WHERE chat_id = ?", (chat_id,)).rowcount
        conn().commit()
    return bool(n)


def tg_subs() -> list[dict]:
    return [dict(r) for r in conn().execute("SELECT chat_id, lang FROM tg_alert_subs").fetchall()]


def notifications_for(email: str, audiences: list[str], limit: int = 30) -> list[dict]:
    marks = ",".join("?" * len(audiences))
    rows = conn().execute(f"SELECT id, at, audience, text, text_fr, link, read_by FROM notifications WHERE audience IN ({marks}) ORDER BY id DESC LIMIT ?", (*audiences, limit)).fetchall()
    return [{"id": r["id"], "at": r["at"], "text": r["text"], "text_fr": r["text_fr"] or "", "link": r["link"], "read": email.lower() in _list(r["read_by"])} for r in rows]


def notifications_read(email: str, audiences: list[str]) -> None:
    marks = ",".join("?" * len(audiences))
    with _lock:
        for r in conn().execute(f"SELECT id, read_by FROM notifications WHERE audience IN ({marks})", tuple(audiences)).fetchall():
            seen = _list(r["read_by"])
            if email.lower() not in seen:
                conn().execute("UPDATE notifications SET read_by = ? WHERE id = ?", (json.dumps(seen + [email.lower()]), r["id"]))
        conn().commit()


def alert_scope(alert_id: str) -> list[str]:
    r = conn().execute("SELECT operators FROM alert_scope WHERE alert_id = ?", (alert_id,)).fetchone()
    return _list(r[0]) if r else []


def radar(days: int = 7) -> dict:
    """What scams are going round right now, from citizens' own checks. Counts only, nothing personal."""
    since = (datetime.now(timezone.utc) - timedelta(days=days)).isoformat(timespec="seconds")
    c = conn()
    rows = c.execute("SELECT scheme, count(*) AS n FROM cases WHERE created >= ? AND verdict IN ('scam','suspicious') AND scheme IS NOT NULL "
                     "GROUP BY scheme ORDER BY n DESC LIMIT 6", (since,)).fetchall()
    week = c.execute("SELECT count(*), sum(CASE WHEN verdict IN ('scam','suspicious') THEN 1 ELSE 0 END) FROM cases WHERE created >= ?", (since,)).fetchone()
    return {"days": days, "checks": week[0] or 0, "flagged": week[1] or 0, "top": [{"scheme": r["scheme"], "n": r["n"]} for r in rows]}


def check_stats(operator: str = "") -> dict:
    c = conn()
    if operator in OPERATORS:
        sql, args = _scope_sql(operator)
        by = {r[0]: r[1] for r in c.execute(f"SELECT verdict, count(*) FROM cases {sql} GROUP BY verdict", args)}
        return {"total": sum(by.values()), "by_verdict": by}
    total = c.execute("SELECT count(*) FROM cases").fetchone()[0]
    by = {r[0]: r[1] for r in c.execute("SELECT verdict, count(*) FROM cases GROUP BY verdict")}
    for verdict, n in c.execute("SELECT verdict, sum(n) FROM monthly_stats GROUP BY verdict"):  # checks already archived
        by[verdict] = by.get(verdict, 0) + (n or 0)
        total += n or 0
    # the same words sent again are counted once for the public number, so pasting one message many times cannot inflate it
    unique = c.execute("SELECT count(DISTINCT coalesce(case_text, masked_text)) FROM cases").fetchone()[0] + (total - c.execute("SELECT count(*) FROM cases").fetchone()[0])
    # the flagged number counts the same way, or it can exceed the number of messages checked
    archived_flagged = c.execute("SELECT sum(n) FROM monthly_stats WHERE verdict IN ('scam','suspicious')").fetchone()[0] or 0
    unique_flagged = c.execute("SELECT count(DISTINCT coalesce(case_text, masked_text)) FROM cases WHERE verdict IN ('scam','suspicious')").fetchone()[0] + archived_flagged
    return {"total": total, "unique": unique, "unique_flagged": unique_flagged, "by_verdict": by}


# ---------- analysts ----------
def _hash(password: str, salt: str) -> str:
    return hashlib.scrypt(password.encode(), salt=bytes.fromhex(salt), n=2**14, r=8, p=1).hex()


def add_analyst(email: str, password: str, name: str, org: str = "", role: str = "analyst") -> None:
    salt = os.urandom(16).hex()
    with _lock:
        conn().execute("INSERT OR REPLACE INTO analysts VALUES (?,?,?,?,?,?,?)",
                       (email.lower(), name, org, role, salt, _hash(password, salt), now()))
        conn().commit()


MIN_PASSWORD = 12


def host_account(email: str, password: str, name: str, org: str, role: str) -> str:
    """The accounts whose first password comes from the host's settings (administrator and judge). The host value is applied when the
    account is new or when that value itself changed; otherwise the account is left alone, so a password changed in Administration
    survives the next restart. Returns "off", "short", "same" or "applied"."""
    if not email:
        return "off"
    if len(password or "") < MIN_PASSWORD:
        return "short"
    mark = _hash(password, hashlib.sha256(f"{config.SECRET}|{email.lower()}".encode()).hexdigest()[:32])
    if analyst_role(email) == role and hmac.compare_digest(get_setting(f"host_account:{role}"), mark):
        return "same"
    add_analyst(email, password, name, org, role=role)
    set_setting(f"host_account:{role}", mark)
    return "applied"


def verify_analyst(email: str, password: str) -> dict | None:
    r = conn().execute("SELECT * FROM analysts WHERE email=?", (email.lower(),)).fetchone()
    if not r:
        _hash(password, "0" * 32)  # the same work as for a real account, so the time taken does not say whether the email exists
        return None
    if hmac.compare_digest(r["pw_hash"], _hash(password, r["salt"])):
        return {"email": r["email"], "name": r["name"], "org": r["org"], "role": r["role"]}
    return None


def _session_key(email: str) -> str | None:
    """What a session is tied to: the account's current password hash. Removing the account or changing its password ends its sessions."""
    r = conn().execute("SELECT pw_hash FROM analysts WHERE email=?", (email.lower(),)).fetchone()
    return r["pw_hash"][:16] if r else None


def make_token(email: str, ttl: int = 12 * 3600) -> str:
    exp = str(int(time.time()) + ttl)
    sig = hmac.new(config.SECRET.encode(), f"{email}|{exp}|{_session_key(email)}".encode(), hashlib.sha256).hexdigest()
    return f"{email}|{exp}|{sig}"


def read_token(token: str) -> str | None:
    try:
        email, exp, sig = token.split("|")
        live = int(exp) > time.time()
    except ValueError:
        return None
    key = _session_key(email)
    if key is None or not live:
        return None
    good = hmac.new(config.SECRET.encode(), f"{email}|{exp}|{key}".encode(), hashlib.sha256).hexdigest()
    return email if hmac.compare_digest(sig, good) else None


# ---------- alerts ----------
PUBLIC_ALERT_FIELDS = ("id", "created", "title", "body_en", "body_fr", "numbers", "campaign_id", "contract_id", "prev_hash", "hash", "signature")


def save_receipt(r: dict) -> None:
    with _lock:
        conn().execute("INSERT OR REPLACE INTO receipts VALUES (?,?,?)", (r["id"], r["created"], json.dumps(r)))
        conn().commit()


def get_receipt(rid: str) -> dict | None:
    r = conn().execute("SELECT receipt FROM receipts WHERE id=?", (rid,)).fetchone()
    return json.loads(r["receipt"]) if r else None


CACHE_HOURS = 6


# answers given by older rules are never served after a change: the key carries the rules' own fingerprint
_HERE = os.path.dirname(os.path.abspath(__file__))


def _fingerprint() -> str:
    """A hash of every file that shapes an answer: the code of the package and its data files (channels, weights)."""
    h = hashlib.sha256()
    for folder, suffix in ((_HERE, ".py"), (os.path.join(_HERE, "adapters"), ".py"), (os.path.join(_HERE, "data"), ".json")):
        if os.path.isdir(folder):
            for name in sorted(os.listdir(folder)):
                if name.endswith(suffix):
                    with open(os.path.join(folder, name), "rb") as fh:
                        h.update(name.encode() + fh.read())
    return h.hexdigest()[:12]


RULES = _fingerprint()


def cache_key(text: str, sender: str, language: str) -> str:
    """Same words, same sender, same language: spacing and case do not make a new message."""
    norm = " ".join(text.lower().split())
    return hashlib.sha256(f"{RULES}|{norm}|{sender.strip().lower()}|{language}".encode()).hexdigest()


def cache_get(key: str) -> dict | None:
    shared = kv.get("ans:" + key)
    if shared:
        n = kv.incr("hits:" + key, CACHE_HOURS * 3600) or 1
        return {**json.loads(shared), "cached": n}
    r = conn().execute("SELECT card, created, hits FROM answers WHERE key=?", (key,)).fetchone()
    if not r or (datetime.now(timezone.utc) - datetime.fromisoformat(r["created"])).total_seconds() > CACHE_HOURS * 3600:
        return None
    with _lock:
        conn().execute("UPDATE answers SET hits = hits + 1 WHERE key=?", (key,))
        conn().commit()
    return {**json.loads(r["card"]), "cached": r["hits"] + 1}


def cache_put(key: str, card: dict) -> None:
    kv.put("ans:" + key, json.dumps(card, ensure_ascii=False, default=str), int(CACHE_HOURS * 3600))
    with _lock:
        conn().execute("INSERT OR REPLACE INTO answers VALUES (?,?,?,0)", (key, now(), json.dumps(card, ensure_ascii=False, default=str)))
        conn().commit()


def cache_clear() -> None:
    kv.delete_prefix("ans:")
    kv.delete_prefix("hits:")
    with _lock:
        conn().execute("DELETE FROM answers")
        conn().commit()


def add_flag(check_id: str, suggested: str, note: str) -> dict | None:
    """A person says an answer looks wrong. It waits for an analyst; it never changes an answer by itself."""
    c = conn().execute("SELECT verdict FROM checks WHERE id = ?", (check_id,)).fetchone()
    if not c:
        return None
    row = {"id": ids.new_id("F"), "created": now(), "check_id": check_id, "verdict": c["verdict"], "suggested": suggested,
           "note": privacy.mask(note)[:500], "status": "open", "reviewed_by": None}
    with _lock:
        conn().execute("INSERT INTO flags VALUES (:id, :created, :check_id, :verdict, :suggested, :note, :status, :reviewed_by)", row)
        conn().commit()
    return row


def open_flags(limit: int = 50) -> list[dict]:
    rows = conn().execute(f"SELECT f.*, c.masked_text FROM flags f LEFT JOIN checks c ON c.id = f.check_id WHERE f.status = 'open' AND f.check_id {NOT_TRIAL} ORDER BY f.created DESC LIMIT ?",
                          (limit,)).fetchall()
    return [dict(r) for r in rows]


def close_flag(flag_id: str, status: str, analyst: str) -> dict | None:
    with _lock:
        conn().execute("UPDATE flags SET status = ?, reviewed_by = ? WHERE id = ? AND status = 'open'", (status, analyst, flag_id))
        conn().commit()
    r = conn().execute("SELECT f.*, c.masked_text FROM flags f LEFT JOIN checks c ON c.id = f.check_id WHERE f.id = ?", (flag_id,)).fetchone()
    return dict(r) if r else None


def add_contribution(check_id: str, label: str) -> bool:
    """A person agrees that this saved (masked) check may be used to test and improve CheckAm, and says what it really was.
    Only a check that exists can be contributed; the text is already stored without the person's number."""
    c = conn().execute("SELECT language FROM checks WHERE id = ?", (check_id,)).fetchone()
    if not c:
        return False
    with _lock:
        conn().execute("INSERT OR REPLACE INTO contributions VALUES (?,?,?,?)", (check_id, now(), label, c["language"]))
        conn().commit()
    _keep_contribution_texts()
    return True


def _keep_contribution_texts() -> None:
    """A contribution keeps its own copy of the masked text, so it outlives the check it came from (the person agreed to
    dataset use; the check itself follows the shorter keep period). Also fills in contributions made before 6 Dec 2026."""
    with _lock:
        conn().execute("INSERT INTO contribution_texts (check_id, masked_text, checkam_said, scheme, channel) "
                       "SELECT c.id, c.masked_text, c.verdict, c.scheme, c.channel FROM checks c JOIN contributions k ON k.check_id = c.id "
                       "WHERE c.id NOT IN (SELECT check_id FROM contribution_texts)")
        conn().commit()


def contributions(limit: int = 1000) -> list[dict]:
    """What people agreed to give, with the masked text and the answer CheckAm gave, for the evaluation and the open dataset."""
    _keep_contribution_texts()
    rows = conn().execute("SELECT k.check_id, k.created, k.label, k.language, t.checkam_said AS verdict, t.scheme, t.channel, t.masked_text FROM contributions k "
                          f"LEFT JOIN contribution_texts t ON t.check_id = k.check_id WHERE k.check_id {NOT_TRIAL} ORDER BY k.created DESC LIMIT ?", (limit,)).fetchall()
    return [dict(r) for r in rows]


# the input columns of api/scripts/dataset_curate.py, in that order
DATASET_FIELDS = ["date", "who", "source", "link", "text", "language", "label", "organisation_or_scam_type", "notes"]
_DATASET_LABEL = {"scam": "scam", "genuine": "genuine", "not_sure": "unsure"}


def _written_in(text: str | None, answered_in: str | None) -> str:
    """The language of the message itself. The check stores the language of the answer, which is the one the site was set to."""
    from . import textlang
    found = textlang.detect(text)
    return (answered_in or "") if found == "unknown" else found


def contribution_records() -> list[dict]:
    """Contributed checks as rows for the dataset curation step. The text is the stored masked text and nothing else. The person's
    own label is the label; CheckAm's answer and the check number go in notes, which the curation step does not publish."""
    _keep_contribution_texts()
    rows = conn().execute("SELECT k.check_id, k.created, k.label, k.language, t.checkam_said AS verdict, t.scheme, t.channel, t.masked_text FROM contributions k "
                          f"JOIN contribution_texts t ON t.check_id = k.check_id WHERE k.check_id {NOT_TRIAL} ORDER BY k.created").fetchall()
    out = []
    for r in rows:
        if not r["masked_text"]:
            continue
        note = f"check {r['check_id']}; CheckAm said {r['verdict'] or 'nothing'}" + (f"; kind {r['scheme']}" if r["scheme"] else "") + (f"; channel {r['channel']}" if r["channel"] else "")
        out.append({"date": (r["created"] or "")[:10], "who": "", "source": "checkam_contribution", "link": "", "text": r["masked_text"],
                    "language": _written_in(r["masked_text"], r["language"]), "label": _DATASET_LABEL.get(r["label"], "unsure"), "organisation_or_scam_type": "", "notes": note})
    return out


_DECISION_LABEL = {"scam": "scam", "looks_genuine": "genuine", "suspicious": "unsure"}


def record_decision(check_id: str, verdict: str, analyst: str) -> None:
    """An analyst's final word on a check, kept with its masked text so it outlives the check and reaches the next dataset
    release. A later decision on the same check replaces the earlier one."""
    c = get_check(check_id)
    if not c:
        return
    with _lock:
        conn().execute("INSERT OR REPLACE INTO decisions VALUES (?,?,?,?,?,?,?,?)",
                       (check_id, now(), verdict, c["masked_text"], c.get("language"), c.get("verdict"), c.get("scheme"), analyst))
        conn().commit()


def dataset_records() -> list[dict]:
    """Everything CheckAm gathered for the next dataset release, one row per check, in the curation step's columns.
    An analyst's decision outranks what the person who gave the check said; when the two differ, both go in notes so a
    reviewer sees the disagreement. Analysts' emails never leave: who is left empty."""
    out, seen = [], set()
    for r in conn().execute(f"SELECT * FROM decisions WHERE check_id {NOT_TRIAL} ORDER BY at").fetchall():
        k = conn().execute("SELECT label FROM contributions WHERE check_id = ?", (r["check_id"],)).fetchone()
        note = f"check {r['check_id']}; CheckAm said {r['checkam_said'] or 'nothing'}; analyst decided {r['verdict']}"
        if k:
            note += f"; the person who gave it said {k['label']}"
        if r["scheme"]:
            note += f"; kind {r['scheme']}"
        out.append({"date": (r["at"] or "")[:10], "who": "", "source": "checkam_analyst", "link": "", "text": r["masked_text"] or "",
                    "language": _written_in(r["masked_text"], r["language"]), "label": _DECISION_LABEL.get(r["verdict"], "unsure"), "organisation_or_scam_type": "", "notes": note})
        seen.add(r["check_id"])
    out += [x for x in contribution_records() if x["notes"].split(";")[0].removeprefix("check ") not in seen]
    return [x for x in out if x["text"]]


def contributions_csv(rows: list[dict] | None = None, excel_safe: bool = False) -> str:
    """The contributed checks as CSV text in DATASET_FIELDS order, with a byte order mark so Excel reads French accents. With
    excel_safe, a cell that would start a spreadsheet formula gets a leading quote (for a file a person opens, not for the pipeline)."""
    import csv
    import io
    buf = io.StringIO()
    w = csv.DictWriter(buf, fieldnames=DATASET_FIELDS, lineterminator="\r\n")
    w.writeheader()
    safe = (lambda v: ("'" + v) if v[:1] in ("=", "+", "-", "@", "\t", "\r") else v) if excel_safe else (lambda v: v)
    from .privacy import hide_identifiers
    for row in contribution_records() if rows is None else rows:
        # masked again on the way out: rows stored before a masking rule existed leave with the same protection as new ones
        row = {**row, "text": hide_identifiers(str(row["text"]))} if row.get("text") else row
        w.writerow({k: safe(str(v)) for k, v in row.items()})
    return "﻿" + buf.getvalue()


def get_check(check_id: str) -> dict | None:
    r = conn().execute("SELECT * FROM checks WHERE id = ?", (check_id,)).fetchone()
    return dict(r) if r else None


def publish_alert(row: dict) -> dict:
    from . import ledger
    cache_clear()  # a new alert is new evidence: earlier answers are worked out again
    with _lock:
        last = conn().execute("SELECT hash FROM alerts WHERE status='published' AND hash IS NOT NULL ORDER BY rowid DESC LIMIT 1").fetchone()
        row = {"id": ids.new_id("AL"), "created": now(), "status": "published", "body_pcm": "", **row}
        row["numbers"] = list(row.get("numbers") or [])
        row = ledger.seal(row, last["hash"] if last else None)
        conn().execute("INSERT INTO alerts (id, created, published_by, campaign_id, title, body_en, body_fr, body_pcm, numbers, status, run_id, contract_id, prev_hash, hash, signature) "
                       "VALUES (:id,:created,:published_by,:campaign_id,:title,:body_en,:body_fr,:body_pcm,:numbers,:status,:run_id,:contract_id,:prev_hash,:hash,:signature)",
                       {**row, "numbers": json.dumps(row["numbers"])})
        conn().commit()
    return row


def alerts(limit: int = 50, oldest_first: bool = False, display: bool = False) -> list[dict]:
    """Public view: never includes who published (analyst emails stay private). display=True is the home-page list:
    retracted alerts and alerts older than the display window are left out. The signed log (display=False) keeps all."""
    order = "ASC" if oldest_first else "DESC"
    rows = conn().execute(f"SELECT * FROM alerts WHERE status='published' ORDER BY rowid {order}" + ("" if display else " LIMIT ?"),
                          () if display else (limit,)).fetchall()
    hidden = {r[0] for r in conn().execute("SELECT alert_id FROM alert_hidden")}
    fr = {r[0]: r[1] for r in conn().execute("SELECT alert_id, title_fr FROM alert_i18n")}
    cut = (datetime.now(timezone.utc) - timedelta(days=settings()["alert_show_days"])).isoformat(timespec="seconds") if display else ""
    out = []
    for r in rows:
        if display and (r["id"] in hidden or r["created"] < cut):
            continue
        item = {k: (json.loads(r[k]) if k == "numbers" else r[k]) for k in PUBLIC_ALERT_FIELDS}
        item["title_fr"] = fr.get(r["id"]) or ""
        out.append(item)
    return out[:limit]


def set_title_fr(alert_id: str, title_fr: str) -> None:
    """The French title sits beside the signed record, not inside it: the signature covers the English title, and
    adding a field to old signed alerts would break their proof."""
    with _lock:
        conn().execute("INSERT OR REPLACE INTO alert_i18n VALUES (?,?)", (alert_id, title_fr[:200]))
        conn().commit()


def alerts_missing_title_fr() -> list[dict]:
    rows = conn().execute("SELECT a.id, a.title FROM alerts a LEFT JOIN alert_i18n i ON i.alert_id = a.id "
                          "WHERE a.status='published' AND (i.title_fr IS NULL OR i.title_fr = '')").fetchall()
    return [dict(r) for r in rows]


def retract_alert(alert_id: str, reason: str, who: str) -> bool:
    """Take an alert off the public page. The signed record stays in the log, so the chain still verifies."""
    if not conn().execute("SELECT 1 FROM alerts WHERE id=?", (alert_id,)).fetchone():
        return False
    with _lock:
        conn().execute("INSERT OR REPLACE INTO alert_hidden VALUES (?,?,?,?)", (alert_id, reason[:300], now(), who))
        conn().commit()
    return True


def restore_alert(alert_id: str) -> bool:
    with _lock:
        n = conn().execute("DELETE FROM alert_hidden WHERE alert_id=?", (alert_id,)).rowcount
        conn().commit()
    return n > 0


def all_alerts_for_admin() -> list[dict]:
    hidden = {r[0]: r[1] for r in conn().execute("SELECT alert_id, reason FROM alert_hidden")}
    out = []
    for a in alerts(10_000):
        out.append({"id": a["id"], "created": a["created"], "title": a["title"], "title_fr": a["title_fr"], "hidden": a["id"] in hidden, "reason": hidden.get(a["id"], "")})
    return out


# ---------- retention and administration ----------
DEFAULTS = {"check_keep_days": 730, "archive_keep_days": 2190, "answer_keep_days": 30, "alert_show_days": 90}
BOUNDS = {"check_keep_days": (30, 3650), "archive_keep_days": (0, 10950), "answer_keep_days": (1, 365), "alert_show_days": (7, 3650)}


def settings() -> dict:
    rows = {r[0]: r[1] for r in conn().execute("SELECT key, value FROM settings")}
    out = dict(DEFAULTS)
    for k in DEFAULTS:
        if k in rows:
            try:
                out[k] = int(rows[k])
            except ValueError:
                pass
    return out


def set_setting(key: str, value: str) -> None:
    with _lock:
        conn().execute("INSERT OR REPLACE INTO settings VALUES (?,?)", (key, value))
        conn().commit()


def get_setting(key: str, default: str = "") -> str:
    r = conn().execute("SELECT value FROM settings WHERE key=?", (key,)).fetchone()
    return r[0] if r else default


def update_settings(changes: dict) -> dict:
    for k, v in changes.items():
        if k not in DEFAULTS:
            raise ValueError(f"unknown setting {k}")
        lo, hi = BOUNDS[k]
        if not isinstance(v, int) or isinstance(v, bool) or not lo <= v <= hi:
            raise ValueError(f"{k} must be a whole number from {lo} to {hi}")
    for k, v in changes.items():
        set_setting(k, str(v))
    return settings()


def old_checks(cutoff: str) -> list[dict]:
    return [dict(r) for r in conn().execute("SELECT * FROM checks WHERE created < ? ORDER BY created", (cutoff,)).fetchall()]


def add_monthly(rows: list[dict]) -> None:
    """Anonymous counts by month, kind of scam and verdict: kept for good, so totals and trends survive the archive."""
    with _lock:
        for r in rows:
            if r.get("superseded_by") or r.get("test"):
                continue  # its follow-up is the one that counts; a test counts nowhere
            conn().execute("INSERT INTO monthly_stats VALUES (?,?,?,1) ON CONFLICT(month, scheme, verdict) DO UPDATE SET n = monthly_stats.n + 1",
                           ((r.get("created") or "")[:7], r.get("scheme") or "unknown", r.get("verdict") or "unknown"))
        conn().commit()


def checks_between(start: str, end: str) -> list[dict]:
    return [dict(r) for r in conn().execute("SELECT * FROM checks WHERE created >= ? AND created <= ? ORDER BY created DESC", (start, end + "\uffff")).fetchall()]


def mark_tests(check_ids: list[str], test: bool) -> int:
    """Leave these checks out of every figure, or count them again. A follow-up and what it continues are one case, so they go together.
    The lasting record in trial_ids follows, so what hangs off the check (contributions, decisions, reputation reports) follows too."""
    done = 0
    with _lock:
        for cid in check_ids:
            r = conn().execute("SELECT case_id FROM checks WHERE id = ?", (cid,)).fetchone()
            if r:
                case = r["case_id"] or cid
                done += conn().execute("UPDATE checks SET test = ? WHERE id = ? OR id = ? OR case_id = ?", ("1" if test else None, cid, case, case)).rowcount
                if not test:
                    conn().execute("DELETE FROM trial_ids WHERE check_id IN (SELECT id FROM checks WHERE id = ? OR id = ? OR case_id = ?)", (cid, case, case))
        if test:
            conn().execute(TRIALS_BACKFILL)
        conn().commit()
    return done


def is_trial(check_id: str) -> bool:
    return conn().execute("SELECT 1 FROM trial_ids WHERE check_id = ?", (check_id,)).fetchone() is not None


def case_rows(check_id: str) -> list[dict]:
    """Every saved check of the case this check belongs to: the first message and its follow-ups."""
    r = conn().execute("SELECT case_id FROM checks WHERE id = ?", (check_id,)).fetchone()
    if not r:
        return []
    case = r["case_id"] or check_id
    return [dict(x) for x in conn().execute("SELECT * FROM checks WHERE id = ? OR id = ? OR case_id = ? ORDER BY created", (check_id, case, case)).fetchall()]


def cases_by_id(ids: list[str]) -> list[dict]:
    """The counted checks behind these case ids (a follow-up answers for its case), as a campaign names its members."""
    if not ids:
        return []
    marks = ",".join("?" * len(ids))
    rows = conn().execute(f"SELECT * FROM cases WHERE coalesce(case_id, id) IN ({marks}) ORDER BY created DESC", tuple(ids)).fetchall()
    return [{**dict(r), "numbers": _list(r["numbers"]), "links": _list(r["links"]), "scam_types": _list(r["scam_types"])} for r in rows]


def trial_ids() -> list[str]:
    """Checks and cases the team left out as its own trials, as the campaign graph knows them."""
    out: set[str] = {r["check_id"] for r in conn().execute("SELECT check_id FROM trial_ids").fetchall()}
    for r in conn().execute("SELECT case_id FROM checks WHERE test IS NOT NULL AND case_id IS NOT NULL").fetchall():
        out.add(r["case_id"])
    return sorted(out)


def delete_check(check_id: str) -> dict:
    """Remove one saved check and what hangs off it (its signed-answer record, review flags). Answers are cached by
    message, not by check, so the cache is cleared too."""
    with _lock:
        conn().execute("UPDATE checks SET superseded_by = NULL WHERE superseded_by = ?", (check_id,))  # the answer before it counts again
        out = {
            "checks": conn().execute("DELETE FROM checks WHERE id = ?", (check_id,)).rowcount,
            "receipts": conn().execute("DELETE FROM receipts WHERE id = ?", (check_id,)).rowcount,
            "flags": conn().execute("DELETE FROM flags WHERE check_id = ?", (check_id,)).rowcount,
            "contributions": conn().execute("DELETE FROM contributions WHERE check_id = ?", (check_id,)).rowcount,
            "contribution_texts": conn().execute("DELETE FROM contribution_texts WHERE check_id = ?", (check_id,)).rowcount,
            "decisions": conn().execute("DELETE FROM decisions WHERE check_id = ?", (check_id,)).rowcount,
            "trial": conn().execute("DELETE FROM trial_ids WHERE check_id = ?", (check_id,)).rowcount,
            "vault_refs": conn().execute("DELETE FROM vault_refs WHERE check_id = ?", (check_id,)).rowcount,
        }
        out["vault"] = conn().execute("DELETE FROM vault WHERE token NOT IN (SELECT token FROM vault_refs)").rowcount
        conn().commit()
    cache_clear()
    return out


def admin_log(who: str, action: str, detail: str = "") -> None:
    with _lock:
        conn().execute("INSERT INTO admin_audit (at, who, action, detail) VALUES (?,?,?,?)", (now(), who, action, detail[:500]))
        conn().commit()


def admin_audit(limit: int = 50) -> list[dict]:
    return [dict(r) for r in conn().execute("SELECT at, who, action, detail FROM admin_audit ORDER BY id DESC LIMIT ?", (limit,)).fetchall()]


def report_add(row: dict) -> None:
    with _lock:
        conn().execute("INSERT INTO reports_issued (id, created, kind, subject, issued_to, sha256, signature, issued_name, issued_org, scope, lang) "
                       "VALUES (:id,:created,:kind,:subject,:issued_to,:sha256,:signature,:issued_name,:issued_org,:scope,:lang)",
                       {"issued_name": "", "issued_org": "", "scope": "", "lang": "", **row})
        conn().commit()


_REPORT_COLS = "r.id, r.created, r.kind, r.subject, r.issued_to, r.issued_name, r.issued_org, r.scope, r.lang, r.sha256, (f.id IS NOT NULL) AS has_copy"


def reports_list(org: str | None = None, limit: int = 100) -> list[dict]:
    """Reports that were issued. None lists every one (the desk); an organisation's name lists only those it made.
    Each row says whether a copy of the PDF was kept (reports issued before copies were kept have none)."""
    base = f"SELECT {_REPORT_COLS} FROM reports_issued r LEFT JOIN report_files f ON f.id = r.id"
    if org is not None:
        rows = conn().execute(base + " WHERE lower(trim(r.issued_org)) = ? AND ? <> '' ORDER BY r.created DESC LIMIT ?", (org.lower(), org, limit)).fetchall()
    else:
        rows = conn().execute(base + " ORDER BY r.created DESC LIMIT ?", (limit,)).fetchall()
    return [{**dict(r), "has_copy": bool(r["has_copy"])} for r in rows]


def report_file_add(report_id: str, pdf: bytes) -> None:
    """Keep the exact PDF that was handed out, so it can be opened again. Stored as base64 text so SQLite and PostgreSQL agree."""
    import base64
    with _lock:
        conn().execute("INSERT OR REPLACE INTO report_files VALUES (?,?,?)", (report_id, now(), base64.b64encode(pdf).decode("ascii")))
        conn().commit()


def report_file(report_id: str) -> bytes | None:
    import base64
    r = conn().execute("SELECT pdf FROM report_files WHERE id = ?", (report_id,)).fetchone()
    return base64.b64decode(r["pdf"]) if r and r["pdf"] else None


def report_get(report_id: str) -> dict | None:
    r = conn().execute("SELECT * FROM reports_issued WHERE id = ?", (report_id,)).fetchone()
    return dict(r) if r else None


WATCH_STATUS = ("new", "investigating", "blocked", "cleared")


def analyst_operator(email: str) -> str:
    """The operator an account is limited to, or "" for an account that sees everything. An operator account is an account with the
    operator role whose organisation is one of the operators."""
    r = conn().execute("SELECT role, org FROM analysts WHERE email=?", (email.lower(),)).fetchone()
    if r and r["role"] == "operator":
        from .access import operator_of
        return operator_of(r["org"] or "")
    return ""


WATCH_PRIORITY = ("low", "normal", "high", "urgent")


def watch_set(kind: str, code: str, operator: str, status: str, note: str, who: str, priority: str = "normal", owner: str = "", due: str = "") -> dict:
    """The case file for one number or link: its status, priority, owner and review date, and what the fraud team wrote.
    Every change is added to the file's history with who made it."""
    if status not in WATCH_STATUS or priority not in WATCH_PRIORITY:
        raise ValueError("unknown status")
    from . import privacy
    op = operator or "all"
    old = conn().execute("SELECT status, priority, owner, due, note FROM watch WHERE kind=? AND code=? AND operator=?", (kind, code, op)).fetchone()
    row = {"kind": kind, "code": code, "operator": op, "status": status, "note": privacy.mask(note)[:500], "updated": now(), "updated_by": who,
           "priority": priority, "owner": owner[:80], "due": due[:10]}
    changes = ["opened as " + status] if not old else [f"{f} changed from {old[f] or 'none'} to {row[f] or 'none'}" for f in ("status", "priority", "owner", "due") if (old[f] or "") != (row[f] or "")]
    if old and (old["note"] or "") != row["note"]:
        changes.append("note edited")
    with _lock:
        conn().execute("INSERT OR REPLACE INTO watch (kind, code, operator, status, note, updated, updated_by, priority, owner, due) "
                       "VALUES (:kind,:code,:operator,:status,:note,:updated,:updated_by,:priority,:owner,:due)", row)
        for ch in changes:
            conn().execute("INSERT INTO watch_history (kind, code, operator, at, who, change) VALUES (?,?,?,?,?,?)", (kind, code, op, row["updated"], who, ch))
        conn().commit()
    return row


def watch_history(kind: str, code: str, operator: str, limit: int = 30) -> list[dict]:
    rows = conn().execute("SELECT at, who, change FROM watch_history WHERE kind=? AND code=? AND operator=? ORDER BY id DESC LIMIT ?", (kind, code, operator or "all", limit)).fetchall()
    return [dict(r) for r in rows]


def watch_list(operator: str = "") -> list[dict]:
    """Every case file, for one operator (and the shared ones) or for all of them."""
    if operator:
        rows = conn().execute("SELECT * FROM watch WHERE operator IN (?, 'all') ORDER BY updated DESC", (operator,)).fetchall()
    else:
        rows = conn().execute("SELECT * FROM watch ORDER BY updated DESC").fetchall()
    return [dict(r) for r in rows]


def analyst_role(email: str) -> str:
    r = conn().execute("SELECT role FROM analysts WHERE email=?", (email.lower(),)).fetchone()
    return (r["role"] if r else "") or ""


def counts() -> dict:
    c = conn()
    one = lambda sql: c.execute(sql).fetchone()[0]
    return {"checks": one("SELECT count(*) FROM checks"), "receipts": one("SELECT count(*) FROM receipts"), "answers_cached": one("SELECT count(*) FROM answers"),
            "flags_open": one(f"SELECT count(*) FROM flags WHERE status='open' AND check_id {NOT_TRIAL}"), "alerts": one("SELECT count(*) FROM alerts WHERE status='published'"),
            "alerts_hidden": one("SELECT count(*) FROM alert_hidden"), "archived_checks": one("SELECT coalesce(sum(n),0) FROM monthly_stats"),
            "analysts": one("SELECT count(*) FROM analysts"), "contributions": one(f"SELECT count(*) FROM contributions WHERE check_id {NOT_TRIAL}")}


def purge_old() -> dict:
    """Delete what has outlived its use, using the retention settings. Open review flags are kept until an analyst has read them."""
    cfg = settings()
    cut = lambda days: (datetime.now(timezone.utc) - timedelta(days=days)).isoformat(timespec="seconds")
    old, stale = cut(cfg["check_keep_days"]), cut(cfg["answer_keep_days"])
    out = {}
    with _lock:
        for name, sql, arg in (
            ("checks", "DELETE FROM checks WHERE created < ?", old),
            ("receipts", "DELETE FROM receipts WHERE created < ?", old),
            ("flags", "DELETE FROM flags WHERE created < ? AND status != 'open'", old),
            ("answers", "DELETE FROM answers WHERE created < ?", stale),
        ):
            out[name] = conn().execute(sql, (arg,)).rowcount
        # sealed details go with the last flagged, counted check that names them
        conn().execute("DELETE FROM vault_refs WHERE check_id NOT IN (SELECT id FROM checks WHERE test IS NULL)")
        out["vault"] = conn().execute("DELETE FROM vault WHERE token NOT IN (SELECT token FROM vault_refs)").rowcount
        conn().commit()
    return out


def purge_preview() -> dict:
    cfg = settings()
    cut = lambda days: (datetime.now(timezone.utc) - timedelta(days=days)).isoformat(timespec="seconds")
    old, stale = cut(cfg["check_keep_days"]), cut(cfg["answer_keep_days"])
    q = lambda sql, arg: conn().execute(sql, (arg,)).fetchone()[0]
    return {"checks": q("SELECT count(*) FROM checks WHERE created < ?", old), "receipts": q("SELECT count(*) FROM receipts WHERE created < ?", old),
            "flags": q("SELECT count(*) FROM flags WHERE created < ? AND status != 'open'", old), "answers": q("SELECT count(*) FROM answers WHERE created < ?", stale),
            "vault": q("SELECT count(*) FROM vault WHERE token NOT IN (SELECT r.token FROM vault_refs r JOIN checks c ON c.id = r.check_id "
                       "WHERE c.test IS NULL AND c.created >= ?)", old)}


def list_analysts() -> list[dict]:
    return [dict(r) for r in conn().execute("SELECT email, name, org, role, created FROM analysts ORDER BY created").fetchall()]


def delete_analyst(email: str) -> bool:
    with _lock:
        n = conn().execute("DELETE FROM analysts WHERE email = ?", (email.lower(),)).rowcount
        conn().execute("DELETE FROM admin_2fa WHERE email = ?", (email.lower(),))  # a phone enrolled by the old account must not open a new one
        conn().execute("DELETE FROM mail_prefs WHERE email = ?", (email.lower(),))
        conn().commit()
    return n > 0


def flags_for_check(check_id: str) -> list[dict]:
    return [dict(r) for r in conn().execute("SELECT id, created, verdict, suggested, note, status, reviewed_by FROM flags WHERE check_id = ? ORDER BY created DESC", (check_id,)).fetchall()]


def check_detail(check_id: str) -> dict | None:
    r = conn().execute("SELECT * FROM checks WHERE id = ?", (check_id,)).fetchone()
    if not r:
        return None
    d = dict(r)
    for k in ("numbers", "links", "scam_types"):
        try:
            d[k] = json.loads(d.get(k) or "[]")
        except ValueError:
            d[k] = []
    return d


def update_analyst(email: str, name: str | None, org: str | None, password: str | None) -> bool:
    """Change an account's name, organisation or password. The role never changes here."""
    r = conn().execute("SELECT * FROM analysts WHERE email = ?", (email.lower(),)).fetchone()
    if not r:
        return False
    salt, pw_hash = r["salt"], r["pw_hash"]
    if password:
        salt = os.urandom(16).hex()
        pw_hash = _hash(password, salt)
    with _lock:
        conn().execute("UPDATE analysts SET name = ?, org = ?, salt = ?, pw_hash = ? WHERE email = ?",
                       (name if name is not None else r["name"], org if org is not None else r["org"], salt, pw_hash, email.lower()))
        conn().commit()
    return True


# ---------- two-step sign-in (the administrator) ----------
def twofa_get(email: str) -> dict | None:
    r = conn().execute("SELECT * FROM admin_2fa WHERE email = ?", (email.lower(),)).fetchone()
    return dict(r) if r else None


def twofa_start(email: str, secret_enc: str) -> None:
    """A pending secret, replaced each time set-up is shown again, until a first code proves the phone has it."""
    with _lock:
        conn().execute("INSERT OR REPLACE INTO admin_2fa (email, secret_enc, enrolled_at, last_step, recovery) VALUES (?,?,NULL,0,'[]')", (email.lower(), secret_enc))
        conn().commit()


def twofa_enroll(email: str, step: int, recovery_hashes: list[str]) -> None:
    with _lock:
        conn().execute("UPDATE admin_2fa SET enrolled_at = ?, last_step = ?, recovery = ? WHERE email = ?", (now(), step, json.dumps(recovery_hashes), email.lower()))
        conn().commit()


def twofa_step(email: str, step: int) -> None:
    with _lock:
        conn().execute("UPDATE admin_2fa SET last_step = ? WHERE email = ?", (step, email.lower()))
        conn().commit()


def twofa_use_recovery(email: str, code_hash: str) -> bool:
    """A recovery code works once."""
    with _lock:
        r = conn().execute("SELECT recovery FROM admin_2fa WHERE email = ?", (email.lower(),)).fetchone()
        codes = json.loads(r["recovery"]) if r else []
        if code_hash not in codes:
            return False
        codes.remove(code_hash)
        conn().execute("UPDATE admin_2fa SET recovery = ? WHERE email = ?", (json.dumps(codes), email.lower()))
        conn().commit()
    return True


def enrol_issue(email: str, hours: int = 72) -> str:
    """A one-time code the administrator hands over so that only the intended person can set up the account's authenticator."""
    code = "-".join(secrets.token_hex(2) for _ in range(3))
    exp = (datetime.now(timezone.utc) + timedelta(hours=hours)).isoformat(timespec="seconds")
    with _lock:
        conn().execute("INSERT OR REPLACE INTO enrol_codes VALUES (?,?,?)", (email.lower(), hashlib.sha256(code.encode()).hexdigest(), exp))
        conn().commit()
    return code


def reset_issue(email: str, hours: int = 24) -> str:
    """A one-time code for a forgotten password. The administrator hands it over by a channel other than email, it lasts one day, and it is
    useless on its own: the person must also give a current code from their authenticator app."""
    code = "-".join(secrets.token_hex(2) for _ in range(4))
    exp = (datetime.now(timezone.utc) + timedelta(hours=hours)).isoformat(timespec="seconds")
    with _lock:
        conn().execute("INSERT OR REPLACE INTO reset_codes VALUES (?,?,?)", (email.lower(), hashlib.sha256(code.encode()).hexdigest(), exp))
        conn().commit()
    return code


def reset_ok(email: str, code: str) -> bool:
    r = conn().execute("SELECT code_hash, expires FROM reset_codes WHERE email = ?", (email.lower(),)).fetchone()
    if not r or r["expires"] < now():
        return False
    return hmac.compare_digest(r["code_hash"], hashlib.sha256(code.strip().lower().encode()).hexdigest())


def reset_clear(email: str) -> None:
    with _lock:
        conn().execute("DELETE FROM reset_codes WHERE email = ?", (email.lower(),))
        conn().commit()


def enrol_pending(email: str) -> bool:
    r = conn().execute("SELECT expires FROM enrol_codes WHERE email = ?", (email.lower(),)).fetchone()
    return bool(r)


def enrol_ok(email: str, code: str) -> bool:
    r = conn().execute("SELECT code_hash, expires FROM enrol_codes WHERE email = ?", (email.lower(),)).fetchone()
    if not r or r["expires"] < now():
        return False
    return hmac.compare_digest(r["code_hash"], hashlib.sha256(code.strip().lower().encode()).hexdigest())


def enrol_clear(email: str) -> None:
    with _lock:
        conn().execute("DELETE FROM enrol_codes WHERE email = ?", (email.lower(),))
        conn().commit()


# ---------- the vault: what masking hid, kept sealed so that an administrator can recover it for a stated reason ----------
# Each sealed value is tied to the flagged, counted checks that name it (vault_refs) and lives exactly as long as they do:
# when the last of them passes its retention time, is deleted or turns out to be a team trial, the value is deleted at the
# next cleanup. A number still showing up in new scams stays, because each new check renews it.
FLAGGED = ("scam", "suspicious")


def vault_put(kind: str, token: str, original: str, check_id: str = "") -> None:
    from . import totp
    with _lock:
        conn().execute("INSERT INTO vault VALUES (?,?,?,?) ON CONFLICT (token) DO NOTHING", (token, kind, totp.seal(original), now()))
        if check_id:
            conn().execute("INSERT INTO vault_refs VALUES (?,?,?) ON CONFLICT (token, check_id) DO NOTHING", (token, check_id, now()))
        conn().commit()


def sealer(check_id: str, verdict: str, test: bool):
    """What masking may seal for this check: details from a flagged, real check only. Others are masked and kept nowhere."""
    if test or verdict not in FLAGGED:
        return None
    return lambda kind, token, original: vault_put(kind, token, original, check_id)


def _mentions(token: str) -> list[dict]:
    """Every saved check that names this token: a number code in its numbers, any other token in its masked text."""
    col, pat = ("numbers", f'%"{token}"%') if re.fullmatch(r"\d{3}-[a-z]{6}", token) else ("masked_text", f"%{token}%")
    return [dict(r) for r in conn().execute(f"SELECT id, created, verdict, test, superseded_by FROM checks WHERE {col} LIKE ?", (pat,)).fetchall()]


def vault_backfill() -> int:
    """Values sealed before vault_refs existed get their checks found once, so the new retention rule does not drop them."""
    n = 0
    with _lock:
        for r in conn().execute("SELECT token FROM vault WHERE token NOT IN (SELECT token FROM vault_refs)").fetchall():
            for c in _mentions(r["token"]):
                if c["verdict"] in FLAGGED:
                    n += conn().execute("INSERT INTO vault_refs VALUES (?,?,?) ON CONFLICT (token, check_id) DO NOTHING", (r["token"], c["id"], c["created"])).rowcount
        conn().commit()
    return n


def vault_status(token: str) -> dict:
    """What is held under a token, without opening it: the checks behind it and how long it stays. When nothing can be
    opened, `why` says which rule stopped it, so the answer is never a guess."""
    held = conn().execute("SELECT kind, created FROM vault WHERE token = ?", (token,)).fetchone()
    refs = [dict(r) for r in conn().execute("SELECT c.id, c.created, c.test FROM vault_refs v JOIN checks c ON c.id = v.check_id WHERE v.token = ? ORDER BY c.created",
                                            (token,)).fetchall()]
    counted = [r for r in refs if not r["test"]]
    keep = settings()["check_keep_days"]
    if held and counted:
        last = counted[-1]["created"]
        until = (datetime.fromisoformat(last) + timedelta(days=keep)).date().isoformat()
        return {"token": token, "held": True, "kind": held["kind"], "checks": len(counted), "first_seen": counted[0]["created"][:10],
                "last_seen": last[:10], "kept_until": until, "check_ids": [r["id"] for r in counted][-5:]}
    seen = _mentions(token)
    if seen and all(c["test"] for c in seen) or (held and refs and not counted):
        why = "trial"
    elif seen:
        why = "not_flagged"
    else:
        why = "none"
    return {"token": token, "held": False, "why": why, "checks": 0, "keep_days": keep}


def vault_reveal(token: str) -> dict | None:
    """Open a sealed value, only while a flagged, counted check still names it."""
    from . import totp
    if not vault_status(token)["held"]:
        return None
    r = conn().execute("SELECT kind, sealed FROM vault WHERE token = ?", (token,)).fetchone()
    return {"kind": r["kind"], "value": totp.unseal(r["sealed"])} if r else None


def reveals_today(email: str) -> int:
    since = (datetime.now(timezone.utc) - timedelta(days=1)).isoformat(timespec="seconds")
    return conn().execute("SELECT count(*) FROM admin_audit WHERE who = ? AND action = 'vault_reveal' AND at >= ?", (email.lower(), since)).fetchone()[0]


def twofa_clear(email: str) -> None:
    with _lock:
        conn().execute("DELETE FROM admin_2fa WHERE email = ?", (email.lower(),))
        conn().commit()


def analyst_public(email: str) -> dict | None:
    r = conn().execute("SELECT email, name, org, role FROM analysts WHERE email = ?", (email.lower(),)).fetchone()
    return dict(r) if r else None
