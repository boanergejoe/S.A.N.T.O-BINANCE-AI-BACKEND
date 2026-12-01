"""API router aggregation and shared response helpers."""
from __future__ import annotations

from typing import Any, Sequence

from fastapi import APIRouter

from app.database.schemas import ApiResponse, PaginatedData

api_router = APIRouter(prefix="/api/v1")


def ok(data: Any, meta: dict[str, Any] | None = None) -> dict[str, Any]:
    """Return a JSON-ready success envelope.

    Endpoints are annotated as ``dict`` so the OpenAPI schema stays simple for
    Base44. Returning a Pydantic model here would fail FastAPI's response
    validation, so serialise the envelope at the boundary instead.
    """
    envelope: ApiResponse[Any] = ApiResponse(data=data, meta=meta)
    return envelope.model_dump()


def paginate(items: Sequence[Any], page: int, page_size: int) -> dict[str, Any]:
    start = (page - 1) * page_size
    chunk = list(items[start:start + page_size])
    envelope: ApiResponse[PaginatedData[Any]] = ApiResponse(
        data=PaginatedData(items=chunk, total=len(items), page=page, page_size=page_size)
    )
    return envelope.model_dump()


def include_routes() -> None:
    from app.api import (
        authentication, bot, dashboard, exchange, health, history, market,
        notifications, orders, portfolio, positions, reports, risk, settings, signals,
    )
    for module in (health, authentication, dashboard, portfolio, market, signals,
                   orders, positions, history, risk, bot, exchange, settings,
                   notifications, reports):
        api_router.include_router(module.router)


include_routes()
