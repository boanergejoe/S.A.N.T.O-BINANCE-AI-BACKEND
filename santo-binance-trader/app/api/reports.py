"""Reporting endpoints."""
from __future__ import annotations

from datetime import datetime, timezone

from fastapi import APIRouter

from app.api.router import ok
from app.dependencies import CurrentUser, DbDep
from app.services.report_service import report_service

router = APIRouter(prefix="/reports", tags=["reports"])


@router.get("/summary")
async def summary(user: CurrentUser, db: DbDep) -> dict:
    data = await report_service.summary(db, user.id)
    return ok({k: str(v) if hasattr(v, "quantize") else v.isoformat() if isinstance(v, datetime) else v
               for k, v in data.items()})


@router.get("/strategy-performance")
async def strategy_performance(user: CurrentUser, db: DbDep) -> dict:
    return ok(await report_service.strategy_performance(db, user.id))
