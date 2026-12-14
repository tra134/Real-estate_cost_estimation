# RAG budget advisor: LLM layer

For `plan.md` §8 (post-core extensions). Code: `src/dnprice/rag/advisor.py` and `query_parse.py`. Retrieval (`search.py`, `store.py`, `bm25.py`) is a separate piece; the advisor only sees it through the `RetrieverLike` protocol, so either side can change on its own.

Example question: "Tôi có 3 tỷ, muốn nhà gần biển Sơn Trà, 2 phòng ngủ, nên xem căn nào?"

## Flow

```
user messages ──► Advisor.answer()
                    │
       Gemini key?  ├─ no ──► offline mode (rules + template), mode="offline"
                    │
                    ▼ yes
        Gemini call (system instruction + 4 functions)  ◄──┐
                    │ finish_reason / parts                │ function responses
                    ├─ function_call parts ──► run tools ──┘   (at most 6 rounds)
                    ├─ blocked / MAX_TOKENS ──► stop, never run a half-written call
                    └─ text ──► validate [listing_id] citations ──► AdvisorAnswer
```

The model decides what to look up; our code runs the lookups against the retriever and sends back the rows. The model never sees the database, only what the tools return.

## Tools

All read-only. Prices are in VND, areas in m².

| Tool | Does | Notes |
|---|---|---|
| `search_listings` | `query` (free text) plus hard filters: type, wards, price, area, bedrooms, floors, road width, legal status, `k` | Ward names are matched ignoring accents against `wards()`; an unknown ward comes back as an error the model can fix. `k` is capped at 10 |
| `market_stats` | median and spread of asking prices by ward and type | Passed straight to the retriever |
| `get_listing` | one full listing by `listing_id` | Also the way to re-cite a listing from an earlier turn |
| `list_wards` | valid ward names | |

The tools are sent as Gemini function declarations with `parameters_json_schema` (plain JSON Schema). Automatic function calling is turned off: our code runs every call, so citations can be checked against what the tools really returned. Function calling mode stays on auto; the system instruction tells the model to use the tools. A model turn with function calls is sent back unchanged, because it carries the thought signatures Gemini needs to continue the turn. Tool output goes back as `{"result": <json text>}`, or `{"error": ...}` for a problem the model can fix (such as an unknown ward).

## Citation validation

The system prompt asks for every listing to be cited as `[listing_id]`. After the final answer, `validate_citations` checks each bracketed id against the listings the tools returned **in this call**:

- known id: kept, and the row goes into `AdvisorAnswer.listings`
- unknown id (hallucinated, or only seen in an old turn): removed from the text and listed in `dropped_citations`
- a bracket counts as a citation attempt only when it has no spaces and contains a digit, so `[lưu ý]` is left alone; `[a, b]` is split and checked per id

Ids cited in earlier assistant turns are not trusted, because the caller supplies the history as plain text. The prompt tells the model to call `get_listing` before re-citing one. The caller should show `dropped_citations` in logs, and if it is ever non-empty often, tighten the prompt.

## Offline mode

With no SDK (`google-genai` not installed) or no API key, `answer()` still works and returns `mode="offline"` with a `notice` saying why. `query_parse.py` reads the question with rules:

- money: "3 tỷ", "2,5 tỷ", "800 triệu", "3 tỷ rưỡi", "3 tỷ 500 triệu"; "dưới/tối đa" is a ceiling, "trên/từ" a floor, "từ X đến Y" a range, a bare amount ("tôi có 3 tỷ") is a ceiling
- type: căn hộ/chung cư, đất/đất nền, biệt thự, shophouse, nhà. "nhà" is a house only with a house qualifier ("nhà phố", "nhà riêng", "nhà mặt tiền", "nhà hẻm/kiệt", "nhà 3 tầng") or, when bare, in a search question (a ward or a price/area/room filter was found, and no how-to word such as "giấy tờ", "thủ tục"). "nhà đất" is generic and sets no type; "nhà đầu tư", "nhà hàng" etc. are ignored.
- ward: names from `retriever.wards()`, accent-insensitive, longest name first
- "N phòng ngủ" / "N pn" (digits or "hai", "ba"), "N tầng", "trên/dưới N m²"
- a follow-up question inherits the filters of earlier user messages

Then it calls `search_listings` (top 5) and fills a fixed Vietnamese template. If nothing is found it says so. If the question has no filter at all it asks for budget, area and type instead of searching blindly. This is a fallback, not a smaller version of the LLM mode: no "near the sea" reasoning, only keyword text.

Key detection: `genai.Client()` raises `ValueError` when neither `GEMINI_API_KEY` nor `GOOGLE_API_KEY` is set, and the advisor goes offline. A key the API rejects (HTTP 401/403, or 400 "API key not valid") also switches it offline for the rest of its life.

Overload and outages do not disable the client. A transient error (HTTP 5xx, 429 rate limit, 404 model gone, 408, a timeout or a connection error) on the main model makes the advisor retry the same answer once with the fallback model. If that fails too, that one request is answered in offline mode with the notice "Mô hình AI đang quá tải, đang trả lời ở chế độ ngoại tuyến", and the next request tries the LLM again. `AdvisorAnswer.model` is the model that really answered. Other API errors (for example a 400 bad request) and programming errors are raised, not hidden.

## Model and cost

- Provider: Google Gemini through the `google-genai` SDK (switched from Claude on 2026-11-30 at the owner's request).
- Default model `gemini-3.8-flash` (stable since September 2026 per the Gemini API docs), override with env `DNPRICE_RAG_MODEL` or `Advisor(model=...)`. Check the current model list and price page before budgeting.
- Fallback model `gemini-3.5-flash-lite` (env `DNPRICE_RAG_FALLBACK_MODEL`, or `Advisor(fallback_model=...)`; empty or equal to the main model means no fallback). In a live test `gemini-3.8-flash` and `3.7-flash` answered 503 (high demand), the lite model answered in about 4 s, and `gemini-2.5-flash` was 404 for new users.
- Time limit: each HTTP request times out after `DNPRICE_RAG_TIMEOUT_S` seconds (default 20) and the SDK is set to one attempt (no hidden retries), so a failing model costs at most about 20 s before the fallback.
- `thinking_config={"thinking_level": "LOW"}` keeps chat answers quick and cheap. It is left out for `gemini-2*` models, which take a thinking budget instead.
- A question usually takes 2 to 4 model calls (search, maybe stats, answer). Each tool result is small: at most 10 rows, strings cut to 600 characters. `usage` sums `input_tokens`, `output_tokens`, `thinking_tokens` and `cache_read_input_tokens` (Gemini's implicit cache) over the calls.
- A blocked prompt or a blocked answer (`SAFETY`, `PROHIBITED_CONTENT`, `RECITATION`, ...) becomes a short polite refusal and no function call from that turn runs. If the answer is cut by `MAX_TOKENS`, it says so. A `MALFORMED_FUNCTION_CALL` is retried within the round limit.

## Privacy

- Only Silver rows that went through the scrubber (`dnprice.ingest.pii`) are ever in the retriever, so the model sees listing text with contact details already removed.
- The advisor also drops any field whose name looks like contact data (`phone`, `contact`, `email`, `zalo`, `seller`, `owner`, ...) before a row reaches the model or the caller. This is a second lock, not the first.
- Nothing is sent that the user did not type, other than retrieved listings. Conversation text goes to the Gemini API; do not feed it anything private. On the free tier Google may use prompts and answers to improve its products, so use a paid (billing-enabled) key before real users type into it. Credentials are read from the environment and never stored in the repo.

## How to run

```
uv sync --extra rag                 # installs google-genai; a plain `uv sync` does not
export GEMINI_API_KEY=...           # from https://aistudio.google.com/apikey
export DNPRICE_RAG_MODEL=gemini-3.8-flash  # optional
export DNPRICE_RAG_FALLBACK_MODEL=gemini-3.5-flash-lite  # optional
export DNPRICE_RAG_TIMEOUT_S=20            # optional, seconds per request
```

```python
from dnprice.rag.advisor import Advisor

advisor = Advisor(retriever)  # retriever: dnprice.rag.search.Retriever
answer = advisor.answer(
    [{"role": "user", "content": "Tôi có 3 tỷ, muốn nhà gần biển Sơn Trà, 2 phòng ngủ"}]
)
print(answer.mode, answer.text, answer.listing_ids, answer.dropped_citations)
```

`Advisor(retriever, offline=True)` forces offline mode (useful in tests and demos). Tests use a fake retriever and a fake client, so no key and no network: `uv run pytest tests/test_rag_advisor.py`. The offline and parser tests run in the default CI; the tests that need the SDK (rejected key, API errors, fallback) skip without it.
