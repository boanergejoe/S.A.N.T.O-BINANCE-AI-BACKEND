"""Position endpoints."""
from __future__ import annotations

from decimal import Decimal

from fastapi import APIRouter
from sqlalchemy import select

from app.api.router import ok, paginate
from app.core.exceptions import DataUnavailableError, NotConfiguredError, NotFoundError
from app.database.models import TradingOrder, TradingPosition
from app.dependencies import CurrentUser, DbDep
from app.exchange.binance_client import BinanceClient
from app.exchange.user_credentials import user_binance_client
from app.execution.position_manager import position_manager
from app.execution.position_closer import close_exchange_position
from app.intelligence.technical_analysis import to_decimal

router = APIRouter(prefix="/positions", tags=["positions"])


def serialize(p: TradingPosition) -> dict:
    return {
        "id": p.id, "symbol": p.symbol, "market_type": p.market_type, "side": p.side,
        "entry_price": str(p.entry_price), "current_price": str(p.current_price),
        "quantity": str(p.quantity), "unrealized_pnl": str(p.unrealized_pnl),
        "stop_loss": str(p.stop_loss) if p.stop_loss is not None else None,
        "take_profit": str(p.take_profit) if p.take_profit is not None else None,
        "protective_status": p.protective_status, "status": p.status, "simulated": p.simulated,
        "opened_at": p.opened_at.isoformat(), "closed_at": p.closed_at.isoformat() if p.closed_at else None,
    }


@router.get("")
async def list_positions(user: CurrentUser, db: DbDep, status: str = "OPEN",
                         page: int = 1, page_size: int = 50) -> dict:
    rows = (await db.execute(select(TradingPosition).where(
        TradingPosition.user_id == user.id, TradingPosition.status == status.upper()
    ).order_by(TradingPosition.opened_at.desc()))).scalars().all()
    return paginate([serialize(p) for p in rows], page, min(page_size, 200))


@router.get("/{position_id}")
async def get_position(position_id: int, user: CurrentUser, db: DbDep) -> dict:
    p = (await db.execute(select(TradingPosition).where(
        TradingPosition.id == position_id, TradingPosition.user_id == user.id
    ))).scalar_one_or_none()
    if not p:
        raise NotFoundError("Position not found")
    return ok(serialize(p))


@router.post("/{position_id}/close")
async def close_position(position_id: int, user: CurrentUser, db: DbDep,
                         price: Decimal | None = None) -> dict:
    p = (await db.execute(select(TradingPosition).where(
        TradingPosition.id == position_id, TradingPosition.user_id == user.id
    ))).scalar_one_or_none()
    if not p:
        raise NotFoundError("Position not found")
    if p.status != "OPEN":
        from app.core.exceptions import ConflictError
        raise ConflictError("Position is already closed")
    if p.simulated:
        if price is None:
            client = BinanceClient()
            try:
                payload = await client.ticker_price(p.symbol, p.market_type)
                price = to_decimal(payload["price"])
            except Exception as exc:
                raise DataUnavailableError(
                    f"Cannot close position: market price unavailable ({type(exc).__name__})"
                ) from exc
            finally:
                await client.aclose()
        trade = await position_manager.close(db, p, price)
    else:
        order = (await db.execute(select(TradingOrder).where(
            TradingOrder.id == p.order_id, TradingOrder.user_id == user.id
        ))).scalar_one_or_none() if p.order_id else None
        if order is None:
            raise NotConfiguredError("Cannot determine the Binance environment for this position")
        client = await user_binance_client(db, user.id, order.execution_mode)
        try:
            trade = await close_exchange_position(db, user, p, order, client)
        finally:
            await client.aclose()
    await db.commit()
    return ok({"position_id": p.id, "trade_id": trade.id, "exit_price": str(trade.exit_price),
               "realized_pnl": str(trade.realized_pnl), "simulated": trade.simulated})
