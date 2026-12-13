"""Back up everything CheckAm keeps, or open a copy. The service makes one by itself every day (checkam/backup.py); this is for doing it by hand.

    python api/scripts/backup_data.py                              one copy now, beside the database
    python api/scripts/backup_data.py D:\\safe\\place 14             one copy there, keeping the 14 newest
    python api/scripts/backup_data.py --open FILE.backup FOLDER    opens a copy into an empty folder, with CHECKAM_SECRET set to the one it was made with

With PostgreSQL (CHECKAM_DATABASE_URL) the database itself is backed up by the cloud service; the copy then holds the files around it."""
import io
import sys
import zipfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from checkam import backup  # noqa: E402


def main(argv: list[str]) -> int:
    if argv[:1] == ["--open"]:
        if len(argv) != 3:
            print(__doc__)
            return 1
        blob, to = Path(argv[1]).read_bytes(), Path(argv[2])
        if to.exists() and any(to.iterdir()):
            print(f"{to} is not empty. Give an empty folder, so nothing is overwritten.")
            return 1
        try:
            found = backup.prove(blob)
        except ValueError as e:
            print(f"Not opened: {e}")
            return 1
        with zipfile.ZipFile(io.BytesIO(backup.unlock(blob))) as z:
            z.extractall(to)
        print(f"opened into {to}: {found['files']} files, {found['checks']} checks")
        return 0
    where = Path(argv[0]) if argv else None
    out = backup.make(where, int(argv[1]) if len(argv) > 1 else backup.KEEP)
    print(f"wrote {out['name']} ({out['bytes'] / 1024:.0f} KB, {out['checks']} checks), opened it again and it is whole" + (f"; copied to {out['cloud']}" if out["cloud"] else ""))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
