from types import SimpleNamespace
from typing import Any

import pytest

from dnprice.rag.advisor import (
    DEFAULT_MODEL,
    FUNCTION_DECLARATIONS,
    SYSTEM_PROMPT,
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
    return SimpleNamespace(text=t, thought=False, function_call=None)


def thought(t: str) -> Any:
    return SimpleNamespace(text=t, thought=True, function_call=None)


def call(id_: str, name: str, **args: Any) -> Any:
    fc = SimpleNamespace(id=id_, name=name, args=args)
    return SimpleNamespace(text=None, thought=False, function_call=fc)


def reply(parts: list[Any], finish: str = "STOP", block: str | None = None) -> Any:
    """A stand-in `GenerateContentResponse` (finish_reason given by its enum name)."""
    usage = SimpleNamespace(
        prompt_token_count=10,
        candidates_token_count=5,
        thoughts_token_count=3,
        cached_content_token_count=7,
    )
    content = SimpleNamespace(role="model", parts=parts)
    candidate = SimpleNamespace(content=content, finish_reason=SimpleNamespace(name=finish))
    return SimpleNamespace(
        candidates=[] if block else [candidate],
        prompt_feedback=SimpleNamespace(block_reason=block) if block else None,
        usage_metadata=usage,
        model_version="fake-model",
    )


class FakeClient:
    """Stands in for `google.genai.Client`: only `models.generate_content` is used."""

    def __init__(self, replies: list[Any]) -> None:
        self.replies = list(replies)
        self.calls: list[dict[str, Any]] = []
        self.models = SimpleNamespace(generate_content=self._generate)

    def _generate(self, **kwargs: Any) -> Any:
        kwargs["contents"] = list(kwargs["contents"])  # snapshot: the advisor keeps appending
        self.calls.append(kwargs)
        return self.replies.pop(0)


def responses(client: FakeClient, n: int) -> dict[str, dict[str, Any]]:
    """Function responses sent in request `n`, keyed by call id."""
    parts = client.calls[n]["contents"][-1]["parts"]
    return {p["function_response"]["id"]: p["function_response"] for p in parts}


def advisor(client: Any, retriever: FakeRetriever | None = None, **kw: Any) -> Advisor:
    return Advisor(retriever or FakeRetriever(), client=client, make_filters=make_filters, **kw)


ASK = [{"role": "user", "content": "Tôi có 3 tỷ, muốn nhà gần biển Sơn Trà, 2 phòng ngủ"}]


def test_tool_loop_runs_tools_and_returns_cited_ids() -> None:
    retriever = FakeRetriever()
    first = reply(
        [
            text("Để tôi tìm."),
            call(
                "t1",
                "search_listings",
                query="gần biển",
                wards=["son tra"],
                max_price_vnd=3e9,
                min_bedrooms=2,
            ),
        ]
    )
    client = FakeClient(
        [first, reply([text("Có 2 căn: [mogi:111] 2,9 tỷ và [muaban:222] 2,5 tỷ, giá rao.")])]
    )
    out = advisor(client, retriever, model="m-test").answer(ASK)

    assert out.mode == "llm" and out.stop_reason == "end_turn"
    assert out.listing_ids == ["mogi:111", "muaban:222"]
    assert [r["listing_id"] for r in out.listings] == out.listing_ids
    assert out.dropped_citations == []
    assert out.usage["input_tokens"] == 20 and out.usage["cache_read_input_tokens"] == 14
    assert out.usage["thinking_tokens"] == 6
    assert out.model == "fake-model"

    query, filters, k = retriever.search_calls[0]
    assert query == "gần biển" and k == 6
    assert filters == {"wards": ("Sơn Trà",), "max_price_vnd": 3e9, "min_bedrooms": 2}

    # The second request carries the model's own turn unchanged (thought signatures live
    # there), then the matching function response.
    second = client.calls[1]["contents"]
    assert second[0] == {"role": "user", "parts": [{"text": ASK[0]["content"]}]}
    assert second[-2] is first.candidates[0].content
    assert second[-1]["role"] == "user"
    result = responses(client, 1)["t1"]
    assert result["name"] == "search_listings" and "error" not in result["response"]
    payload = result["response"]["result"]
    assert "mogi:111" in payload
    assert "contact_phone" not in payload and "0900000000" not in payload
    assert "x" * 700 not in payload  # long descriptions are cut


def test_request_shape() -> None:
    client = FakeClient([reply([text("Chào bạn.")])])
    advisor(client).answer(
        [
            {"role": "user", "content": "chào"},
            {"role": "assistant", "content": "Chào bạn"},
            {"role": "user", "content": "nhà Sơn Trà?"},
        ]
    )
    req = client.calls[0]
    assert req["model"] == DEFAULT_MODEL == "gemini-3.8-flash"
    assert [c["role"] for c in req["contents"]] == ["user", "model", "user"]
    config = req["config"]
    assert config["system_instruction"] == SYSTEM_PROMPT
    assert config["automatic_function_calling"] == {"disable": True}
    assert config["thinking_config"] == {"thinking_level": "LOW"}
    assert config["tools"] == [{"function_declarations": FUNCTION_DECLARATIONS}]
    assert {d["name"] for d in FUNCTION_DECLARATIONS} == {
        "search_listings",
        "market_stats",
        "get_listing",
        "list_wards",
    }
    assert all(d["parameters_json_schema"]["type"] == "object" for d in FUNCTION_DECLARATIONS)


def test_gemini_2_models_get_no_thinking_level() -> None:
    client = FakeClient([reply([text("ok")])])
    advisor(client, model="gemini-2.5-flash").answer(ASK)
    assert "thinking_config" not in client.calls[0]["config"]


def test_model_comes_from_env(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("DNPRICE_RAG_MODEL", "gemini-3.6-flash")
    assert advisor(FakeClient([])).model == "gemini-3.6-flash"
    assert advisor(FakeClient([]), model="explicit").model == "explicit"


def test_thought_parts_are_not_part_of_the_answer() -> None:
    client = FakeClient([reply([thought("suy nghĩ nội bộ"), text("Xin chào.")])])
    assert advisor(client).answer(ASK).text == "Xin chào."


def test_hallucinated_citation_is_dropped() -> None:
    client = FakeClient(
        [
            reply([call("t1", "search_listings", max_price_vnd=3e9)]),
            reply([text("Xem [mogi:111] và [mogi:999], hoặc [muaban:222, mogi:888].")]),
        ]
    )
    out = advisor(client).answer(ASK)
    assert out.listing_ids == ["mogi:111", "muaban:222"]
    assert out.dropped_citations == ["mogi:999", "mogi:888"]
    assert "999" not in out.text and "888" not in out.text
    assert "[mogi:111]" in out.text and "[muaban:222]" in out.text
    assert "  " not in out.text and " ," not in out.text


def test_citation_without_any_tool_call_is_dropped() -> None:
    client = FakeClient([reply([text("Căn [mogi:111] rất tốt.")])])
    out = advisor(client).answer(ASK)
    assert out.listing_ids == [] and out.dropped_citations == ["mogi:111"]
    assert "mogi:111" not in out.text


def test_get_listing_makes_an_id_citable_and_missing_ids_are_errors() -> None:
    client = FakeClient(
        [
            reply(
                [
                    call("a", "get_listing", listing_id="mogi:111"),
                    call("b", "get_listing", listing_id="nope:1"),
                    call("c", "list_wards"),
                    call("d", "market_stats", ward="hoa cuong", property_type="house"),
                ]
            ),
            reply([text("Tin [mogi:111] còn đó.")]),
        ]
    )
    out = advisor(client).answer(ASK)
    assert out.listing_ids == ["mogi:111"]
    results = responses(client, 1)
    assert "error" in results["b"]["response"]
    assert "Sơn Trà" in results["c"]["response"]["result"]
    assert "Hòa Cường" in results["d"]["response"]["result"]  # ward name was canonicalized


def test_unknown_ward_is_a_tool_error_the_model_can_fix() -> None:
    client = FakeClient(
        [reply([call("a", "search_listings", wards=["Atlantis"])]), reply([text("Xin lỗi.")])]
    )
    advisor(client).answer(ASK)
    assert "list_wards" in responses(client, 1)["a"]["response"]["error"]


@pytest.mark.parametrize("finish", ["SAFETY", "PROHIBITED_CONTENT", "RECITATION"])
def test_blocked_turn_never_runs_its_tools(finish: str) -> None:
    client = FakeClient([reply([call("a", "search_listings")], finish)])
    retriever = FakeRetriever()
    out = advisor(client, retriever).answer(ASK)
    assert out.stop_reason == "refusal" and "không thể" in out.text
    assert retriever.search_calls == []  # a blocked turn's tools never run
    assert len(client.calls) == 1


def test_blocked_prompt_is_a_refusal() -> None:
    out = advisor(FakeClient([reply([], block="SAFETY")])).answer(ASK)
    assert out.stop_reason == "refusal" and "không thể" in out.text


def test_max_tokens_never_runs_a_cut_off_tool_call() -> None:
    client = FakeClient([reply([text("Một phần"), call("a", "search_listings")], "MAX_TOKENS")])
    retriever = FakeRetriever()
    out = advisor(client, retriever).answer(ASK)
    assert out.stop_reason == "max_tokens" and out.text.startswith("Một phần")
    assert retriever.search_calls == []


def test_malformed_function_call_is_retried() -> None:
    client = FakeClient([reply([], "MALFORMED_FUNCTION_CALL"), reply([text("Xong.")])])
    assert advisor(client).answer(ASK).text == "Xong."
    assert len(client.calls) == 2


def test_iteration_cap() -> None:
    looping = reply([call("a", "list_wards")])
    client = FakeClient([looping] * 10)
    out = advisor(client, max_iterations=3).answer(ASK)
    assert out.stop_reason == "max_iterations" and len(client.calls) == 3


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


def test_without_a_key_the_advisor_goes_offline(monkeypatch: pytest.MonkeyPatch) -> None:
    for var in ("GEMINI_API_KEY", "GOOGLE_API_KEY", "GOOGLE_GENAI_USE_VERTEXAI"):
        monkeypatch.delenv(var, raising=False)
    out = Advisor(FakeRetriever(), make_filters=make_filters).answer(ASK)
    assert out.mode == "offline" and out.notice


@pytest.mark.parametrize(
    ("code", "message"), [(400, "API key not valid. Please pass a valid API key."), (403, "")]
)
def test_rejected_key_falls_back_offline(code: int, message: str) -> None:
    errors = pytest.importorskip("google.genai.errors")

    class Boom:
        def __init__(self) -> None:
            def generate(**_: Any) -> Any:
                raise errors.ClientError(code, {"error": {"code": code, "message": message}})

            self.models = SimpleNamespace(generate_content=generate)

    out = advisor(Boom()).answer(ASK)
    assert out.mode == "offline" and out.notice and "Gemini" in out.notice


def test_other_api_errors_are_not_hidden() -> None:
    errors = pytest.importorskip("google.genai.errors")

    class Boom:
        def __init__(self) -> None:
            def generate(**_: Any) -> Any:
                raise errors.ClientError(400, {"error": {"code": 400, "message": "bad request"}})

            self.models = SimpleNamespace(generate_content=generate)

    with pytest.raises(errors.ClientError):
        advisor(Boom()).answer(ASK)


def _api_error(code: int) -> Exception:
    errors = pytest.importorskip("google.genai.errors")
    cls = errors.ServerError if code >= 500 else errors.ClientError
    return cls(code, {"error": {"code": code, "message": "x"}})  # type: ignore[no-any-return]


class ScriptedClient:
    """Per-model scripts: each item is an exception to raise or a reply to return."""

    def __init__(self, scripts: dict[str, list[Any]]) -> None:
        self.scripts = scripts
        self.models_called: list[str] = []
        self.models = SimpleNamespace(generate_content=self._generate)

    def _generate(self, **kwargs: Any) -> Any:
        self.models_called.append(kwargs["model"])
        item = self.scripts[kwargs["model"]].pop(0)
        if isinstance(item, Exception):
            raise item
        return item


@pytest.mark.parametrize("code", [503, 429, 404, 500])
def test_transient_primary_error_uses_fallback_model(code: int) -> None:
    client = ScriptedClient({"big": [_api_error(code)], "small": [reply([text("ok")])]})
    out = advisor(client, model="big", fallback_model="small").answer(ASK)
    assert out.mode == "llm" and out.text == "ok"
    assert client.models_called == ["big", "small"]


def test_timeout_uses_fallback_model() -> None:
    client = ScriptedClient({"big": [TimeoutError()], "small": [reply([text("ok")])]})
    assert advisor(client, model="big", fallback_model="small").answer(ASK).mode == "llm"


def test_both_models_down_answers_offline_and_next_call_retries() -> None:
    client = ScriptedClient(
        {"big": [_api_error(503), _api_error(503)], "small": [_api_error(503), reply([text("ok")])]}
    )
    adv = advisor(client, model="big", fallback_model="small")
    out = adv.answer(ASK)
    assert out.mode == "offline" and out.notice and "quá tải" in out.notice
    assert adv.answer(ASK).mode == "llm"  # client was not disabled


def test_same_primary_and_fallback_is_tried_once() -> None:
    client = ScriptedClient({"big": [_api_error(503)]})
    out = advisor(client, model="big", fallback_model="big").answer(ASK)
    assert out.mode == "offline" and client.models_called == ["big"]


def test_non_api_exception_still_raises() -> None:
    client = ScriptedClient({"big": [KeyError("bug")], "small": []})
    with pytest.raises(KeyError):
        advisor(client, model="big", fallback_model="small").answer(ASK)


def test_fallback_model_comes_from_env(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("DNPRICE_RAG_FALLBACK_MODEL", "gemini-x")
    assert advisor(FakeClient([])).fallback_model == "gemini-x"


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
