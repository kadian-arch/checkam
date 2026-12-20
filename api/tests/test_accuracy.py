"""The figure people see is measured, never made up: it comes from an evaluation run and is read cautiously."""
import json
import subprocess
import sys
from pathlib import Path

from checkam import accuracy

ROOT = Path(__file__).resolve().parents[2]


def test_the_shipped_figures_are_exactly_what_the_script_measures(tmp_path, monkeypatch):
    sys.path.insert(0, str(ROOT / "api" / "scripts"))
    import measure_accuracy as m
    shipped = json.loads(accuracy.FILE.read_text(encoding="utf-8"))
    run = json.loads((ROOT / "evals" / shipped["run"]).read_text(encoding="utf-8"))
    again = m.measure(run["results"])
    assert again["kinds"] == shipped["kinds"] and again["verdicts"] == shipped["verdicts"]


def test_a_small_perfect_sample_never_reads_as_certainty():
    assert round(accuracy.floor(26, 26), 2) == 0.87
    assert accuracy.floor(0, 0) == 0.0 and accuracy.floor(5, 10) < 0.5


def test_each_answer_kind_gets_its_own_measure_and_cant_tell_claims_none():
    strong = accuracy.measured("scam", [{"direction": "scam", "status": "accepted", "weight": "strong"}])
    assert strong and strong["n"] >= 20 and 0 < strong["at_least"] < 1
    assert accuracy.measured("cant_tell", []) is None
    sus = accuracy.measured("suspicious")
    assert sus["at_least"] < strong["at_least"]  # "be careful" is right less often than "scam", and the figure says so
