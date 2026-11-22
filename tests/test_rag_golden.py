import csv
from pathlib import Path

from dnprice.rag.golden import evaluate, load_questions
from dnprice.rag.query_parse import parse_query

ROOT = Path(__file__).resolve().parents[1]
GOLDEN = ROOT / "tests" / "golden" / "questions.jsonl"
WARD_MAP = ROOT / "src" / "dnprice" / "reference" / "ward_map_danang.csv"


def _wards() -> list[str]:
    with WARD_MAP.open(encoding="utf-8", newline="") as fh:
        return sorted({r["ward_new"] for r in csv.DictReader(fh)})


def test_golden_set_shape() -> None:
    qs = load_questions(GOLDEN)
    assert 30 <= len(qs) <= 40
    assert len({q["id"] for q in qs}) == len(qs)
    kinds = {q["kind"] for q in qs}
    assert {"ward", "type", "price", "area", "comparison", "unanswerable", "out_of_scope"} <= kinds


def test_parser_matches_golden_questions() -> None:
    failures = evaluate(load_questions(GOLDEN), _wards())
    assert failures == []


def test_unanswerable_questions_have_no_constraints() -> None:
    wards = _wards()
    for q in load_questions(GOLDEN):
        if q["kind"] in {"unanswerable", "out_of_scope"}:
            assert not parse_query(q["question"], wards).has_constraints(), q["id"]
