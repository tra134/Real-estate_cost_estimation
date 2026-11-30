import statistics
from pathlib import Path
from typing import Any

import pytest

pytest.importorskip("fastapi")

from fastapi.testclient import TestClient  # noqa: E402

from dnprice.api.app import create_app  # noqa: E402
from dnprice.jsonl import write_jsonl_gz  # noqa: E402

PRIVATE = {"description", "phone", "contact", "contact_name", "seller_phone", "listing_key"}


def _row(lid: str, ppm: float = 50e6, seen: str = "2026-11-03", **kw: Any) -> dict[str, Any]:
    base: dict[str, Any] = {
        "listing_id": lid,
        "source": "mogi",
        "source_url": f"https://example.test/{lid}",
        "title": f"Tin {lid}",
        "description": "secret text, call 0900000000",
        "phone": "0900000000",
        "property_type": "house",
        "price_vnd": ppm * 100,
        "area_m2": 100.0,
        "ward_new": "Hải Châu",
        "street": "Hoàng Diệu",
        "bathrooms": 2.0,
        "frontage_m": 5.0,
        "road_width_m": 8.0,
        "direction": "Đông",
        "legal_status": "so_do",
        "ward_old": "Bình Hiên",
        "posted_at": "2026-10-30",
        "first_seen_at": f"{seen}T01:00:00+00:00",
        "last_seen_at": f"{seen}T01:00:00+00:00",
        "days_observed": 3,
    }
    return {**base, **kw}


def _version(lid: str, n: int, price: float | None, at: str = "2026-11-03") -> dict[str, Any]:
    return {"listing_id": lid, "version": n, "valid_from": f"{at}T01:00:00+00:00",
            "price_vnd": price, "area_m2": 100.0}  # fmt: skip


def _batch(prefix: str, ppm: float, days: list[str], **kw: Any) -> list[dict[str, Any]]:
    return [_row(f"{prefix}{i}", ppm, d, **kw) for i, d in enumerate(days, 1)]


# Anchor (newest first_seen) is Wed 2026-11-25; earliest is Tue 2026-10-20 (st3).
# Hải Châu houses by Monday: 10-26 five at 40 (good), 11-02 five at 50, 11-09 four (low data),
# 11-16 five at 75, 11-23 five at 200 (partial: the data stops on Wednesday).
ROWS = [
    *_batch("hc", 40e6, ["2026-10-27", "2026-10-28", "2026-10-29", "2026-10-30", "2026-10-31"]),
    *_batch("hd", 50e6, ["2026-11-02", "2026-11-03", "2026-11-04", "2026-11-05", "2026-11-08"]),
    _row("he1", 10e6, "2026-11-09"),
    _row("he2", 20e6, "2026-11-10"),
    _row("he3", 90e6, "2026-11-11"),
    _row("he4", 100e6, "2026-11-15"),
    *_batch("hf", 75e6, ["2026-11-16", "2026-11-17", "2026-11-18", "2026-11-19", "2026-11-22"]),
    *_batch("hg", 200e6, ["2026-11-23", "2026-11-23", "2026-11-24", "2026-11-24", "2026-11-25"]),
    # Sơn Trà houses, week 11-16 (city comparison): five at 100.
    *_batch("sh", 100e6, ["2026-11-17"] * 5, ward_new="Sơn Trà"),
    _row("st2", 20e6, "2026-11-25", ward_new="Sơn Trà", property_type="land"),
    _row("st3", 20e6, "2026-10-20", ward_new="Sơn Trà", property_type="land"),
    # A listing with no price, and one with no date: never counted in a median.
    _row("v1", 50e6, "2026-11-04", property_type="villa"),  # only villa: ward median is null
    _row("np", price_vnd=None),
    _row("nd", first_seen_at=None),
    # Same property on two sites: "bt:1" was seen later, so it is the card.
    _row("mg:1", 30e6, "2026-11-20", ward_new="Sơn Trà", property_type="land",
         last_seen_at="2026-11-21T00:00:00+00:00"),
    _row("bt:1", 30e6, "2026-11-20", ward_new="Sơn Trà", property_type="land", source="batdongsan",
         last_seen_at="2026-11-22T00:00:00+00:00", price_vnd=3.1e9),
]  # fmt: skip
CLUSTERS = {"mg:1": "c1", "bt:1": "c1"}
VERSIONS = [
    _version("hc1", 1, 4e9),
    _version("hc1", 2, 4.0e9, "2026-11-05"),  # text-only change: same price
    _version("hc1", 3, 4.4e9, "2026-11-06"),  # +10 %
    _version("hc2", 1, 5e9),
    _version("hc2", 2, 4e9, "2026-11-06"),  # -20 %
    _version("hc3", 1, 6e9),  # unchanged
    _version("sh1", 1, 1e10),
]


@pytest.fixture
def client(tmp_path: Path) -> TestClient:
    silver = tmp_path / "silver"
    write_jsonl_gz(silver / "listings_current" / "part.jsonl.gz", ROWS)
    clusters = [
        {
            "listing_id": r["listing_id"],
            "cluster_id": CLUSTERS.get(r["listing_id"], r["listing_id"]),
        }
        for r in ROWS
    ]
    write_jsonl_gz(silver / "property_clusters" / "part.jsonl.gz", clusters)
    write_jsonl_gz(silver / "listing_versions" / "part.jsonl.gz", VERSIONS)
    return TestClient(create_app(silver))


def _trend(client: TestClient, **params: Any) -> dict[str, Any]:
    r = client.get("/market/trend", params=params)
    assert r.status_code == 200, r.text
    body: dict[str, Any] = r.json()
    return body


HC = {"ward": "Hải Châu", "property_type": "house"}


def test_weekly_points_group_by_monday_and_fill_empty_periods(client: TestClient) -> None:
    body = _trend(client, **HC, periods=7)
    pts = body["points"]
    assert [p["period_start"] for p in pts] == [
        "2026-10-12", "2026-10-19", "2026-10-26", "2026-11-02", "2026-11-09", "2026-11-16",
        "2026-11-23",
    ]  # fmt: skip
    assert pts[0] == {"period_start": "2026-10-12", "median_price_per_m2_vnd": None,
                      "listing_count": 0, "low_data": True, "partial": False,
                      "backlog": False}  # fmt: skip
    # 11-08 is a Sunday and still belongs to the 11-02 week
    assert pts[3]["median_price_per_m2_vnd"] == pytest.approx(50e6) and pts[3]["listing_count"] == 5
    assert pts[5]["median_price_per_m2_vnd"] == pytest.approx(75e6)
    assert body["ward"] == "Hải Châu" and body["interval"] == "week"


def test_low_data_needs_five_listings(client: TestClient) -> None:
    pts = _trend(client, **HC, periods=7)["points"]
    assert [p["low_data"] for p in pts] == [True, True, False, False, True, False, False]
    assert pts[4]["listing_count"] == 4  # shown, but flagged
    assert pts[4]["median_price_per_m2_vnd"] == pytest.approx(55e6)


def test_partial_and_backlog_flags(client: TestClient) -> None:
    pts = _trend(client, **HC, periods=7)["points"]
    assert [p["partial"] for p in pts] == [False] * 6 + [True]  # data ends on a Wednesday
    assert [p["backlog"] for p in pts] == [False, True] + [False] * 5  # earliest crawl: 10-20
    city = _trend(client, **HC, periods=7)["city_points"]
    assert [p["backlog"] for p in city] == [p["backlog"] for p in pts]


def test_change_skips_low_partial_and_backlog_points(client: TestClient) -> None:
    body = _trend(client, **HC, periods=7)
    ch = body["change"]
    # usable: 10-26 (40), 11-02 (50), 11-16 (75); skipped: low 11-09, partial 11-23 (200)
    assert ch["periods_with_data"] == 3
    assert ch["first_to_last_pct"] == pytest.approx(87.5)  # 75 / 40
    assert ch["last_period_pct"] == pytest.approx(50.0)  # 75 / 50
    assert body["low_data"] is False


def test_note_lists_the_caveats_that_apply(client: TestClient) -> None:
    note = _trend(client, **HC, periods=7)["note"]
    assert "tin tồn" in note and "chưa kết thúc" in note and "giá rao" in note
    assert "vài tuần" not in note  # 3 usable points: not low data
    short = _trend(client, **HC, periods=2)  # 11-16 usable, 11-23 partial, no backlog in view
    assert "vài tuần" in short["note"] and "tin tồn" not in short["note"]
    assert short["low_data"] is True


def test_few_good_points_gives_low_data_and_note(client: TestClient) -> None:
    body = _trend(client, ward="Sơn Trà")  # at most 6 listings in any week, mostly fewer
    assert body["low_data"] is True
    assert body["change"]["periods_with_data"] < 3
    assert "giá rao" in body["note"]
    assert len(body["points"]) == 12  # default periods


def test_change_needs_two_good_points(client: TestClient) -> None:
    body = _trend(client, **HC, periods=2)  # 11-16 usable, 11-23 partial
    assert body["change"] == {"first_to_last_pct": None, "last_period_pct": None,
                              "periods_with_data": 1}  # fmt: skip


def test_city_points_use_the_same_type_filter_across_wards(client: TestClient) -> None:
    body = _trend(client, **HC, periods=2)
    # Week 11-16, houses only, whole city: five at 75 and five at 100 (Sơn Trà) -> 87.5
    assert body["points"][0]["median_price_per_m2_vnd"] == pytest.approx(75e6)
    assert body["city_points"][0]["median_price_per_m2_vnd"] == pytest.approx(87.5e6)
    assert body["city_points"][0]["listing_count"] == 10
    land = _trend(client, property_type="land", periods=2)
    assert land["ward"] is None and land["property_type"] == "land"
    assert land["points"] == land["city_points"]


def test_cluster_counts_once_and_unpriced_or_undated_are_skipped(client: TestClient) -> None:
    body = _trend(client, property_type="land", periods=2)
    counts = {p["period_start"]: p["listing_count"] for p in body["points"]}
    assert counts == {"2026-11-16": 1, "2026-11-23": 1}  # cluster c1 once; st2 on 11-25
    house = _trend(client, **HC, periods=7)
    assert sum(p["listing_count"] for p in house["points"]) == 24  # np and nd excluded


def test_day_interval(client: TestClient) -> None:
    body = _trend(client, **HC, interval="day", periods=3)
    assert [p["period_start"] for p in body["points"]] == ["2026-11-23", "2026-11-24", "2026-11-25"]
    assert [p["listing_count"] for p in body["points"]] == [2, 2, 1]
    assert all(p["low_data"] for p in body["points"])
    assert [p["partial"] for p in body["points"]] == [False, False, True]
    assert body["interval"] == "day"


def test_month_interval_groups_by_calendar_month(client: TestClient) -> None:
    body = _trend(client, **HC, interval="month", periods=3)
    pts = body["points"]
    assert [p["period_start"] for p in pts] == ["2026-09-01", "2026-10-01", "2026-11-01"]
    assert [p["listing_count"] for p in pts] == [0, 5, 19]
    assert pts[1]["median_price_per_m2_vnd"] == pytest.approx(40e6)
    assert pts[2]["median_price_per_m2_vnd"] == pytest.approx(75e6)
    # October holds the earliest crawl (10-20); November runs past the data's last day (11-25)
    assert [p["backlog"] for p in pts] == [False, True, False]
    assert [p["partial"] for p in pts] == [False, False, True]
    assert body["change"]["first_to_last_pct"] is None and body["interval"] == "month"


def test_month_window_crosses_a_year_boundary(client: TestClient) -> None:
    starts = [p["period_start"] for p in _trend(client, interval="month", periods=12)["points"]]
    assert starts[0] == "2025-12-01" and starts[-1] == "2026-11-01" and len(set(starts)) == 12


def test_ward_match_ignores_case_and_accents(client: TestClient) -> None:
    assert _trend(client, ward="hai chau")["ward"] == "Hải Châu"


def test_unknown_ward_is_422_in_vietnamese(client: TestClient) -> None:
    r = client.get("/market/trend", params={"ward": "Atlantis"})
    assert r.status_code == 422
    assert r.json()["detail"] == "Không tìm thấy phường: Atlantis"


def test_bad_params_are_422(client: TestClient) -> None:
    for params in ({"periods": 0}, {"periods": 367}, {"interval": "year"}, {"property_type": "x"}):
        assert client.get("/market/trend", params=params).status_code == 422
    assert len(_trend(client, periods=52)["points"]) == 52
    assert len(_trend(client, interval="day", periods=366)["points"]) == 366  # one year of days


def test_price_changes_from_versions(client: TestClient) -> None:
    pc = _trend(client, **HC)["price_changes"]
    assert pc["listings_tracked"] == 3  # hc1, hc2, hc3 have versions
    assert (pc["up"], pc["down"]) == (1, 1)
    assert pc["median_change_pct"] == pytest.approx(-5.0)  # median of +10 and -20
    city = _trend(client)["price_changes"]
    assert city["listings_tracked"] == 4  # plus sh1
    none = _trend(client, ward="Sơn Trà", property_type="land")["price_changes"]
    assert none == {"listings_tracked": 0, "up": 0, "down": 0, "median_change_pct": None}


def test_trend_has_no_private_fields(client: TestClient) -> None:
    assert "0900000000" not in client.get("/market/trend").text


def test_trend_is_rate_limited(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("DNPRICE_RATE_LIMIT_DEFAULT", "2")
    c = TestClient(create_app(tmp_path / "nothing"))
    assert [c.get("/market/trend").status_code for _ in range(3)] == [200, 200, 429]


def test_missing_silver_gives_empty_low_data_trend(tmp_path: Path) -> None:
    body = TestClient(create_app(tmp_path / "nothing")).get("/market/trend").json()
    assert body["low_data"] is True and len(body["points"]) == 12
    assert all(p["listing_count"] == 0 for p in body["points"])


# ---- GET /listings/{listing_id} ----


def test_detail_has_card_and_extra_fields(client: TestClient) -> None:
    d = client.get("/listings/hc1").json()
    assert d["listing_id"] == "hc1" and d["address"] == "Hoàng Diệu, Hải Châu, Đà Nẵng"
    assert d["price_per_m2_vnd"] == pytest.approx(40e6)
    assert (d["bathrooms"], d["frontage_m"], d["road_width_m"]) == (2, 5.0, 8.0)
    assert (d["direction"], d["legal_status"], d["ward_old"]) == ("Đông", "so_do", "Bình Hiên")
    assert d["posted_at"] == "2026-10-30" and d["days_observed"] == 3
    assert d["last_seen_at"].startswith("2026-10-27")
    assert d["image_urls"] == [] and d["other_sources"] == []


def test_detail_price_history_is_chronological_and_collapses_same_price(
    client: TestClient,
) -> None:
    d = client.get("/listings/hc1").json()
    assert d["price_history"] == [
        {"date": "2026-11-03", "price_vnd": 4e9},
        {"date": "2026-11-06", "price_vnd": 4.4e9},
    ]
    assert client.get("/listings/hc4").json()["price_history"] == []  # no versions


def test_detail_ward_median_and_vs_ward(client: TestClient) -> None:
    d = client.get("/listings/hc1").json()
    prices = [r["price_vnd"] / 100 for r in ROWS if r["ward_new"] == "Hải Châu"
              and r["property_type"] == "house" and r["price_vnd"]]  # fmt: skip
    median = statistics.median(prices)
    assert d["ward_median_price_per_m2_vnd"] == pytest.approx(median)
    assert d["vs_ward_pct"] == pytest.approx((40e6 / median - 1) * 100)
    st = client.get("/listings/v1").json()  # one villa card in the ward
    assert st["ward_median_price_per_m2_vnd"] is None and st["vs_ward_pct"] is None
    np_ = client.get("/listings/np").json()
    assert np_["price_vnd"] is None and np_["vs_ward_pct"] is None


def test_detail_other_sources_for_cluster_members(client: TestClient) -> None:
    card = client.get("/listings/bt:1").json()  # ":" in the path works
    assert card["other_sources"] == [
        {
            "listing_id": "mg:1",
            "source": "mogi",
            "source_url": "https://example.test/mg:1",
            "price_vnd": 3e9,
        }  # fmt: skip
    ]
    other = client.get("/listings/mg:1").json()
    assert [o["listing_id"] for o in other["other_sources"]] == ["bt:1"]
    assert other["other_sources"][0]["price_vnd"] == pytest.approx(3.1e9)


def test_detail_unknown_is_404_in_vietnamese(client: TestClient) -> None:
    r = client.get("/listings/nope:1")
    assert r.status_code == 404
    assert r.json()["detail"] == "Không tìm thấy tin rao."


def test_detail_has_no_private_fields(client: TestClient) -> None:
    r = client.get("/listings/hc1")
    assert not PRIVATE & set(r.json())
    assert "0900000000" not in r.text and "secret text" not in r.text


def test_detail_and_list_routes_do_not_clash(client: TestClient) -> None:
    assert client.get("/listings").status_code == 200
    assert client.get("/listings/hc1").json()["listing_id"] == "hc1"


def test_detail_is_rate_limited(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    silver = tmp_path / "silver"
    write_jsonl_gz(silver / "listings_current" / "part.jsonl.gz", [_row("x")])
    monkeypatch.setenv("DNPRICE_RATE_LIMIT_DEFAULT", "2")
    c = TestClient(create_app(silver))
    assert [c.get("/listings/x").status_code for _ in range(3)] == [200, 200, 429]
