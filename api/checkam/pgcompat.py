"""PostgreSQL behind the same small interface the case store uses for SQLite.

Set CHECKAM_DATABASE_URL (postgresql://user:password@host:5432/dbname) to keep the case store in PostgreSQL, for example
Huawei Cloud RDS for PostgreSQL, so that several instances of the service share one database. Without it the store stays in
SQLite exactly as before. The store writes its SQL once, in the SQLite dialect; this module translates the few places where
PostgreSQL differs (placeholders, "INSERT OR REPLACE", identifiers that are keywords) so nothing else has to change."""
import re
from decimal import Decimal

# column order and primary key of every table, used to turn INSERT OR REPLACE into an upsert
TABLES: dict[str, tuple[list[str], list[str]]] = {
    "checks": (["id", "created", "masked_text", "verdict", "confidence", "language", "numbers", "links", "scam_types", "campaign_id", "run_id", "channel",
                "operator", "amount_fcfa", "scheme", "carriers", "case_id", "case_text", "superseded_by", "test"], ["id"]),
    "analysts": (["email", "name", "org", "role", "salt", "pw_hash", "created"], ["email"]),
    "receipts": (["id", "created", "receipt"], ["id"]),
    "answers": (["key", "created", "card", "hits"], ["key"]),
    "settings": (["key", "value"], ["key"]),
    "alert_i18n": (["alert_id", "title_fr"], ["alert_id"]),
    "alert_hidden": (["alert_id", "reason", "at", "by"], ["alert_id"]),
    "admin_2fa": (["email", "secret_enc", "enrolled_at", "last_step", "recovery"], ["email"]),
    "flags": (["id", "created", "check_id", "verdict", "suggested", "note", "status", "reviewed_by"], ["id"]),
    "alerts": (["id", "created", "published_by", "campaign_id", "title", "body_en", "body_fr", "body_pcm", "numbers", "status", "run_id", "contract_id", "prev_hash", "hash", "signature"], ["id"]),
    "monthly_stats": (["month", "scheme", "verdict", "n"], ["month", "scheme", "verdict"]),
    "admin_audit": (["id", "at", "who", "action", "detail"], ["id"]),
    "watch": (["kind", "code", "operator", "status", "note", "updated", "updated_by", "priority", "owner", "due"], ["kind", "code", "operator"]),
    "reset_codes": (["email", "code_hash", "expires"], ["email"]),
    "alert_scope": (["alert_id", "operators", "source"], ["alert_id"]),
    "notifications": (["id", "at", "audience", "text", "link", "read_by", "text_fr"], ["id"]),
    "mail_prefs": (["email", "lang", "confirmed", "code_hash", "expires", "tries"], ["email"]),
    "tg_alert_subs": (["chat_id", "lang", "created"], ["chat_id"]),
    "feedback": (["id", "created", "kind", "message", "contact", "page", "device", "image", "image_type", "status", "handled_by"], ["id"]),
    "reports_issued": (["id", "created", "kind", "subject", "issued_to", "sha256", "signature", "issued_name", "issued_org", "scope", "lang"], ["id"]),
    "enrol_codes": (["email", "code_hash", "expires"], ["email"]),
    "vault": (["token", "kind", "sealed", "created"], ["token"]),
    "contributions": (["check_id", "created", "label", "language"], ["check_id"]),
    "contribution_texts": (["check_id", "masked_text", "checkam_said", "scheme", "channel"], ["check_id"]),
    "report_files": (["id", "created", "pdf"], ["id"]),
    "decisions": (["check_id", "at", "verdict", "masked_text", "language", "checkam_said", "scheme", "analyst"], ["check_id"]),
}

SCHEMA = """
CREATE TABLE IF NOT EXISTS checks (
  id TEXT PRIMARY KEY, created TEXT, masked_text TEXT, verdict TEXT, confidence REAL, language TEXT,
  numbers TEXT, links TEXT, scam_types TEXT, campaign_id TEXT, run_id TEXT, channel TEXT,
  operator TEXT, amount_fcfa BIGINT, scheme TEXT, carriers TEXT, case_id TEXT, case_text TEXT, superseded_by TEXT, test TEXT
);
CREATE TABLE IF NOT EXISTS analysts (
  email TEXT PRIMARY KEY, name TEXT, org TEXT, role TEXT, salt TEXT, pw_hash TEXT, created TEXT
);
CREATE TABLE IF NOT EXISTS receipts (id TEXT PRIMARY KEY, created TEXT, receipt TEXT);
CREATE TABLE IF NOT EXISTS answers (key TEXT PRIMARY KEY, created TEXT, card TEXT, hits INTEGER DEFAULT 0);
CREATE TABLE IF NOT EXISTS flags (
  id TEXT PRIMARY KEY, created TEXT, check_id TEXT, verdict TEXT, suggested TEXT, note TEXT, status TEXT, reviewed_by TEXT
);
CREATE TABLE IF NOT EXISTS alerts (
  id TEXT PRIMARY KEY, created TEXT, published_by TEXT, campaign_id TEXT, title TEXT, body_en TEXT,
  body_fr TEXT, body_pcm TEXT, numbers TEXT, status TEXT, run_id TEXT,
  contract_id TEXT, prev_hash TEXT, hash TEXT, signature TEXT, rowid BIGSERIAL
);
CREATE TABLE IF NOT EXISTS settings (key TEXT PRIMARY KEY, value TEXT);
CREATE TABLE IF NOT EXISTS monthly_stats (month TEXT, scheme TEXT, verdict TEXT, n INTEGER, PRIMARY KEY (month, scheme, verdict));
CREATE TABLE IF NOT EXISTS alert_i18n (alert_id TEXT PRIMARY KEY, title_fr TEXT);
CREATE TABLE IF NOT EXISTS alert_hidden (alert_id TEXT PRIMARY KEY, reason TEXT, at TEXT, "by" TEXT);
CREATE TABLE IF NOT EXISTS admin_2fa (email TEXT PRIMARY KEY, secret_enc TEXT, enrolled_at TEXT, last_step INTEGER DEFAULT 0, recovery TEXT DEFAULT '[]');
CREATE TABLE IF NOT EXISTS admin_audit (id BIGSERIAL PRIMARY KEY, at TEXT, who TEXT, action TEXT, detail TEXT);
CREATE TABLE IF NOT EXISTS watch (kind TEXT, code TEXT, operator TEXT, status TEXT, note TEXT, updated TEXT, updated_by TEXT, priority TEXT, owner TEXT, due TEXT, PRIMARY KEY (kind, code, operator));
CREATE TABLE IF NOT EXISTS reset_codes (email TEXT PRIMARY KEY, code_hash TEXT, expires TEXT);
CREATE TABLE IF NOT EXISTS alert_scope (alert_id TEXT PRIMARY KEY, operators TEXT, source TEXT);
CREATE TABLE IF NOT EXISTS feedback (id TEXT PRIMARY KEY, created TEXT, kind TEXT, message TEXT, contact TEXT, page TEXT, device TEXT, image BYTEA, image_type TEXT, status TEXT DEFAULT 'open', handled_by TEXT);
CREATE TABLE IF NOT EXISTS tg_alert_subs (chat_id BIGINT PRIMARY KEY, lang TEXT, created TEXT);
CREATE TABLE IF NOT EXISTS notifications (id BIGSERIAL PRIMARY KEY, at TEXT, audience TEXT, text TEXT, link TEXT, read_by TEXT DEFAULT '[]', text_fr TEXT);
CREATE TABLE IF NOT EXISTS mail_prefs (email TEXT PRIMARY KEY, lang TEXT, confirmed TEXT, code_hash TEXT, expires TEXT, tries INTEGER DEFAULT 0);
CREATE TABLE IF NOT EXISTS watch_history (id BIGSERIAL PRIMARY KEY, kind TEXT, code TEXT, operator TEXT, at TEXT, who TEXT, change TEXT);
CREATE TABLE IF NOT EXISTS reports_issued (id TEXT PRIMARY KEY, created TEXT, kind TEXT, subject TEXT, issued_to TEXT, sha256 TEXT, signature TEXT, issued_name TEXT, issued_org TEXT, scope TEXT, lang TEXT);
CREATE TABLE IF NOT EXISTS enrol_codes (email TEXT PRIMARY KEY, code_hash TEXT, expires TEXT);
CREATE TABLE IF NOT EXISTS vault (token TEXT PRIMARY KEY, kind TEXT, sealed TEXT, created TEXT);
CREATE TABLE IF NOT EXISTS vault_refs (token TEXT, check_id TEXT, at TEXT, PRIMARY KEY (token, check_id));
CREATE TABLE IF NOT EXISTS contributions (check_id TEXT PRIMARY KEY, created TEXT, label TEXT, language TEXT);
CREATE TABLE IF NOT EXISTS contribution_texts (check_id TEXT PRIMARY KEY, masked_text TEXT, checkam_said TEXT, scheme TEXT, channel TEXT);
CREATE TABLE IF NOT EXISTS report_files (id TEXT PRIMARY KEY, created TEXT, pdf TEXT);
CREATE TABLE IF NOT EXISTS decisions (check_id TEXT PRIMARY KEY, at TEXT, verdict TEXT, masked_text TEXT, language TEXT, checkam_said TEXT, scheme TEXT, analyst TEXT);
CREATE TABLE IF NOT EXISTS report_events (id BIGSERIAL PRIMARY KEY, kind TEXT, subject TEXT, fp TEXT, at DOUBLE PRECISION, analyst TEXT DEFAULT '', check_id TEXT DEFAULT '');
CREATE TABLE IF NOT EXISTS trial_ids (check_id TEXT PRIMARY KEY, at TEXT);
"""

_REPLACE = re.compile(r"^\s*INSERT\s+OR\s+REPLACE\s+INTO\s+(\w+)\s*(?:\(([^)]*)\))?\s*VALUES\s*(.*)$", re.I | re.S)
_NAMED = re.compile(r"(?<![:\w]):(\w+)")


def _quote(col: str) -> str:
    return '"' + col.strip().strip('"') + '"'


_CONFLICT_UPDATE = re.compile(r"ON CONFLICT\s*\([^)]*\)\s*DO UPDATE SET", re.I)
_CONFLICT_NOTHING = re.compile(r"ON CONFLICT\s*\([^)]*\)\s*DO NOTHING", re.I)


def for_opengauss(sql: str) -> str:
    """openGauss spells an upsert ON DUPLICATE KEY UPDATE; the rest of the PostgreSQL text is accepted as it is."""
    return _CONFLICT_NOTHING.sub("ON DUPLICATE KEY UPDATE NOTHING", _CONFLICT_UPDATE.sub("ON DUPLICATE KEY UPDATE", sql))


def translate(sql: str, params, dialect: str = "postgresql"):
    """SQLite-dialect SQL and parameters in, PostgreSQL (or openGauss) SQL and parameters out."""
    m = _REPLACE.match(sql)
    if m:
        table, cols, rest = m.group(1).lower(), m.group(2), m.group(3)
        order, pk = TABLES[table]
        names = [c.strip() for c in cols.split(",")] if cols else order
        updates = ", ".join(f"{_quote(c)} = EXCLUDED.{_quote(c)}" for c in names if c not in pk)
        sql = f"INSERT INTO {table} ({', '.join(_quote(c) for c in names)}) VALUES {rest} ON CONFLICT ({', '.join(_quote(c) for c in pk)}) DO " + \
              (f"UPDATE SET {updates}" if updates else "NOTHING")
    if dialect == "opengauss":
        sql = for_opengauss(sql)
    if params is None or (isinstance(params, (tuple, list)) and not params):
        return sql, None
    sql = sql.replace("%", "%%")
    if isinstance(params, dict):
        return _NAMED.sub(lambda mm: f"%({mm.group(1)})s", sql), params
    return sql.replace("?", "%s"), tuple(params)


class Row(dict):
    """A row readable by column name, like sqlite3.Row, and by position."""

    def __getitem__(self, key):
        if isinstance(key, int):
            return list(self.values())[key]
        return dict.__getitem__(self, key)

    def __iter__(self):  # unpacking a row gives its values, as with sqlite3.Row: `for verdict, n in rows`
        return iter(self.values())


def _row_factory(cursor):
    names = [c.name for c in (cursor.description or [])]

    def make(values):
        return Row(zip(names, [int(v) if isinstance(v, Decimal) and v == v.to_integral_value() else (float(v) if isinstance(v, Decimal) else v) for v in values]))
    return make


class Conn:
    def __init__(self, url: str):
        import psycopg  # only needed when a PostgreSQL address is configured
        self._c = psycopg.connect(url, autocommit=True, row_factory=_row_factory)
        # openGauss speaks the PostgreSQL protocol but not every PostgreSQL statement
        self.dialect = "opengauss" if "opengauss" in str(self._c.execute("SELECT version()").fetchone()[0]).lower() else "postgresql"
        for statement in [s.strip() for s in SCHEMA.split(";") if s.strip()]:
            self._c.execute(statement)
        # a database made before these columns existed gains them; asked first, since not every dialect has ADD COLUMN IF NOT EXISTS
        for table, cols in (("checks", ("case_id", "case_text", "superseded_by", "test")), ("reports_issued", ("lang",)), ("notifications", ("text_fr",)), ("report_events", ("check_id",))):
            have = {r["column_name"] for r in self._c.execute(f"SELECT column_name FROM information_schema.columns WHERE table_name = '{table}' AND table_schema = current_schema()")}
            for col in cols:
                if col not in have:
                    self._c.execute(f"ALTER TABLE {table} ADD COLUMN {col} TEXT")
        from . import store
        self._c.execute("DROP VIEW IF EXISTS cases")
        self._c.execute(store.CASES)
        self._c.execute(store.TRIALS_BACKFILL)
        # checks saved before the operator column existed: read it back from the stored (masked) text
        self._c.execute("""UPDATE checks SET operator = CASE
            WHEN lower(masked_text) LIKE '%orange%' THEN 'orange'
            WHEN lower(masked_text) LIKE '%camtel%' OR lower(masked_text) LIKE '%blue %' THEN 'camtel'
            WHEN lower(masked_text) LIKE '%mtn%' OR lower(masked_text) LIKE '%momo%' OR lower(masked_text) LIKE '%mobile money%' OR lower(masked_text) LIKE '%mobilemoney%' THEN 'mtn'
            ELSE 'other' END WHERE operator IS NULL""")

    def execute(self, sql: str, params=()):
        sql2, params2 = translate(sql, params, self.dialect)
        return self._c.execute(sql2, params2)

    def commit(self):  # every statement is committed as it runs
        return None

    def close(self):
        self._c.close()
