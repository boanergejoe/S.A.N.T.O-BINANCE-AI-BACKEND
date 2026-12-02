"""Reconcile local order/position records with Binance as source of truth."""
from __future__ import annotations

from datetime import datetime, timezone
from decimal import Decimal

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.logging import logger
from app.database.models import TradingOrder, TradingPosition
from app.intelligence.technical_analysis import to_decimal

OPEN_STATUSES = {"NEW", "PARTIALLY_FILLED"}
TERMINAL_STATUSES = {"FILLED", "CANCELED", "CANCELLED", "REJECTED", "EXPIRED"}


def binance_status_to_local(status: str) -> str:
    mapping = {
        "NEW": "SUBMITTED", "PARTIALLY_FILLED": "SUBMITTED", "FILLED": "FILLED",
        "CANCELED": "CANCELLED", "REJECTED": "REJECTED", "EXPIRED": "CANCELLED",
    }
    return mapping.get(status.upper(), "UNKNOWN")


async def reconcile_order(db: AsyncSession, order: TradingOrder, exchange_order: dict) -> TradingOrder:
    status = binance_status_to_local(str(exchange_order.get("status", "")))
    order.status = status
    order.exchange_order_id = str(exchange_order.get("orderId", order.exchange_order_id or ""))
    if exchange_order.get("price") is not None:
        order.price = to_decimal(exchange_order["price"])
    if exchange_order.get("executedQty") is not None:
        executed = to_decimal(exchange_order["executedQty"])
        if executed > 0:
            order.quantity = executed
    order.updated_at = datetime.now(timezone.utc)
    await db.flush()
    return order


async def reconcile_unknown_orders(db: AsyncSession, adapter, symbols: list[str]) -> int:
    """After restarts/timeouts, query exchange by client order id before any retry."""
    rows = (await db.execute(select(TradingOrder).where(
        TradingOrder.status.in_(["PENDING", "SUBMITTED", "UNKNOWN"]),
        TradingOrder.simulated.is_(False),
    ))).scalars().all()
    recovered = 0
    for order in rows:
        try:
            payload = await adapter.query_order(
                order.symbol, order.exchange_order_id, order.client_order_id
            )
            await reconcile_order(db, order, payload)
            recovered += 1
        except Exception as exc:
            logger.warning("Reconciliation failed for order %s: %s", order.id, type(exc).__name__)
    await db.flush()
    return recovered


async def reconcile_futures_positions(db: AsyncSession, user_id: int, adapter) -> int:
    rows = await adapter.positions()
    updated = 0
    for item in rows:
        symbol = item.get("symbol")
        amount = to_decimal(item.get("positionAmt", "0"))
        if amount == 0:
            continue
        result = await db.execute(select(TradingPosition).where(
            TradingPosition.user_id == user_id, TradingPosition.symbol == symbol,
            TradingPosition.market_type == "FUTURES", TradingPosition.status == "OPEN",
        ))
        position = result.scalar_one_or_none()
        if position:
            position.quantity = abs(amount)
            position.entry_price = to_decimal(item.get("entryPrice", position.entry_price))
            position.current_price = to_decimal(item.get("markPrice", position.current_price))
            position.unrealized_pnl = to_decimal(item.get("unRealizedProfit", "0"))
            updated += 1
    await db.flush()
    return updated
