"""S.A.N.T.O Binance AI Trader — FastAPI application entrypoint."""
from __future__ import annotations

import asyncio
import time
from collections import defaultdict, deque
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from app.api.router import api_router, ok
from app.api.health import health
from app.config import settings
from app.core.exceptions import RateLimitError, SantoError
from app.core.logging import configure_logging, logger


@asynccontextmanager
async def lifespan(app: FastAPI):
    configure_logging(settings.log_level, json_output=settings.environment == "production")
    logger.info("S.A.N.T.O backend starting (mode=%s, environment=%s)",
                settings.trading_mode, settings.environment)
    if settings.environment != "production":
        from app.database.connection import init_db
        await init_db()
    worker_tasks: list[asyncio.Task] = []
    if settings.run_background_workers:
        from app.workers.run import run_embedded
        worker_tasks.extend(await run_embedded())
    yield
    for task in worker_tasks:
        task.cancel()
    if worker_tasks:
        await asyncio.gather(*worker_tasks, return_exceptions=True)
    logger.info("S.A.N.T.O backend stopped")


app = FastAPI(
    title="S.A.N.T.O Binance AI Trader API",
    description=(
        "Secure backend for the Base44 S.A.N.T.O frontend. Paper trading is the default. "
        "Every proposed trade passes an independent risk engine. Confidence scores are heuristics, "
        "not probabilities of profit."
    ),
    version="1.0.0",
    lifespan=lifespan,
    docs_url="/docs",
    redoc_url="/redoc",
    openapi_url="/openapi.json",
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origins,
    allow_credentials=True,
    allow_methods=["GET", "POST", "PUT", "DELETE", "OPTIONS"],
    allow_headers=["Authorization", "Content-Type", "X-Santo-Service-Token",
                   "X-Santo-User-Assertion", "X-Idempotency-Key"],
)

_rate_bucket: dict[str, deque[float]] = defaultdict(deque)


def _prune_rate_buckets(now: float) -> None:
    """Bound memory when many unique client/path keys are seen."""
    if len(_rate_bucket) <= 1000:
        return
    for key in [k for k, bucket in _rate_bucket.items()
                if not bucket or now - bucket[-1] > 60]:
        del _rate_bucket[key]


@app.middleware("http")
async def rate_limit(request: Request, call_next):
    if request.url.path in ("/", "/health", "/docs", "/redoc", "/openapi.json"):
        return await call_next(request)
    now = time.monotonic()
    _prune_rate_buckets(now)
    key = f"{request.client.host if request.client else 'unknown'}:{request.url.path}"
    bucket = _rate_bucket[key]
    while bucket and now - bucket[0] > 60:
        bucket.popleft()
    if len(bucket) >= settings.rate_limit_per_minute:
        return JSONResponse(status_code=429, content=RateLimitError("Too many requests").as_dict())
    bucket.append(now)
    return await call_next(request)


@app.exception_handler(SantoError)
async def santo_error_handler(request: Request, exc: SantoError) -> JSONResponse:
    return JSONResponse(status_code=exc.status_code, content=exc.as_dict())


@app.exception_handler(RequestValidationError)
async def validation_error_handler(request: Request, exc: RequestValidationError) -> JSONResponse:
    return JSONResponse(status_code=422, content={
        "status": "error",
        "error": {"code": "VALIDATION_ERROR", "message": "Request validation failed",
                  "details": {"errors": [{"loc": list(e.get("loc", [])), "msg": e.get("msg")}
                                         for e in exc.errors()][:20]}},
    })


@app.exception_handler(Exception)
async def unhandled_error_handler(request: Request, exc: Exception) -> JSONResponse:
    logger.exception("Unhandled error on %s: %s", request.url.path, type(exc).__name__)
    return JSONResponse(status_code=500, content={
        "status": "error",
        "error": {"code": "INTERNAL_ERROR", "message": "Internal server error",
                  "details": {"path": request.url.path}},
    })


@app.get("/", include_in_schema=False)
async def index() -> dict:
    """Small public landing response so the service root is not a 404."""
    return ok({"docs": "/docs", "health": "/health"})


@app.get("/health", tags=["system"])
async def root_health() -> dict:
    return await health()


app.include_router(api_router)
