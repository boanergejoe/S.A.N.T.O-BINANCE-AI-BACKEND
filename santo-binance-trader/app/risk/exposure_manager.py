"""Exposure calculations from persisted positions."""
from __future__ import annotations

from decimal import Decimal

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.database.models import TradingPosition


async def current_exposure(db: AsyncSession, user_id: int, equity: Decimal,
                           price_overrides: dict[str, Decimal] | None = None) -> Decimal:
    if equity <= 0:
        return Decimal("1000000")
    rows = (await db.execute(
        select(TradingPosition).where(TradingPosition.user_id == user_id,
                                      TradingPosition.status == "OPEN")
    )).scalars().all()
    total = Decimal("0")
    for position in rows:
        price = (price_overrides or {}).get(position.symbol)
        price = price or Decimal(str(position.current_price))
        total += Decimal(str(position.quantity)) * price
    return total / equity * 100


async def open_position_count(db: AsyncSession, user_id: int) -> int:
    rows = (await db.execute(
        select(TradingPosition.id).where(TradingPosition.user_id == user_id,
                                         TradingPosition.status == "OPEN")
    )).scalars().all()
    return len(rows)
