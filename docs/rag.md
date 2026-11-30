# RAG budget advisor: LLM layer

For `plan.md` §8 (post-core extensions). Code: `src/dnprice/rag/advisor.py` and `query_parse.py`. Retrieval (`search.py`, `store.py`, `bm25.py`) is a separate piece; the advisor only sees it through the `RetrieverLike` protocol, so either side can change on its own.

Example question: "Tôi có 3 tỷ, muốn nhà gần biển Sơn Trà, 2 phòng ngủ, nên xem căn nào?"

## Flow

```
user messages ──► Advisor.answer()
                    │
        credentials? ├─ no ──► offline mode (rules + template), mode="offline"
                    │
                    ▼ yes
        model call (system prompt + 4 tools)  ◄──┐
                    │ stop_reason                │ tool results
                    ├─ tool_use ──► run tools ───┘   (at most 6 rounds)
                    ├─ refusal / max_tokens ──► stop, never run a half-written tool call
                    └─ end_turn ──► validate [listing_id] citations ──► AdvisorAnswer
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

Schemas use `strict: true` with `additionalProperties: false`. `tool_choice` stays on auto because forcing a tool returns a 400 on this model; the system prompt tells the model to use the tools instead.

## Citation validation

The system prompt asks for every listing to be cited as `[listing_id]`. After the final answer, `validate_citations` checks each bracketed id against the listings the tools returned **in this call**:

- known id: kept, and the row goes into `AdvisorAnswer.listings`
- unknown id (hallucinated, or only seen in an old turn): removed from the text and listed in `dropped_citations`
- a bracket counts as a citation attempt only when it has no spaces and contains a digit, so `[lưu ý]` is left alone; `[a, b]` is split and checked per id

Ids cited in earlier assistant turns are not trusted, because the caller supplies the history as plain text. The prompt tells the model to call `get_listing` before re-citing one. The caller should show `dropped_citations` in logs, and if it is ever non-empty often, tighten the prompt.

## Offline mode

With no SDK (`anthropic` not installed) or no credentials, `answer()` still works and returns `mode="offline"` with a `notice` saying why. `query_parse.py` reads the question with rules:

- money: "3 tỷ", "2,5 tỷ", "800 triệu", "3 tỷ rưỡi", "3 tỷ 500 triệu"; "dưới/tối đa" is a ceiling, "trên/từ" a floor, "từ X đến Y" a range, a bare amount ("tôi có 3 tỷ") is a ceiling
- type: căn hộ/chung cư, đất/đất nền, biệt thự, shophouse, nhà. "nhà" is a house only with a house qualifier ("nhà phố", "nhà riêng", "nhà mặt tiền", "nhà hẻm/kiệt", "nhà 3 tầng") or, when bare, in a search question (a ward or a price/area/room filter was found, and no how-to word such as "giấy tờ", "thủ tục"). "nhà đất" is generic and sets no type; "nhà đầu tư", "nhà hàng" etc. are ignored.
- ward: names from `retriever.wards()`, accent-insensitive, longest name first
- "N phòng ngủ" / "N pn" (digits or "hai", "ba"), "N tầng", "trên/dưới N m²"
- a follow-up question inherits the filters of earlier user messages

Then it calls `search_listings` (top 5) and fills a fixed Vietnamese template. If nothing is found it says so. If the question has no filter at all it asks for budget, area and type instead of searching blindly. This is a fallback, not a smaller version of the LLM mode: no "near the sea" reasoning, only keyword text.

Credential detection: `anthropic.Anthropic()` does not fail without a key; the first request raises. The advisor catches that (and `AuthenticationError`) and switches to offline for the rest of its life.

## Model and cost

- Default model `claude-opus-5-5`, override with env `DNPRICE_RAG_MODEL` or `Advisor(model=...)`. The Claude API docs available when this was written (2026-11-17) list it at about $4 per million input tokens and $20 per million output; `claude-sonnet-5-5` is about half that. Check the current price list before budgeting.
- Thinking cannot be turned off on this model, so `thinking` is omitted and `output_config={"effort": "low"}` keeps chat answers short and cheap.
- The system prompt and tools are identical on every request and carry one `cache_control` breakpoint, so repeat requests read them from cache (`usage["cache_read_input_tokens"]` shows it).
- A question usually takes 2 to 4 model calls (search, maybe stats, answer). Each tool result is small: at most 10 rows, strings cut to 600 characters.
- Refusal fallback is on server-side (`betas=["server-side-fallback-2026-07-01"]`, `fallbacks="default"`). If the whole chain refuses, the answer is a short polite refusal. If the answer is cut by `max_tokens`, it says so and no half-written tool call is run.

## Privacy

- Only Silver rows that went through the scrubber (`dnprice.ingest.pii`) are ever in the retriever, so the model sees listing text with contact details already removed.
- The advisor also drops any field whose name looks like contact data (`phone`, `contact`, `email`, `zalo`, `seller`, `owner`, ...) before a row reaches the model or the caller. This is a second lock, not the first.
- Nothing is sent that the user did not type, other than retrieved listings. Conversation text goes to the Anthropic API; do not feed it anything private. Credentials are read from the environment and never stored in the repo.

## How to run

```
uv sync --extra rag                 # installs the anthropic SDK; a plain `uv sync` does not
export ANTHROPIC_API_KEY=...        # or: ant auth login
export DNPRICE_RAG_MODEL=claude-opus-5-5   # optional
```

```python
from dnprice.rag.advisor import Advisor

advisor = Advisor(retriever)  # retriever: dnprice.rag.search.Retriever
answer = advisor.answer(
    [{"role": "user", "content": "Tôi có 3 tỷ, muốn nhà gần biển Sơn Trà, 2 phòng ngủ"}]
)
print(answer.mode, answer.text, answer.listing_ids, answer.dropped_citations)
```

`Advisor(retriever, offline=True)` forces offline mode (useful in tests and demos). Tests use a fake retriever and a fake client, so no key and no network: `uv run pytest tests/test_rag_advisor.py`. The offline and parser tests run in the default CI; the one test that needs the SDK skips without it.
