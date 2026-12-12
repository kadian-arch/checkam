"""The unseen-set scorer counts correctly, drops copies and never shows a message."""
import csv
import importlib.util
import json
from pathlib import Path

spec = importlib.util.spec_from_file_location("score_blind", Path(__file__).resolve().parents[1] / "scripts" / "score_blind.py")
sb = importlib.util.module_from_spec(spec)
spec.loader.exec_module(sb)


def test_totals_and_interval():
    t = sb.totals([("scam", "scam"), ("scam", "cant_tell"), ("genuine", "suspicious"), ("genuine", "looks_genuine"), ("genuine", "cant_tell")])
    assert (t["recall"], t["genuine_flagged"], t["genuine_called_scam"], t["precision"], t["scams_cant_tell"]) == (0.5, 1, 0, 0.5, 1)
    low, high = sb.interval(10, 10)
    assert low < 0.75 and high == 1.0 and sb.interval(0, 0) is None


def test_copies_and_unlabelled_rows_are_left_out():
    rows = [{"text": "Votre colis est bloque, payez 2500 F ici", "label": "scam"}, {"text": "Votre colis est bloque, payez 3500 F ici", "label": "scam"},
            {"text": "Reunion de la chorale samedi a 16h", "label": "genuine"}, {"text": "hello", "label": "unsure"}]
    kept, dropped = sb.usable(rows, ["Reunion de la chorale samedi a 17h"])
    assert len(kept) == 1 and sum(dropped.values()) == 3


def test_the_output_never_holds_a_message(tmp_path, capsys):
    secret = "Felicitations vous gagnez 900000 F, envoyez vos frais de dossier au 677000111 avant ce soir zanzibar"
    f, out = tmp_path / "b.csv", tmp_path / "r.json"
    with f.open("w", encoding="utf-8", newline="") as fh:
        w = csv.DictWriter(fh, ["text", "label"])
        w.writeheader()
        w.writerow({"text": secret, "label": "scam"})
    for _ in range(2):
        assert sb.main([str(f), "--out", str(out)]) == 0
    runs = json.loads(out.read_text(encoding="utf-8"))
    assert [r["run_number_on_this_file"] for r in runs] == [1, 2] and runs[0]["text_only"]["scams"] == 1
    assert "zanzibar" not in capsys.readouterr().out + out.read_text(encoding="utf-8")
