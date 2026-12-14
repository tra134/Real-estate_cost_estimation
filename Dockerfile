# Demo image: the built web app plus the FastAPI service, in one container (docs/deploy.md).
# Silver data is copied in from the local data/silver at build time; it is never on GitHub.

# --- 1. build the web app ------------------------------------------------------------------
FROM node:22-slim AS web
WORKDIR /web
COPY web/package.json web/package-lock.json ./
RUN npm ci --no-audit --no-fund
COPY web/ ./
# "/" = the API is on the same origin, so the page calls /predict, /listings, ... directly.
ENV VITE_API_URL=/ \
    VITE_PUBLIC=1
RUN npm run build

# --- 2. Python runtime ---------------------------------------------------------------------
FROM python:3.12-slim AS app
COPY --from=ghcr.io/astral-sh/uv:0.11 /uv /usr/local/bin/uv
ENV UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy \
    UV_PYTHON_DOWNLOADS=never \
    PYTHONUNBUFFERED=1
WORKDIR /app

# Dependencies first, so a code-only change reuses this layer. Extras: `api` (FastAPI, uvicorn)
# and `rag` (google-genai, only used when a Gemini key is set). No dev group, no ml group.
COPY pyproject.toml uv.lock README.md ./
RUN uv sync --locked --no-dev --extra api --extra rag --no-install-project
COPY src ./src
RUN uv sync --locked --no-dev --extra api --extra rag

COPY --from=web /web/dist ./web/dist
COPY data/silver ./data/silver

RUN useradd --uid 10001 --no-create-home --shell /usr/sbin/nologin dnprice
USER dnprice

ENV PATH=/app/.venv/bin:$PATH \
    DNPRICE_SILVER=/app/data/silver \
    DNPRICE_WEB_DIST=/app/web/dist \
    DNPRICE_PUBLIC=1 \
    PORT=8080
EXPOSE 8080
CMD ["sh", "-c", "exec dn serve --host 0.0.0.0 --port \"$PORT\" --silver \"$DNPRICE_SILVER\""]
