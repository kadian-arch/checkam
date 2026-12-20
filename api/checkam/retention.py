"""What CheckAm keeps, for how long, and what happens to it after.

A saved check (the message with numbers as codes, the verdict, the kind of scam) stays in the live database for
`check_keep_days`. After that it is counted into anonymous monthly totals, written into a compressed archive file, and
removed from the live database and from the campaign graph. The archive stays for `archive_keep_days` more, then it is
deleted. The totals are kept for good, so the public counter never goes down. Only the administrator can change these
periods or open the archive."""
import gzip
import json
from datetime import datetime, timedelta, timezone
from pathlib import Path

from . import config, store
from .adapters import world

ARCHIVE_NAME = "checks-{month}.jsonl.gz"


def archive_dir() -> Path:
    return config.ARCHIVE_DIR


def archive_files() -> list[dict]:
    d = archive_dir()
    if not d.exists():
        return []
    return [{"name": f.name, "bytes": f.stat().st_size} for f in sorted([*d.glob("checks-*.jsonl.gz"), *d.glob("dataset-*.jsonl.gz")])]


def _iso(days: int) -> str:
    return (datetime.now(timezone.utc) - timedelta(days=days)).isoformat(timespec="seconds")


def _expire_archives(cfg: dict) -> list[str]:
    """An archive file lives until its month is older than the live period plus the archive period."""
    d = archive_dir()
    gone = []
    if not d.exists():
        return gone
    horizon = datetime.now(timezone.utc) - timedelta(days=cfg["check_keep_days"] + cfg["archive_keep_days"])
    for f in d.glob("checks-*.jsonl.gz"):
        try:
            y, m = f.stem.removesuffix(".jsonl").split("-")[1:3]
            month_end = datetime(int(y), int(m), 28, tzinfo=timezone.utc) + timedelta(days=4)
        except (ValueError, IndexError):
            continue
        if month_end < horizon:
            f.unlink(missing_ok=True)
            gone.append(f.name)
    return gone


TRACE_KEEP_DAYS = 90

# Every other kind of record has a written limit here, in one place, so nothing is kept by default. "live" means the same
# period as a saved check (check_keep_days). Rows are deleted, not archived: none of these feed the public totals.
#   table, date column, days (or "live"), extra condition, date kind
RECORDS = (
    ("feedback", "created", 365, "status = 'done'", "iso"),        # handled notes; open notes stay until someone handles them
    ("notifications", "at", 180, "", "iso"),
    ("contributions", "created", 1095, "", "iso"),                  # given for the dataset: kept longer than checks, archived after
    ("contribution_texts", "check_id", 0, "check_id NOT IN (SELECT check_id FROM contributions)", "id"),  # the text goes with its contribution
    ("report_events", "at", "live", "", "epoch"),                   # number reports for the reputation rule
    ("watch_history", "at", 1095, "", "iso"),
    ("reports_issued", "created", 1095, "", "iso"),
    ("report_files", "created", 1095, "", "iso"),                   # the kept PDF goes with its register entry
    ("decisions", "at", 1095, "", "iso"),                            # analysts' decisions: kept 3 years, archived after
    ("admin_audit", "at", 1095, "", "iso"),
    ("enrol_codes", "expires", 0, "", "iso"),                        # sign-in and reset codes go once they expire
    ("reset_codes", "expires", 0, "", "iso"),
)


# material people and analysts gave for the dataset is never simply deleted: when its keep period ends it is written to a
# compressed archive first, which is kept until the administrator removes it
ARCHIVE_FIRST = {"contributions": "SELECT k.*, t.masked_text, t.checkam_said, t.scheme, t.channel FROM contributions k "
                                  "LEFT JOIN contribution_texts t ON t.check_id = k.check_id WHERE k.created < ?",
                 "decisions": "SELECT * FROM decisions WHERE at < ?"}
DATASET_ARCHIVE = "dataset-{table}-{year}.jsonl.gz"


def _archive_first(table: str, cut: str) -> None:
    rows = [dict(r) for r in store.conn().execute(ARCHIVE_FIRST[table], (cut,)).fetchall()]
    if not rows:
        return
    archive_dir().mkdir(parents=True, exist_ok=True)
    with gzip.open(archive_dir() / DATASET_ARCHIVE.format(table=table, year=datetime.now(timezone.utc).year), "ab") as f:
        for r in rows:
            f.write((json.dumps(r, ensure_ascii=False, default=str) + "\n").encode("utf-8"))


def _expire_records(cfg: dict) -> dict:
    out = {}
    for table, col, days, extra, kind in RECORDS:
        d = cfg["check_keep_days"] if days == "live" else days
        if kind == "id":
            where, args = extra, ()
        else:
            cut = (datetime.now(timezone.utc).timestamp() - d * 86400) if kind == "epoch" else _iso(d)
            where, args = f"{col} < ?" + (f" AND {extra}" if extra else ""), (cut,)
        try:
            if table in ARCHIVE_FIRST:
                _archive_first(table, cut)
            with store._lock:
                n = store.conn().execute(f"DELETE FROM {table} WHERE {where}", args).rowcount
                store.conn().commit()
        except Exception:
            n = 0  # the table does not exist yet in this database
        out[table] = n
    return out


def _expire_traces(days: int = TRACE_KEEP_DAYS) -> int:
    """Step logs are for debugging a check, not for keeping: they go after 90 days. The masked check itself follows its own retention."""
    horizon = datetime.now(timezone.utc).timestamp() - days * 86400
    gone = 0
    for f in config.LOG_DIR.glob("trace-*.jsonl"):
        try:
            if f.stat().st_mtime < horizon:
                f.unlink()
                gone += 1
        except OSError:
            continue
    return gone


def run(dry_run: bool = False, who: str = "system") -> dict:
    cfg = store.settings()
    cut = _iso(cfg["check_keep_days"])
    old = store.old_checks(cut)
    result: dict = {"dry_run": dry_run, "cutoff": cut, "checks_due": len(old), "would_delete": store.purge_preview()}
    if dry_run:
        return result
    store.add_monthly(old)
    if old and cfg["archive_keep_days"] > 0:
        archive_dir().mkdir(parents=True, exist_ok=True)
        by_month: dict[str, list[dict]] = {}
        for r in old:
            by_month.setdefault(r["created"][:7], []).append(r)
        for month, rows in by_month.items():
            with gzip.open(archive_dir() / ARCHIVE_NAME.format(month=month), "ab") as f:  # gzip members append cleanly
                for r in rows:
                    f.write((json.dumps(r, ensure_ascii=False, default=str) + "\n").encode("utf-8"))
        result["archived"] = len(old)
    result["deleted"] = store.purge_old()
    result["campaign_graph"] = world.forget(before=cut)
    result["archives_expired"] = _expire_archives(cfg)
    result["traces_expired"] = _expire_traces()
    result["records_expired"] = _expire_records(cfg)
    store.set_setting("last_retention", json.dumps({**result, "at": store.now(), "by": who}, default=str))
    return result


def last_run() -> dict | None:
    raw = store.get_setting("last_retention")
    return json.loads(raw) if raw else None


def trial_switched(check_id: str, test: bool) -> None:
    """The campaign graph follows the team's trial switch: a trial leaves the campaigns, a check counted again comes back as it was made."""
    rows = store.case_rows(check_id)
    if not rows:
        return
    if test:
        world.forget(ids=sorted({r["id"] for r in rows} | {r["case_id"] for r in rows if r.get("case_id")}))
    else:
        latest = [r for r in rows if not r.get("superseded_by")] or rows[-1:]
        world.ingest([world.check_observation(latest[-1])])


def sync_trials() -> dict | None:
    """Trials marked before the graph followed the switch, or while it was down, leave the campaigns here. Forgetting twice is harmless."""
    ids = store.trial_ids()
    return world.forget(ids=ids) if ids else None


def forget_check(check_id: str, who: str) -> dict:
    """Delete one check everywhere it lives: the database, its signed-answer record, review flags and the campaign graph."""
    out = store.delete_check(check_id)
    out["campaign_graph"] = world.forget(ids=[check_id])
    store.admin_log(who, "delete_check", check_id)
    return out
