"""CI runs on a fresh clone. A test or module that reads from a folder git ignores passes here and fails there."""
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
PRIVATE = ("huawei_ict", "_worklog")


def test_nothing_committed_reads_from_a_folder_that_is_never_committed():
    for name in PRIVATE:
        ignored = subprocess.run(["git", "check-ignore", "-q", name], cwd=ROOT).returncode == 0 if (ROOT / ".git").exists() else True
        if not ignored:
            continue
        for f in [*(ROOT / "api" / "tests").rglob("*.py"), *(ROOT / "api" / "checkam").rglob("*.py")]:
            if ".venv" in f.parts or f.name == Path(__file__).name:
                continue
            assert f'"{name}"' not in f.read_text(encoding="utf-8", errors="ignore"), f"{f.relative_to(ROOT)} reads from {name}, which is not in the repository"
