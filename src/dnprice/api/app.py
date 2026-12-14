"""FastAPI app: data is loaded once when the app is created, so a restart reloads it."""

import importlib
import json
import os
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from types import ModuleType
from typing import Any, Literal

from fastapi import FastAPI, HTTPException, Query, Request, Response
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles

from dnprice.api import detail as listing_detail
from dnprice.api import listings as listing_cards
from dnprice.api import market, trend
from dnprice.api.limits import (
    CACHE_SIZE_ENV,
    CLIENT_IP_HEADER_ENV,
    DEFAULT_CACHE_SIZE,
    DEFAULT_RATE_CHAT,
    DEFAULT_RATE_DEFAULT,
    RATE_CHAT_ENV,
    RATE_DEFAULT_ENV,
    LRUCache,
    RateLimitMiddleware,
    TokenBucketLimiter,
    env_int,
)
from dnprice.api.ops import OpsPaths, ops_summary
from dnprice.api.schemas import (
    ChatRequest,
    ChatResponse,
    ListingDetail,
    ListingPropertyType,
    ListingsResponse,
    MarketTrendResponse,
    PredictRequest,
    PredictResponse,
    TrendPoint,
    WardMarket,
)
from dnprice.parse.common import fold
from dnprice.rag.advisor import Advisor
from dnprice.rag.search import Retriever
from dnprice.rag.store import build_documents
from dnprice.silver.build import DEFAULT_SILVER

SILVER_ENV = "DNPRICE_SILVER"
CORS_ENV = "DNPRICE_CORS_ORIGINS"
DEV_ORIGINS = ["http://localhost:5173", "http://127.0.0.1:5173"]
# Folder of the built web app (`web/dist`). When set, the API serves it at `/` (same origin).
WEB_DIST_ENV = "DNPRICE_WEB_DIST"
# Public demo: hide the interactive API docs (/docs, /redoc, /openapi.json).
PUBLIC_ENV = "DNPRICE_PUBLIC"
# Drop third-party photo URLs from listing cards and details, so the site does not hotlink them.
HIDE_IMAGES_ENV = "DNPRICE_HIDE_IMAGES"


def env_flag(name: str) -> bool:
    return os.environ.get(name, "").strip().lower() in ("1", "true", "yes", "on")


def _strip_images(rows: Any) -> None:
    for row in rows:
        row["image_url"] = None
        row["image_urls"] = []


@dataclass
class AppState:
    silver_root: Path
    retriever: Retriever
    advisor: Advisor
    market: list[dict[str, Any]]
    trends: list[dict[str, Any]]
    wards: list[str]
    cards: list[dict[str, Any]] = field(default_factory=list)
    details: dict[str, dict[str, Any]] = field(default_factory=dict)
    price_moves: dict[str, float] = field(default_factory=dict)
    predict_cache: LRUCache = field(default_factory=lambda: LRUCache(0))
    loaded_at: str = field(default_factory=lambda: datetime.now(UTC).isoformat(timespec="seconds"))


def load_state(silver_root: Path, cache_size: int | None = None) -> AppState:
    docs = build_documents(silver_root)
    cards = listing_cards.build_cards(silver_root)
    details = listing_detail.build_details(silver_root, cards)
    if env_flag(HIDE_IMAGES_ENV):
        _strip_images(cards)
        _strip_images(details.values())
    retriever = Retriever(docs)
    return AppState(
        silver_root=silver_root,
        retriever=retriever,
        advisor=Advisor(retriever),
        market=market.ward_market(docs),
        trends=market.trends(docs),
        wards=[w for w in retriever.wards() if market.is_real_ward(w)],
        cards=cards,
        details=details,
        price_moves=trend.price_moves(silver_root),
        # The cache lives on the state, so loading new Silver starts with an empty cache.
        predict_cache=LRUCache(
            env_int(CACHE_SIZE_ENV, DEFAULT_CACHE_SIZE) if cache_size is None else cache_size
        ),
    )


def reload_silver(app: FastAPI) -> AppState:
    """Load Silver again and swap it in. The old state's /predict cache goes with it."""
    old: AppState = app.state.dn
    new = load_state(old.silver_root, cache_size=old.predict_cache.maxsize)
    app.state.dn = new
    return new


def predict_cache_key(body: dict[str, Any]) -> str:
    """Same estimate, same key: ignore ward case/accents, spacing and field order."""
    norm = {
        k: fold(v) if k in ("ward_new", "street") and isinstance(v, str) else v
        for k, v in body.items()
    }
    return json.dumps(norm, sort_keys=True, ensure_ascii=False)


def _import_route_module(name: str) -> ModuleType:
    try:
        return importlib.import_module(name)
    except ModuleNotFoundError as exc:
        if exc.name != name:
            raise  # a missing dependency inside the module is a real error, not "not built yet"
        raise HTTPException(503, f"{name} is not available in this build") from exc


def create_app(silver_root: Path | None = None) -> FastAPI:
    root = silver_root or Path(os.environ.get(SILVER_ENV) or DEFAULT_SILVER)
    state = load_state(root)
    public = env_flag(PUBLIC_ENV)
    app = FastAPI(
        title="dnprice",
        version="0.1.0",
        docs_url=None if public else "/docs",
        redoc_url=None if public else "/redoc",
        openapi_url=None if public else "/openapi.json",
    )
    app.state.dn = state
    ops_paths = OpsPaths.from_env(root)

    # Added before CORS so CORS is outermost and 429 responses still carry CORS headers.
    app.add_middleware(
        RateLimitMiddleware,
        chat=TokenBucketLimiter(env_int(RATE_CHAT_ENV, DEFAULT_RATE_CHAT)),
        default=TokenBucketLimiter(env_int(RATE_DEFAULT_ENV, DEFAULT_RATE_DEFAULT)),
        client_ip_header=os.environ.get(CLIENT_IP_HEADER_ENV) or None,
    )

    extra = [o.strip() for o in os.environ.get(CORS_ENV, "").split(",") if o.strip()]
    app.add_middleware(
        CORSMiddleware,
        allow_origins=[*DEV_ORIGINS, *extra],
        allow_methods=["GET", "POST"],
        allow_headers=["*"],
    )

    def get_state(request: Request) -> AppState:
        s: AppState = request.app.state.dn
        return s

    @app.get("/healthz")
    def healthz(request: Request) -> dict[str, Any]:
        s = get_state(request)
        return {
            "status": "ok",
            "listings": len(s.retriever),
            "silver": str(s.silver_root),
            "loaded_at": s.loaded_at,
        }

    if not public:  # internal: the public image has no crawl logs or monitor files

        @app.get("/ops/summary")
        def ops_summary_route() -> dict[str, Any]:
            return ops_summary(ops_paths)

    @app.get("/wards")
    def wards(request: Request) -> list[str]:
        return get_state(request).wards

    @app.get("/market/wards", response_model=list[WardMarket])
    def market_wards(request: Request) -> list[dict[str, Any]]:
        return get_state(request).market

    @app.get("/market/trends", response_model=list[TrendPoint])
    def market_trends(request: Request) -> list[dict[str, Any]]:
        return get_state(request).trends

    @app.get("/market/trend", response_model=MarketTrendResponse)
    def market_trend(
        request: Request,
        ward: str | None = None,
        property_type: ListingPropertyType | None = None,
        interval: Literal["day", "week", "month"] = "week",
        periods: int = Query(default=12, ge=1, le=366),  # 366 days = one year of day points
    ) -> dict[str, Any]:
        s = get_state(request)
        canonical: str | None = None
        if ward is not None and ward.strip():
            canonical = listing_cards.canonical_ward(s.wards, ward)
            if canonical is None:
                raise HTTPException(422, f"Không tìm thấy phường: {ward}")
        return trend.market_trend(
            s.cards,
            s.price_moves,
            ward=canonical,
            property_type=property_type,
            interval=interval,
            periods=periods,
        )

    @app.get("/listings", response_model=ListingsResponse)
    def listings(
        request: Request,
        property_type: ListingPropertyType | None = None,
        ward: str | None = None,
        min_price_vnd: float | None = Query(default=None, ge=0),
        max_price_vnd: float | None = Query(default=None, ge=0),
        sort: Literal["newest", "price_asc", "price_desc"] = "newest",
        limit: int = Query(default=12, ge=1, le=48),
        offset: int = Query(default=0, ge=0),
    ) -> dict[str, Any]:
        s = get_state(request)
        canonical: str | None = None
        if ward is not None and ward.strip():
            canonical = listing_cards.canonical_ward(s.wards, ward)
            if canonical is None:
                raise HTTPException(422, f"Không tìm thấy phường: {ward}")
        total, items = listing_cards.query_cards(
            s.cards,
            property_type=property_type,
            ward=canonical,
            min_price_vnd=min_price_vnd,
            max_price_vnd=max_price_vnd,
            sort=sort,
            limit=limit,
            offset=offset,
        )
        return {"total": total, "items": items}

    @app.get("/listings/{listing_id}", response_model=ListingDetail)
    def listing_detail_route(listing_id: str, request: Request) -> dict[str, Any]:
        found = get_state(request).details.get(listing_id)
        if found is None:
            raise HTTPException(404, "Không tìm thấy tin rao.")
        return found

    @app.post("/predict", response_model=PredictResponse)
    def predict(req: PredictRequest, request: Request, response: Response) -> dict[str, Any]:
        module = _import_route_module("dnprice.api.predict")
        s = get_state(request)
        body = req.model_dump(exclude_none=True)
        key = predict_cache_key(body)
        cached: dict[str, Any] | None = s.predict_cache.get(key)
        if cached is not None:
            response.headers["X-Cache"] = "hit"
            return cached
        try:
            result: dict[str, Any] = module.predict(body, s.retriever, s.market)
        except module.UnknownWardError as exc:
            raise HTTPException(422, f"Không tìm thấy phường: {body['ward_new']}") from exc
        except module.NoComparablesError as exc:
            raise HTTPException(404, "Chưa có tin rao so sánh để định giá.") from exc
        except ValueError as exc:
            raise HTTPException(422, "Dữ liệu đầu vào không hợp lệ.") from exc
        s.predict_cache.put(key, result)
        response.headers["X-Cache"] = "miss"
        return result

    @app.post("/chat", response_model=ChatResponse)
    def chat(req: ChatRequest, request: Request) -> dict[str, Any]:
        module = _import_route_module("dnprice.api.chat")
        s = get_state(request)
        result: dict[str, Any] = module.chat([m.model_dump() for m in req.messages], s.advisor)
        return result

    # Last, so every API route above wins over a file of the same path.
    web_dist = os.environ.get(WEB_DIST_ENV)
    if web_dist and (Path(web_dist) / "index.html").is_file():
        app.mount("/", StaticFiles(directory=web_dist, html=True), name="web")

    return app
