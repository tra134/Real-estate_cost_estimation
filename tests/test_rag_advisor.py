from types import SimpleNamespace
from typing import Any

import pytest

from dnprice.rag.advisor import (
    FALLBACK_BETA,
    TOOLS,
    Advisor,
    validate_citations,
)
from dnprice.rag.query_parse import format_vnd, parse_query

WARDS = ["Sơn Trà", "An Hải", "Hòa Vang", "Hải Châu", "Hòa Cường"]

ROWS = [
    {
        "listing_id": "mogi:111",
        "title": "Nhà 3 tầng gần biển Mân Thái",
        "price_vnd": 2_900_000_000,
        "area_m2": 80,
        "bedrooms": 3,
        "ward_new": "Sơn Trà",
        "property_type": "house",
        "description": "x" * 2000,
        "contact_phone": "0900000000",
    },
    {
        "listing_id": "muaban:222",
        "title": "Nhà hẻm ô tô Sơn Trà",
        "price_vnd": 2_500_000_000,
        "area_m2": 60,
        "bedrooms": 2,
        "ward_new": "Sơn Trà",
        "property_type": "house",
    },
]


class FakeRetriever:
    def __init__(self) -> None:
        self.search_calls: list[tuple[str | None, Any, int]] = []

    def search_listings(self, query: str | None, filters: Any, k: int = 8) -> list[dict[str, Any]]:
        self.search_calls.append((query, filters, k))
        max_price = filters.get("max_price_vnd")
        return [r for r in ROWS if max_price is None or r["price_vnd"] <= max_price][:k]

    def market_stats(self, ward: str | None, property_type: str | None) -> dict[str, Any]:
        return {"ward": ward, "property_type": property_type, "median_price_vnd": 2_700_000_000}

    def get_listing(self, listing_id: str) -> dict[str, Any] | None:
        return next((r for r in ROWS if r["listing_id"] == listing_id), None)

    def wards(self) -> list[str]:
        return list(WARDS)


def make_filters(**kwargs: Any) -> dict[str, Any]:
    return dict(kwargs)


def text(t: str) -> Any:
    return SimpleNamespace(type="text", text=t)


def tool_use(id_: str, name: str, **args: Any) -> Any:
    return SimpleNamespace(type="tool_use", id=id_, name=name, input=args)


def reply(content: list[Any], stop: str) -> Any:
    usage = SimpleNamespace(
        input_tokens=10, output_tokens=5, cache_creation_input_tokens=0, cache_read_input_tokens=7
    )
    return SimpleNamespace(content=content, stop_reason=stop, usage=usage, model="fake-model")


class FakeClient:
    """Stands in for `anthropic.Anthropic`: only `beta.messages.create` is used."""

    def __init__(self, replies: list[Any]) -> None:
        self.replies = list(replies)
        self.calls: list[dict[str, Any]] = []
        self.beta = SimpleNamespace(messages=SimpleNamespace(create=self._create))

    def _create(self, **kwargs: Any) -> Any:
        kwargs["messages"] = list(kwargs["messages"])  # snapshot: the advisor keeps appending
        self.calls.append(kwargs)
        return self.replies.pop(0)


def advisor(client: Any, retriever: FakeRetriever | None = None, **kw: Any) -> Advisor:
    return Advisor(retriever or FakeRetriever(), client=client, make_filters=make_filters, **kw)


ASK = [{"role": "user", "content": "Tôi có 3 tỷ, muốn nhà gần biển Sơn Trà, 2 phòng ngủ"}]


def test_tool_loop_runs_tools_and_returns_cited_ids() -> None:
    retriever = FakeRetriever()
    client = FakeClient(
        [
            reply(
                [
                    text("Để tôi tìm."),
                    tool_use(
                        "t1",
                        "search_listings",
                        query="gần biển",
                        wards=["son tra"],
                        max_price_vnd=3e9,
                        min_bedrooms=2,
                    ),
                ],
                "tool_use",
            ),
            reply(
                [text("Có 2 căn: [mogi:111] 2,9 tỷ và [muaban:222] 2,5 tỷ, giá rao.")], "end_turn"
            ),
        ]
    )
    out = advisor(client, retriever, model="m-test").answer(ASK)

    assert out.mode == "llm"
    assert out.listing_ids == ["mogi:111", "muaban:222"]
    assert [r["listing_id"] for r in out.listings] == out.listing_ids
    assert out.dropped_citations == []
    assert out.usage["input_tokens"] == 20 and out.usage["cache_read_input_tokens"] == 14
    assert out.model == "fake-model"

    query, filters, k = retriever.search_calls[0]
    assert query == "gần biển" and k == 6
    assert filters == {"wards": ("Sơn Trà",), "max_price_vnd": 3e9, "min_bedrooms": 2}

    # second request carries the assistant tool_use turn and the matching tool_result
    second = client.calls[1]["messages"]
    assert second[-2]["role"] == "assistant" and second[-1]["role"] == "user"
    result = second[-1]["content"][0]
    assert result["type"] == "tool_result" and result["tool_use_id"] == "t1"
    assert "mogi:111" in result["content"] and "is_error" not in result
    assert "contact_phone" not in result["content"] and "0900000000" not in result["content"]
    assert "x" * 700 not in result["content"]  # long descriptions are cut


def test_request_shape_follows_the_model_rules() -> None:
    client = FakeClient([reply([text("Chào bạn.")], "end_turn")])
    advisor(client).answer(ASK)
    call = client.calls[0]
    assert call["model"] == "claude-opus-5-5"
    assert call["betas"] == [FALLBACK_BETA] and call["fallbacks"] == "default"
    assert call["output_config"] == {"effort": "low"}
    assert "thinking" not in call and "tool_choice" not in call
    assert call["system"][0]["cache_control"] == {"type": "ephemeral"}
    assert call["tools"] is TOOLS
    assert all(t["strict"] and t["input_schema"]["additionalProperties"] is False for t in TOOLS)
    assert {t["name"] for t in TOOLS} == {
        "search_listings",
        "market_stats",
        "get_listing",
        "list_wards",
    }


def test_model_comes_from_env(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("DNPRICE_RAG_MODEL", "claude-sonnet-5-5")
    assert advisor(FakeClient([])).model == "claude-sonnet-5-5"
    assert advisor(FakeClient([]), model="explicit").model == "explicit"


def test_hallucinated_citation_is_dropped() -> None:
    client = FakeClient(
        [
            reply([tool_use("t1", "search_listings", max_price_vnd=3e9)], "tool_use"),
            reply([text("Xem [mogi:111] và [mogi:999], hoặc [muaban:222, mogi:888].")], "end_turn"),
        ]
    )
    out = advisor(client).answer(ASK)
    assert out.listing_ids == ["mogi:111", "muaban:222"]
    assert out.dropped_citations == ["mogi:999", "mogi:888"]
    assert "999" not in out.text and "888" not in out.text
    assert "[mogi:111]" in out.text and "[muaban:222]" in out.text
    assert "  " not in out.text and " ," not in out.text


def test_citation_without_any_tool_call_is_dropped() -> None:
    client = FakeClient([reply([text("Căn [mogi:111] rất tốt.")], "end_turn")])
    out = advisor(client).answer(ASK)
    assert out.listing_ids == [] and out.dropped_citations == ["mogi:111"]
    assert "mogi:111" not in out.text


def test_get_listing_makes_an_id_citable_and_missing_ids_are_errors() -> None:
    client = FakeClient(
        [
            reply(
                [
                    tool_use("a", "get_listing", listing_id="mogi:111"),
                    tool_use("b", "get_listing", listing_id="nope:1"),
                    tool_use("c", "list_wards"),
                    tool_use("d", "market_stats", ward="hoa cuong", property_type="house"),
                ],
                "tool_use",
            ),
            reply([text("Tin [mogi:111] còn đó.")], "end_turn"),
        ]
    )
    out = advisor(client).answer(ASK)
    assert out.listing_ids == ["mogi:111"]
    results = {r["tool_use_id"]: r for r in client.calls[1]["messages"][-1]["content"]}
    assert results["b"]["is_error"] is True
    assert "Sơn Trà" in results["c"]["content"]
    assert "Hòa Cường" in results["d"]["content"]  # ward name was canonicalized


def test_unknown_ward_is_a_tool_error_the_model_can_fix() -> None:
    client = FakeClient(
        [
            reply([tool_use("a", "search_listings", wards=["Atlantis"])], "tool_use"),
            reply([text("Xin lỗi.")], "end_turn"),
        ]
    )
    advisor(client).answer(ASK)
    result = client.calls[1]["messages"][-1]["content"][0]
    assert result["is_error"] is True and "list_wards" in result["content"]


def test_refusal_is_handled_before_reading_content() -> None:
    client = FakeClient([reply([tool_use("a", "search_listings")], "refusal")])
    retriever = FakeRetriever()
    out = advisor(client, retriever).answer(ASK)
    assert out.stop_reason == "refusal" and "không thể" in out.text
    assert retriever.search_calls == []  # a refused turn's tools never run
    assert len(client.calls) == 1


def test_max_tokens_never_runs_a_cut_off_tool_call() -> None:
    client = FakeClient([reply([text("Một phần"), tool_use("a", "search_listings")], "max_tokens")])
    retriever = FakeRetriever()
    out = advisor(client, retriever).answer(ASK)
    assert out.stop_reason == "max_tokens" and out.text.startswith("Một phần")
    assert retriever.search_calls == []


def test_iteration_cap() -> None:
    looping = reply([tool_use("a", "list_wards")], "tool_use")
    client = FakeClient([looping] * 10)
    out = advisor(client, max_iterations=3).answer(ASK)
    assert out.stop_reason == "max_iterations" and len(client.calls) == 3


def test_pause_turn_resumes() -> None:
    client = FakeClient([reply([text("...")], "pause_turn"), reply([text("Xong.")], "end_turn")])
    assert advisor(client).answer(ASK).text == "Xong."


def test_validate_citations_leaves_ordinary_brackets_alone() -> None:
    allowed: dict[str, dict[str, Any]] = {"mogi:1": {}}
    out, cited, dropped = validate_citations(
        "Xem [mogi:1] [lưu ý] [listing_id: mogi:1] [2]", allowed
    )
    assert cited == ["mogi:1"] and dropped == ["2"]
    assert "[lưu ý]" in out and out.count("[mogi:1]") == 2


@pytest.mark.parametrize("bad", [[], [{"role": "assistant", "content": "x"}]])
def test_bad_conversations_are_rejected(bad: list[dict[str, str]]) -> None:
    with pytest.raises(ValueError):
        advisor(FakeClient([])).answer(bad)


# ---------------------------------------------------------------- offline mode


def offline() -> Advisor:
    return Advisor(FakeRetriever(), make_filters=make_filters, offline=True)


def test_offline_answer_lists_results() -> None:
    retriever = FakeRetriever()
    out = Advisor(retriever, make_filters=make_filters, offline=True).answer(
        [{"role": "user", "content": "tôi có 3 tỷ muốn mua nhà 2 phòng ngủ ở Sơn Trà"}]
    )
    assert out.mode == "offline" and out.model is None
    assert out.listing_ids == ["mogi:111", "muaban:222"]
    assert "[mogi:111]" in out.text and "2,9 tỷ" in out.text and "giá rao" in out.text
    assert "0900000000" not in str(out.listings)
    _query, filters, _k = retriever.search_calls[0]
    assert filters == {
        "property_type": "house",
        "wards": ("Sơn Trà",),
        "max_price_vnd": 3e9,
        "min_bedrooms": 2,
    }


def test_offline_with_nothing_found_says_so() -> None:
    out = offline().answer([{"role": "user", "content": "biệt thự dưới 1 tỷ ở Hòa Vang"}])
    assert out.listing_ids == [] and "không tìm thấy" in out.text.lower()


def test_offline_asks_when_nothing_is_understood() -> None:
    out = offline().answer([{"role": "user", "content": "xin chào"}])
    assert out.mode == "offline" and out.listing_ids == [] and "ngân sách" in out.text


def test_offline_follow_up_inherits_earlier_constraints() -> None:
    retriever = FakeRetriever()
    Advisor(retriever, make_filters=make_filters, offline=True).answer(
        [
            {"role": "user", "content": "nhà ở Sơn Trà dưới 3 tỷ"},
            {"role": "assistant", "content": "Có 2 căn."},
            {"role": "user", "content": "có căn nào 3 phòng ngủ không?"},
        ]
    )
    filters = retriever.search_calls[0][1]
    assert filters["wards"] == ("Sơn Trà",) and filters["max_price_vnd"] == 3e9
    assert filters["min_bedrooms"] == 3


def test_without_the_sdk_or_credentials_the_advisor_goes_offline(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    for var in ("ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN"):
        monkeypatch.delenv(var, raising=False)
    monkeypatch.setenv("HOME", "/nonexistent")  # no `ant auth login` profile either
    out = Advisor(FakeRetriever(), make_filters=make_filters).answer(ASK)
    assert out.mode == "offline" and out.notice


def test_auth_failure_from_the_sdk_falls_back_offline() -> None:
    anthropic = pytest.importorskip("anthropic")

    class Boom:
        def __init__(self) -> None:
            def create(**_: Any) -> Any:
                raise TypeError("Could not resolve authentication method.")

            self.beta = SimpleNamespace(messages=SimpleNamespace(create=create))

    out = advisor(Boom()).answer(ASK)
    assert out.mode == "offline" and anthropic is not None


# ---------------------------------------------------------------- query parser


def test_parse_budget_type_ward_bedrooms() -> None:
    p = parse_query("tôi có 3 tỷ muốn mua nhà 2 phòng ngủ ở Sơn Trà", WARDS)
    assert p.max_price_vnd == 3e9 and p.min_price_vnd is None
    assert p.property_type == "house" and p.wards == ["Sơn Trà"] and p.min_bedrooms == 2


def test_parse_apartment_under_decimal_budget() -> None:
    p = parse_query("căn hộ dưới 2,5 tỷ", WARDS)
    assert p.property_type == "apartment" and p.max_price_vnd == 2.5e9 and p.wards == []


def test_parse_land_millions_and_ward_without_accents() -> None:
    p = parse_query("đất 800 triệu Hòa Vang", WARDS)
    assert p.property_type == "land" and p.max_price_vnd == 800e6 and p.wards == ["Hòa Vang"]
    assert parse_query("dat nen 800tr hoa vang", WARDS).wards == ["Hòa Vang"]


@pytest.mark.parametrize(
    ("question", "expected"),
    [
        ("nhà 3 tỷ rưỡi", {"max_price_vnd": 3.5e9}),
        ("nhà 3 tỷ 500 triệu", {"max_price_vnd": 3.5e9}),
        ("nhà trên 4 tỷ", {"min_price_vnd": 4e9}),
        ("nhà từ 2 tỷ đến 3 tỷ", {"min_price_vnd": 2e9, "max_price_vnd": 3e9}),
        ("đất 1.200 triệu", {"max_price_vnd": 1.2e9}),
        ("biệt thự 3pn", {"property_type": "villa", "min_bedrooms": 3}),
        ("nhà ba phòng ngủ 4 tầng", {"min_bedrooms": 3, "min_floors": 4}),
        ("nhà trên 80m2", {"min_area_m2": 80.0}),
    ],
)
def test_parse_more_phrasings(question: str, expected: dict[str, Any]) -> None:
    got = parse_query(question, WARDS).filter_kwargs()
    for key, value in expected.items():
        assert got[key] == value


def test_parse_keeps_the_rest_as_search_text() -> None:
    p = parse_query("Tôi có 3 tỷ, muốn nhà gần biển Sơn Trà, 2 phòng ngủ", WARDS)
    assert p.query is not None
    assert "gần biển" in p.query and "3 tỷ" not in p.query and "phòng ngủ" not in p.query


def test_format_vnd() -> None:
    assert format_vnd(2.9e9) == "2,9 tỷ" and format_vnd(3e9) == "3 tỷ"
    assert format_vnd(850e6) == "850 triệu" and format_vnd(None) == "thỏa thuận"


def test_old_district_expands_to_new_wards() -> None:
    wards = ["Hòa Vang", "Hòa Khánh", "Bà Nà", "Sơn Trà", "An Hải", "Hải Châu", "Hòa Cường"]
    p = parse_query("đất huyện Hòa Vang dưới 2 tỷ", wards)
    assert sorted(p.wards) == ["Bà Nà", "Hòa Khánh", "Hòa Vang"]  # only wards present in the data
    assert sorted(parse_query("nhà quận Sơn Trà", wards).wards) == ["An Hải", "Sơn Trà"]
    assert sorted(parse_query("nha quan hai chau", wards).wards) == ["Hòa Cường", "Hải Châu"]


def test_bare_ward_name_stays_a_ward_and_unknown_district_is_expanded() -> None:
    assert parse_query("nhà Sơn Trà", ["Sơn Trà", "An Hải"]).wards == ["Sơn Trà"]
    # "Cẩm Lệ" ward missing from the data: the old district still maps to what exists.
    p = parse_query("nhà ở Thanh Khê cũ", ["An Khê", "Hải Châu"])
    assert p.wards == ["An Khê"]
