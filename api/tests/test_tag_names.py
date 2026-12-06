import duckdb
from pathlib import Path

from checkam import advice

DATA = Path(__file__).resolve().parents[2] / "data" / "sample"


def test_every_scam_type_in_the_data_has_plain_names_in_both_languages():
    tags = set()
    for t in ("reports", "public_alerts", "messages"):
        tags |= {r[0] for r in duckdb.sql(f"SELECT DISTINCT unnest(scam_types) FROM read_parquet('{(DATA / (t + '.parquet')).as_posix()}')").fetchall()}
    missing = sorted(tags - set(advice.TAG_NAMES))
    assert not missing, f"public alerts would show raw tags: {missing}"
    for en, fr in advice.TAG_NAMES.values():
        assert "_" not in en and "_" not in fr


def test_names_follow_the_language():
    assert advice.tag_names(["wrong_number_reversal", "unknown_tag"], "fr") == ["de l'argent « envoyé par erreur »"]
