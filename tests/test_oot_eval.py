from dnprice.ml.oot_eval import MIN_TYPE_ROWS, Row, fit_calibration, summarize


def _rows(ptype: str, ratios: list[float]) -> list[Row]:
    return [Row("2026-12-01", ptype, ask=r * 1e9, pred=1e9, baseline=1e9) for r in ratios]


def test_calibration_quantiles_and_fallback() -> None:
    house = _rows("house", [0.5 + i / 100 for i in range(101)])  # ratios 0.50 .. 1.50
    land = _rows("land", [1.0] * (MIN_TYPE_ROWS - 1))  # too few for its own entry
    cal = fit_calibration(house + land, level=0.8)
    assert cal["types"]["house"] == {"low": 0.6, "high": 1.4, "n": 101}
    assert "land" not in cal["types"]
    assert cal["_all"]["n"] == len(house) + len(land)


def test_summary_coverage() -> None:
    rows = _rows("house", [0.5, 0.9, 1.0, 1.1, 2.0])
    cal = {"types": {"house": {"low": 0.8, "high": 1.2}}, "_all": None}
    s = summarize(rows, cal)
    assert s["house"]["coverage"] == 0.6
    assert s["all"]["comparables"]["mdape"] == 0.111  # errors are relative to the ask
