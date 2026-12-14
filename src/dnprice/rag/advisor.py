"""The advisor: a Vietnamese Q&A layer over the listing retriever.

Flow (see `docs/rag.md`):

1. The model gets the conversation and four read-only tools (search, market stats, one listing,
   ward list). It decides what to look up; we run the tool against the retriever and send the
   result back. At most `max_iterations` rounds.
2. Every `[listing_id]` in the final text is checked against the ids the tools actually returned
   in this call. Unknown ids are removed and reported in `dropped_citations`.
3. With no Gemini API key (or no SDK installed) the same `answer()` falls back to a
   rule-based parser and a templated answer (`mode="offline"`).

The LLM is Google Gemini through the `google-genai` SDK (optional `rag` extra). The retriever is
injected (`RetrieverLike`), so this module never imports the search code, and the SDK is
imported only when a client is created. Requests are built from plain dicts, which the SDK
accepts, so the tests need no SDK.
"""

import importlib
import json
import logging
import os
import re
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any, Protocol

from dnprice.rag.query_parse import ParsedQuery, fold_same_length, format_vnd, parse_query

logger = logging.getLogger(__name__)

DEFAULT_MODEL = "gemini-3.8-flash"
MODEL_ENV = "DNPRICE_RAG_MODEL"
FALLBACK_MODEL = "gemini-3.5-flash-lite"
FALLBACK_MODEL_ENV = "DNPRICE_RAG_FALLBACK_MODEL"
TIMEOUT_ENV = "DNPRICE_RAG_TIMEOUT_S"
DEFAULT_TIMEOUT_S = 20.0  # per HTTP request; the SDK is told not to retry on its own
THINKING_LEVEL = "LOW"  # keep chat cheap and quick; Gemini 3 models accept a thinking level

MAX_ITERATIONS = 6
MAX_TOKENS = 4096
DEFAULT_K = 6
MAX_K = 10
_MAX_TEXT_CHARS = 600  # per string field sent to the model, to keep tool results small

_RULES = (
    "Trả lời bằng tiếng Việt, ngắn gọn, đi thẳng vào việc.",
    "Chỉ dùng dữ liệu do công cụ trả về. Không bịa tin, giá, diện tích hay địa chỉ. "
    "Muốn biết gì thì gọi công cụ.",
    "Mỗi tin được nhắc tới phải kèm mã trong ngoặc vuông, ví dụ [mogi:123456], đúng như công cụ "
    "trả về. Muốn nhắc lại một tin đã nói ở lượt trước, gọi get_listing để lấy lại dữ liệu "
    "rồi mới trích dẫn.",
    "Nếu không có tin nào phù hợp, nói thẳng như vậy rồi gợi ý nới ngân sách hoặc khu vực. "
    "Đừng đưa tin không phù hợp ra như thể nó phù hợp.",
    "Giá trong dữ liệu là giá rao của người bán, không phải định giá hay giá giao dịch. "
    "Nói rõ điều này khi bàn về giá.",
    "Không đảm bảo pháp lý hay tài chính, không hứa giá sẽ tăng. Với pháp lý, khuyên kiểm tra "
    "sổ và hồ sơ thực tế.",
    'Giá trong công cụ tính bằng đồng (VND). Khi viết cho người dùng, rút gọn thành "2,9 tỷ" '
    'hoặc "850 triệu".',
    'Khi người dùng nói "gần biển" hay một khu vực, dùng tên phường từ list_wards và từ khóa '
    "trong query; đừng khẳng định khoảng cách nếu dữ liệu không có.",
)
SYSTEM_PROMPT = (
    "Bạn là trợ lý tư vấn mua bất động sản tại Đà Nẵng, dựa trên dữ liệu tin rao đã thu thập.\n\n"
    "Quy tắc:\n" + "\n".join(f"- {rule}" for rule in _RULES) + "\n"
)

_WARD_PROP = {"type": "array", "items": {"type": "string"}}

# Tool specs (name, description, JSON Schema input). Sent to Gemini as FUNCTION_DECLARATIONS.
TOOLS: list[dict[str, Any]] = [
    {
        "name": "search_listings",
        "description": (
            "Tìm tin rao bán phù hợp. 'query' là từ khóa tự do (ví dụ 'gần biển', 'hẻm ô tô'); "
            "các bộ lọc là điều kiện cứng. Giá tính bằng đồng (VND), diện tích m². "
            "Trả về tối đa k tin, mỗi tin có listing_id."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "query": {"type": "string", "description": "Từ khóa tiếng Việt, có thể bỏ trống."},
                "property_type": {
                    "type": "string",
                    "enum": ["house", "apartment", "land", "villa", "shophouse", "other"],
                    "description": "house=nhà, apartment=căn hộ, land=đất, villa=biệt thự.",
                },
                "wards": {**_WARD_PROP, "description": "Tên phường/xã mới, lấy từ list_wards."},
                "min_price_vnd": {"type": "number", "description": "Giá tối thiểu, đồng."},
                "max_price_vnd": {"type": "number", "description": "Giá tối đa (ngân sách), đồng."},
                "min_area_m2": {"type": "number", "description": "Diện tích tối thiểu, m²."},
                "max_area_m2": {"type": "number", "description": "Diện tích tối đa, m²."},
                "min_bedrooms": {"type": "integer", "description": "Số phòng ngủ tối thiểu."},
                "min_floors": {"type": "integer", "description": "Số tầng tối thiểu."},
                "min_road_width_m": {"type": "number", "description": "Đường rộng tối thiểu, m."},
                "legal_status": {
                    "type": "string",
                    "description": "Tình trạng pháp lý; chỉ dùng khi người dùng nói rõ.",
                },
                "k": {"type": "integer", "description": f"Số tin tối đa, mặc định {DEFAULT_K}."},
            },
            "additionalProperties": False,
        },
    },
    {
        "name": "market_stats",
        "description": (
            "Thống kê giá rao (trung vị, phân vị, giá/m², số tin) theo phường và loại nhà. "
            "Bỏ trống một trường để lấy toàn thành phố."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "ward": {"type": "string", "description": "Tên phường/xã mới."},
                "property_type": {
                    "type": "string",
                    "enum": ["house", "apartment", "land", "villa", "shophouse", "other"],
                },
            },
            "additionalProperties": False,
        },
    },
    {
        "name": "get_listing",
        "description": "Lấy đầy đủ một tin theo listing_id đã gặp ở kết quả trước.",
        "input_schema": {
            "type": "object",
            "properties": {"listing_id": {"type": "string"}},
            "required": ["listing_id"],
            "additionalProperties": False,
        },
    },
    {
        "name": "list_wards",
        "description": "Danh sách tên phường/xã hợp lệ để dùng làm bộ lọc.",
        "input_schema": {"type": "object", "properties": {}, "additionalProperties": False},
    },
]

# Gemini function declarations, built from the same tool specs (`parameters_json_schema` takes
# plain JSON Schema).
FUNCTION_DECLARATIONS: list[dict[str, Any]] = [
    {
        "name": t["name"],
        "description": t["description"],
        "parameters_json_schema": t["input_schema"],
    }
    for t in TOOLS
]

# Finish reasons that mean the model would not (or may not) answer: never run its tool calls.
_BLOCKED = {"SAFETY", "PROHIBITED_CONTENT", "BLOCKLIST", "SPII", "RECITATION", "MODEL_ARMOR"}

REFUSAL_TEXT = (
    "Xin lỗi, tôi không thể trả lời câu hỏi này. Bạn có thể hỏi lại về ngân sách, khu vực "
    "hoặc loại nhà bạn quan tâm."
)
TRUNCATED_NOTE = "\n\n(Câu trả lời bị cắt do giới hạn độ dài; hãy hỏi lại cụ thể hơn.)"
INCOMPLETE_TEXT = (
    "Xin lỗi, tôi chưa tổng hợp xong câu trả lời trong số bước cho phép. "
    "Bạn thử hỏi lại ngắn gọn hơn hoặc nêu rõ ngân sách và khu vực."
)
DISCLAIMER = (
    "Lưu ý: giá là giá rao của người bán, không phải định giá; hãy kiểm tra pháp lý thực tế."
)

# Keys never sent to the model or returned to the caller, in case a row ever carries them.
_PRIVATE_KEY = re.compile(r"phone|contact|email|zalo|seller|owner|sdt|hotline", re.IGNORECASE)
_BRACKET = re.compile(r"\[([^\[\]\n]+)\]")
_ID_PREFIX = re.compile(r"^(?:listing_id|id)\s*[:=]\s*", re.IGNORECASE)


class RetrieverLike(Protocol):
    """What the advisor needs from `dnprice.rag.search.Retriever`."""

    def search_listings(
        self, query: str | None, filters: Any, k: int = 8
    ) -> list[dict[str, Any]]: ...

    def market_stats(self, ward: str | None, property_type: str | None) -> dict[str, Any]: ...

    def get_listing(self, listing_id: str) -> dict[str, Any] | None: ...

    def wards(self) -> list[str]: ...


@dataclass
class AdvisorAnswer:
    text: str
    listing_ids: list[str] = field(default_factory=list)  # validated citations, in order
    listings: list[dict[str, Any]] = field(default_factory=list)  # the cited listings
    dropped_citations: list[str] = field(default_factory=list)
    mode: str = "llm"  # "llm" or "offline"
    model: str | None = None
    usage: dict[str, int] = field(default_factory=dict)
    stop_reason: str | None = None
    notice: str | None = None  # why the advisor went offline, or other caller-facing remark


def _default_make_filters(**kwargs: Any) -> Any:
    # Looked up at call time so this module does not depend on search.py being importable.
    return importlib.import_module("dnprice.rag.search").SearchFilters(**kwargs)


def _strip_private(row: Mapping[str, Any]) -> dict[str, Any]:
    return {k: v for k, v in row.items() if not _PRIVATE_KEY.search(str(k))}


def _shorten(row: Mapping[str, Any]) -> dict[str, Any]:
    out: dict[str, Any] = {}
    for key, value in row.items():
        if isinstance(value, str) and len(value) > _MAX_TEXT_CHARS:
            value = value[:_MAX_TEXT_CHARS] + "…"
        out[key] = value
    return out


def _dumps(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, default=str)


def _is_transient_failure(exc: BaseException) -> bool:
    """True for a model that is overloaded, rate limited, gone or too slow (not a bug)."""
    try:
        import httpx
        from google.genai import errors
    except ImportError:
        return False
    if isinstance(exc, errors.APIError):
        code = exc.code if isinstance(exc.code, int) else 0
        return code >= 500 or code in (404, 408, 429)
    return isinstance(exc, httpx.TransportError | TimeoutError)


def _is_auth_failure(exc: BaseException) -> bool:
    """True when Gemini rejected the API key (missing, invalid or not allowed)."""
    try:
        from google.genai import errors
    except ImportError:
        return False
    if not isinstance(exc, errors.APIError):
        return False
    if exc.code in (401, 403):
        return True
    # An invalid key comes back as 400 INVALID_ARGUMENT with "API key not valid".
    return exc.code == 400 and "api key" in f"{exc.message or ''} {exc}".lower()


def validate_citations(text: str, allowed: Mapping[str, Any]) -> tuple[str, list[str], list[str]]:
    """Keep only `[id]` citations whose id is in `allowed`.

    Returns (cleaned text, cited ids in first-seen order, dropped ids). A bracket counts as a
    citation attempt when it has no spaces and contains a digit ("[mogi:1]", "[3]"); ordinary
    bracketed words are left alone. "[a, b]" is split and each id checked on its own.
    """
    cited: list[str] = []
    dropped: list[str] = []

    def fix(match: re.Match[str]) -> str:
        tokens = [t.strip() for t in re.split(r"[,;]", match.group(1))]
        tokens = [_ID_PREFIX.sub("", t) for t in tokens if t]
        if not tokens or not all(" " not in t and any(c.isdigit() for c in t) for t in tokens):
            return match.group(0)
        kept = [t for t in tokens if t in allowed]
        for t in tokens:
            if t in allowed:
                if t not in cited:
                    cited.append(t)
            elif t not in dropped:
                dropped.append(t)
        return f"[{', '.join(kept)}]" if kept else ""

    cleaned = _BRACKET.sub(fix, text)
    if dropped:
        cleaned = re.sub(r"[ \t]+([.,;:!?])", r"\1", cleaned)
        cleaned = re.sub(r"[ \t]{2,}", " ", cleaned)
        cleaned = "\n".join(line.rstrip() for line in cleaned.splitlines()).strip()
    return cleaned, cited, dropped


BUSY_REASON = "Mô hình AI đang quá tải, đang trả lời ở chế độ ngoại tuyến"


def _http_options() -> Any:
    """Bounded HTTP time: one attempt per call, so a dead model fails in seconds, not minutes."""
    from google.genai import types

    try:
        seconds = float(os.environ.get(TIMEOUT_ENV) or DEFAULT_TIMEOUT_S)
    except ValueError:
        seconds = DEFAULT_TIMEOUT_S
    if seconds <= 0:
        seconds = DEFAULT_TIMEOUT_S
    return types.HttpOptions(
        timeout=int(seconds * 1000), retry_options=types.HttpRetryOptions(attempts=1)
    )


class Advisor:
    def __init__(
        self,
        retriever: RetrieverLike,
        client: Any = None,
        model: str | None = None,
        make_filters: Callable[..., Any] | None = None,
        *,
        max_iterations: int = MAX_ITERATIONS,
        max_tokens: int = MAX_TOKENS,
        offline: bool = False,
        fallback_model: str | None = None,
    ) -> None:
        self.retriever = retriever
        self.model = model or os.environ.get(MODEL_ENV) or DEFAULT_MODEL
        self.fallback_model = fallback_model or os.environ.get(FALLBACK_MODEL_ENV) or FALLBACK_MODEL
        self.make_filters = make_filters or _default_make_filters
        self.max_iterations = max_iterations
        self.max_tokens = max_tokens
        self._client = client
        self._client_tried = client is not None or offline
        self._offline_reason: str | None = "Chế độ ngoại tuyến được chọn" if offline else None

    # ------------------------------------------------------------------ public

    def answer(self, messages: Sequence[Mapping[str, Any]]) -> AdvisorAnswer:
        """Answer the last user message of a conversation (`[{"role": ..., "content": ...}]`)."""
        convo = _check_messages(messages)
        client = self._get_client()
        if client is None:
            return self._answer_offline(convo, self._offline_reason)
        try:
            try:
                return self._answer_llm(client, convo, self.model)
            except Exception as exc:
                if not _is_transient_failure(exc):
                    raise
                logger.warning("model %s unavailable: %s", self.model, type(exc).__name__)
                if not self.fallback_model or self.fallback_model == self.model:
                    raise
            return self._answer_llm(client, convo, self.fallback_model)
        except Exception as exc:
            if _is_auth_failure(exc):
                self._client = None
                self._offline_reason = "Khóa API Gemini không hợp lệ"
                logger.warning("advisor falling back to offline mode: %s", type(exc).__name__)
                return self._answer_offline(convo, self._offline_reason)
            if _is_transient_failure(exc):  # this request only: the next one tries the LLM again
                logger.warning("advisor answering offline for one request: %s", type(exc).__name__)
                return self._answer_offline(convo, BUSY_REASON)
            raise

    # --------------------------------------------------------------- llm mode

    def _get_client(self) -> Any:
        if self._client is None and not self._client_tried:
            self._client_tried = True
            try:
                from google import genai

                # The key comes from the environment (GEMINI_API_KEY or GOOGLE_API_KEY).
                # Nothing is hardcoded here. With no key, Client() raises ValueError.
                self._client = genai.Client(http_options=_http_options())
            except ImportError:
                self._offline_reason = "Chưa cài thư viện google-genai (uv sync --extra rag)"
            except Exception as exc:  # no key or a bad configuration
                self._offline_reason = f"Chưa có khóa API Gemini ({type(exc).__name__})"
        return self._client

    def _config(self, model: str) -> dict[str, Any]:
        config: dict[str, Any] = {
            "system_instruction": SYSTEM_PROMPT,
            "tools": [{"function_declarations": FUNCTION_DECLARATIONS}],
            # We run the tools ourselves, so citations can be checked against what they returned.
            "automatic_function_calling": {"disable": True},
            "max_output_tokens": self.max_tokens,
        }
        if not model.startswith("gemini-2"):  # 2.x models take a budget, not a level
            config["thinking_config"] = {"thinking_level": THINKING_LEVEL}
        return config

    def _request(self, client: Any, contents: list[Any], model: str) -> Any:
        return client.models.generate_content(
            model=model, contents=list(contents), config=self._config(model)
        )

    def _answer_llm(self, client: Any, history: list[dict[str, Any]], model: str) -> AdvisorAnswer:
        contents: list[Any] = [_to_content(m) for m in history]
        seen: dict[str, dict[str, Any]] = {}
        usage: dict[str, int] = {}
        model_used = model

        def finish(text: str, stop: str | None) -> AdvisorAnswer:
            cleaned, cited, dropped = validate_citations(text, seen)
            return AdvisorAnswer(
                text=cleaned,
                listing_ids=cited,
                listings=[seen[i] for i in cited],
                dropped_citations=dropped,
                mode="llm",
                model=model_used,
                usage=usage,
                stop_reason=stop,
            )

        for _ in range(self.max_iterations):
            response = self._request(client, contents, model)
            _add_usage(usage, getattr(response, "usage_metadata", None))
            model_used = str(getattr(response, "model_version", None) or model_used)

            feedback = getattr(response, "prompt_feedback", None)
            if feedback is not None and getattr(feedback, "block_reason", None):
                return finish(REFUSAL_TEXT, "refusal")
            candidates = list(getattr(response, "candidates", None) or [])
            if not candidates:
                return finish(REFUSAL_TEXT, "refusal")
            candidate = candidates[0]
            stop = _enum_name(getattr(candidate, "finish_reason", None))
            content = getattr(candidate, "content", None)
            parts = list(getattr(content, "parts", None) or [])

            # Check the finish reason before reading parts: a blocked or cut-off turn can hold
            # a half-written function call, which must never be executed.
            if stop in _BLOCKED:
                return finish(REFUSAL_TEXT, "refusal")
            if stop == "MAX_TOKENS":
                return finish(_text_of(parts) + TRUNCATED_NOTE, "max_tokens")
            if stop == "MALFORMED_FUNCTION_CALL":
                continue  # ask again; counts toward max_iterations

            calls = [p.function_call for p in parts if getattr(p, "function_call", None)]
            if calls:
                # Send the model's turn back unchanged: it carries thought signatures that
                # Gemini needs to continue a function-calling turn.
                contents.append(content)
                contents.append(
                    {"role": "user", "parts": [self._tool_result(c, seen) for c in calls]}
                )
                continue
            return finish(_text_of(parts), "end_turn")

        return finish(INCOMPLETE_TEXT, "max_iterations")

    # ------------------------------------------------------------------ tools

    def _tool_result(self, call: Any, seen: dict[str, dict[str, Any]]) -> dict[str, Any]:
        """A `function_response` part. Payloads go as JSON text under "result" (or "error")."""
        response: dict[str, Any]
        try:
            payload = self._run_tool(str(call.name), dict(call.args or {}), seen)
            response = {"result": _dumps(payload)}
        except _ToolError as exc:
            response = {"error": str(exc)}
        except Exception as exc:
            logger.warning("tool %s failed: %s", call.name, exc)
            response = {"error": f"Lỗi công cụ ({type(exc).__name__})."}
        part: dict[str, Any] = {"name": str(call.name), "response": response}
        if getattr(call, "id", None):
            part["id"] = call.id
        return {"function_response": part}

    def _run_tool(self, name: str, args: dict[str, Any], seen: dict[str, dict[str, Any]]) -> Any:
        if name == "search_listings":
            return self._search(args, seen)
        if name == "market_stats":
            ward = args.get("ward")
            if ward:
                ward = self._canonical_ward(str(ward))
            return self.retriever.market_stats(ward or None, args.get("property_type") or None)
        if name == "get_listing":
            row = self.retriever.get_listing(str(args.get("listing_id", "")))
            if row is None:
                raise _ToolError("Không tìm thấy tin với listing_id này.")
            return _shorten(_remember(row, seen))
        if name == "list_wards":
            return self.retriever.wards()
        raise _ToolError(f"Không có công cụ tên {name}.")

    def _search(self, args: dict[str, Any], seen: dict[str, dict[str, Any]]) -> Any:
        args = dict(args)
        query = args.pop("query", None) or None
        k = max(1, min(int(args.pop("k", DEFAULT_K) or DEFAULT_K), MAX_K))
        if args.get("wards"):
            args["wards"] = tuple(self._canonical_ward(str(w)) for w in args["wards"])
        kwargs = {key: value for key, value in args.items() if value not in (None, "", [])}
        rows = self.retriever.search_listings(query, self.make_filters(**kwargs), k=k)
        shown = [_shorten(_remember(row, seen)) for row in rows]
        return {"count": len(shown), "listings": shown}

    def _canonical_ward(self, name: str) -> str:
        wanted = fold_same_length(name).strip()
        names = self.retriever.wards()
        for ward in names:
            if ward == name or fold_same_length(ward).strip() == wanted:
                return ward
        raise _ToolError(f"Phường '{name}' không có trong dữ liệu. Gọi list_wards để xem tên đúng.")

    # ----------------------------------------------------------- offline mode

    def _answer_offline(
        self, history: list[dict[str, Any]], reason: str | None = None
    ) -> AdvisorAnswer:
        wards = self.retriever.wards()
        user_texts = [str(m["content"]) for m in history if m["role"] == "user"]
        parsed = parse_query(user_texts[-1], wards)
        for earlier in reversed(user_texts[:-1]):  # follow-ups inherit earlier constraints
            parsed = parsed.merged_over(parse_query(earlier, wards))

        notice = (reason + "; " if reason else "") + "trả lời theo luật đơn giản, chưa dùng mô hình"
        if not parsed.has_constraints():  # keywords alone are too vague to search blindly
            return AdvisorAnswer(
                text="Bạn cho tôi biết ngân sách, khu vực và loại nhà (ví dụ: 'nhà 3 tỷ ở Sơn Trà, "
                "2 phòng ngủ') để tôi tìm giúp nhé.",
                mode="offline",
                notice=notice,
            )

        filters = self.make_filters(**parsed.filter_kwargs())
        rows = [
            _strip_private(r) for r in self.retriever.search_listings(parsed.query, filters, k=5)
        ]
        rows = [r for r in rows if r.get("listing_id")]
        return AdvisorAnswer(
            text=_offline_text(parsed, rows),
            listing_ids=[str(r["listing_id"]) for r in rows],
            listings=rows,
            mode="offline",
            notice=notice,
        )


class _ToolError(Exception):
    """A problem the model can fix by calling again; sent back as an "error" response."""


def _remember(row: Mapping[str, Any], seen: dict[str, dict[str, Any]]) -> dict[str, Any]:
    clean = _strip_private(row)
    listing_id = clean.get("listing_id")
    if listing_id:
        seen[str(listing_id)] = clean
    return clean


def _check_messages(messages: Sequence[Mapping[str, Any]]) -> list[dict[str, Any]]:
    if not messages:
        raise ValueError("messages must not be empty")
    convo = [{"role": m["role"], "content": m["content"]} for m in messages]
    if any(m["role"] not in ("user", "assistant") for m in convo):
        raise ValueError("roles must be 'user' or 'assistant'")
    if convo[-1]["role"] != "user":
        raise ValueError("the last message must come from the user")
    return convo


def _to_content(message: Mapping[str, Any]) -> dict[str, Any]:
    role = "model" if message["role"] == "assistant" else "user"
    return {"role": role, "parts": [{"text": str(message["content"])}]}


def _text_of(parts: Sequence[Any]) -> str:
    # Thought summaries (part.thought) are reasoning, not the answer.
    return "".join(
        str(p.text) for p in parts if getattr(p, "text", None) and not getattr(p, "thought", False)
    ).strip()


def _enum_name(value: Any) -> str | None:
    if value is None:
        return None
    return str(getattr(value, "name", value))


_USAGE_FIELDS = {
    "prompt_token_count": "input_tokens",
    "candidates_token_count": "output_tokens",
    "thoughts_token_count": "thinking_tokens",
    "cached_content_token_count": "cache_read_input_tokens",
}


def _add_usage(total: dict[str, int], usage: Any) -> None:
    if usage is None:
        return
    for source, key in _USAGE_FIELDS.items():
        total[key] = total.get(key, 0) + int(getattr(usage, source, 0) or 0)


def _first(row: Mapping[str, Any], *names: str) -> Any:
    for name in names:
        if row.get(name) not in (None, ""):
            return row[name]
    return None


def _number(value: Any) -> str:
    return f"{float(value):g}"


def _offline_text(parsed: ParsedQuery, rows: list[dict[str, Any]]) -> str:
    wanted: list[str] = []
    if parsed.property_type:
        wanted.append(_TYPE_NAMES.get(parsed.property_type, parsed.property_type))
    if parsed.wards:
        wanted.append("tại " + ", ".join(parsed.wards))
    if parsed.min_bedrooms:
        wanted.append(f"từ {parsed.min_bedrooms} phòng ngủ")
    if parsed.min_floors:
        wanted.append(f"từ {parsed.min_floors} tầng")
    if parsed.max_price_vnd:
        wanted.append(f"giá tối đa {format_vnd(parsed.max_price_vnd)}")
    if parsed.min_price_vnd:
        wanted.append(f"giá từ {format_vnd(parsed.min_price_vnd)}")
    if parsed.min_area_m2:
        wanted.append(f"từ {_number(parsed.min_area_m2)} m²")
    if parsed.max_area_m2:
        wanted.append(f"tối đa {_number(parsed.max_area_m2)} m²")
    criteria = ", ".join(wanted) if wanted else "theo từ khóa của bạn"

    if not rows:
        return (
            f"Tôi không tìm thấy tin nào {criteria}. Bạn thử nới ngân sách, "
            f"bỏ bớt điều kiện hoặc chọn khu vực lân cận. {DISCLAIMER}"
        )
    lines = [f"Tôi tìm được {len(rows)} tin {criteria}:"]
    for i, row in enumerate(rows, 1):
        bits = [format_vnd(_first(row, "price_vnd", "price"))]
        if (area := _first(row, "area_m2", "area")) is not None:
            bits.append(f"{_number(area)} m²")
        if (beds := _first(row, "bedrooms")) is not None:
            bits.append(f"{_number(beds)} phòng ngủ")
        if ward := _first(row, "ward_new", "ward"):
            bits.append(str(ward))
        title = _first(row, "title")
        head = f"{i}. [{row['listing_id']}]" + (f" {str(title)[:80]}" if title else "")
        lines.append(f"{head} — " + ", ".join(bits))
    lines.append(DISCLAIMER)
    return "\n".join(lines)


_TYPE_NAMES = {
    "house": "nhà",
    "apartment": "căn hộ",
    "land": "đất",
    "villa": "biệt thự",
    "shophouse": "shophouse",
    "other": "bất động sản khác",
}
