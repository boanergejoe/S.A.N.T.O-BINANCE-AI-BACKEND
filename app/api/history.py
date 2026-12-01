"""Trade history and performance endpoints."""
from __future__ import annotations

from fastapi import APIRouter
from sqlalchemy import select

from app.api.router import ok, paginate
from app.database.models import CompletedTrade
from app.dependencies import CurrentUser, DbDep
from app.services.performance_service import performance_service

router = APIRouter(prefix="/trades", tags=["history"])


def serialize(t: CompletedTrade) -> dict:
    return {
        "id": t.id, "symbol": t.symbol, "market_type": t.market_type,
        "entry_price": str(t.entry_price), "exit_price": str(t.exit_price),
        "quantity": str(t.quantity), "realized_pnl": str(t.realized_pnl), "fees": str(t.fees),
        "strategy_name": t.strategy_name, "simulated": t.simulated,
        "closed_at": t.closed_at.isoformat(),
    }


@router.get("/history")
async def history(user: CurrentUser, db: DbDep, symbol: str | None = None,
                  page: int = 1, page_size: int = 50) -> dict:
    query = select(CompletedTrade).where(CompletedTrade.user_id == user.id)
    if symbol:
        query = query.where(CompletedTrade.symbol == symbol.upper())
    rows = (await db.execute(query.order_by(CompletedTrade.closed_at.desc()))).scalars().all()
    return paginate([serialize(t) for t in rows], page, min(page_size, 200))


@router.get("/performance")
async def performance(user: CurrentUser, db: DbDep) -> dict:
    data = await performance_service.summary(db, user.id)
    return ok({k: str(v) if hasattr(v, "quantize") else v for k, v in data.items()})
