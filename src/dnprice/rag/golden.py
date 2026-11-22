"""Offline evaluation of the query parser against `tests/golden/questions.jsonl`.

Each line holds a Vietnamese question and the structured fields the parser should produce
(`expect`). Fields missing from `expect` must come out empty, so an unanswerable question
("Thời tiết hôm nay?") passes only if the parser finds no constraint. Wards compare as sets.
No model, no network.
"""

import json
from collections.abc import Iterable
from dataclasses import asdict
from pathlib import Path
from typing import Any

from dnprice.rag.query_parse import ParsedQuery, parse_query

_FIELDS = (
    "property_type",
    "wards",
    "min_price_vnd",
    "max_price_vnd",
    "min_area_m2",
    "max_area_m2",
    "min_bedrooms",
    "min_floors",
)


def load_questions(path: Path) -> list[dict[str, Any]]:
    with path.open(encoding="utf-8") as fh:
        return [json.loads(line) for line in fh if line.strip()]


def _actual(parsed: ParsedQuery) -> dict[str, Any]:
    raw = asdict(parsed)
    out = {k: raw[k] for k in _FIELDS if raw[k] not in (None, [])}
    if "wards" in out:
        out["wards"] = sorted(out["wards"])
    return out


def _expected(expect: dict[str, Any]) -> dict[str, Any]:
    out = dict(expect)
    if "wards" in out:
        out["wards"] = sorted(out["wards"])
    return out


def evaluate(questions: Iterable[dict[str, Any]], wards: list[str]) -> list[dict[str, Any]]:
    """Return one entry per question that the parser got wrong (empty list = all pass)."""
    failures: list[dict[str, Any]] = []
    for q in questions:
        actual = _actual(parse_query(q["question"], wards))
        expected = _expected(q["expect"])
        if actual != expected:
            failures.append(
                {"id": q["id"], "question": q["question"], "expected": expected, "actual": actual}
            )
    return failures
