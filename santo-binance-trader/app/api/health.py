"""Public health endpoint for Render and uptime checks."""
from __future__ import annotations

from datetime import datetime, timezone

from fastapi import APIRouter
from sqlalchemy import text

from app.api.router import ok
from app.config import settings
from app.database.connection import engine

router = APIRouter(tags=["system"])


@router.get("/health", include_in_schema=False)
async def health() -> dict:
    db_status = "connected"
    try:
        async with engine.connect() as conn:
            await conn.execute(text("SELECT 1"))
    except Exception as exc:
        db_status = f"unavailable: {type(exc).__name__}"
    return ok({
        "status": "ok" if db_status == "connected" else "degraded",
        "service": "santo-binance-trader",
        "version": "1.0.0",
        "environment": settings.environment,
        "trading_mode": settings.trading_mode,
        "database": db_status,
        "live_trading_allowed": settings.live_trading_allowed,
        "futures_enabled": settings.futures_trading_allowed,
        "timestamp": datetime.now(timezone.utc).isoformat(),
    })
