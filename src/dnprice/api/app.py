"""FastAPI app: data is loaded once when the app is created, so a restart reloads it."""

import importlib
import os
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from types import ModuleType
from typing import Any

from fastapi import FastAPI, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware

from dnprice.api import market
from dnprice.api.schemas import (
    ChatRequest,
    ChatResponse,
    PredictRequest,
    PredictResponse,
    TrendPoint,
    WardMarket,
)
from dnprice.rag.advisor import Advisor
from dnprice.rag.search import Retriever
from dnprice.rag.store import build_documents
from dnprice.silver.build import DEFAULT_SILVER

SILVER_ENV = "DNPRICE_SILVER"
CORS_ENV = "DNPRICE_CORS_ORIGINS"
DEV_ORIGINS = ["http://localhost:5173", "http://127.0.0.1:5173"]


@dataclass
class AppState:
    silver_root: Path
    retriever: Retriever
    advisor: Advisor
    market: list[dict[str, Any]]
    trends: list[dict[str, Any]]
    wards: list[str]
    loaded_at: str = field(default_factory=lambda: datetime.now(UTC).isoformat(timespec="seconds"))


def load_state(silver_root: Path) -> AppState:
    docs = build_documents(silver_root)
    retriever = Retriever(docs)
    return AppState(
        silver_root=silver_root,
        retriever=retriever,
        advisor=Advisor(retriever),
        market=market.ward_market(docs),
        trends=market.trends(docs),
        wards=[w for w in retriever.wards() if market.is_real_ward(w)],
    )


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
    app = FastAPI(title="dnprice", version="0.1.0")
    app.state.dn = state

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

    @app.get("/wards")
    def wards(request: Request) -> list[str]:
        return get_state(request).wards

    @app.get("/market/wards", response_model=list[WardMarket])
    def market_wards(request: Request) -> list[dict[str, Any]]:
        return get_state(request).market

    @app.get("/market/trends", response_model=list[TrendPoint])
    def market_trends(request: Request) -> list[dict[str, Any]]:
        return get_state(request).trends

    @app.post("/predict", response_model=PredictResponse)
    def predict(req: PredictRequest, request: Request) -> dict[str, Any]:
        module = _import_route_module("dnprice.api.predict")
        s = get_state(request)
        result: dict[str, Any] = module.predict(
            req.model_dump(exclude_none=True), s.retriever, s.market
        )
        return result

    @app.post("/chat", response_model=ChatResponse)
    def chat(req: ChatRequest, request: Request) -> dict[str, Any]:
        module = _import_route_module("dnprice.api.chat")
        s = get_state(request)
        result: dict[str, Any] = module.chat([m.model_dump() for m in req.messages], s.advisor)
        return result

    return app
