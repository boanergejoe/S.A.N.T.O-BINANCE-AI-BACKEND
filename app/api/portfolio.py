"""Portfolio endpoints."""
from __future__ import annotations

from fastapi import APIRouter

from app.api.router import ok
from app.dependencies import CurrentUser, DbDep
from app.services.portfolio_service import portfolio_service

router = APIRouter(prefix="/portfolio", tags=["portfolio"])


@router.get("")
async def portfolio(user: CurrentUser, db: DbDep) -> dict:
    data = await portfolio_service.overview(db, user.id)
    return ok({k: str(v) if hasattr(v, "quantize") else v for k, v in data.items()})


@router.get("/balances")
async def balances(user: CurrentUser, db: DbDep) -> dict:
    return ok(await portfolio_service.balances(db, user.id))
