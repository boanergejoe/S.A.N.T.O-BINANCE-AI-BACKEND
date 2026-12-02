"""Realised drawdown measurement from persisted records."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from decimal import Decimal

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.database.models import CompletedTrade, RiskEvent


def day_start(now: datetime | None = None) -> datetime:
    now = now or datetime.now(timezone.utc)
    return now.replace(hour=0, minute=0, second=0, microsecond=0)


def week_start(now: datetime | None = None) -> datetime:
    start = day_start(now)
    return start - timedelta(days=start.weekday())


async def realised_loss(db: AsyncSession, user_id: int, since: datetime) -> Decimal:
    rows = (await db.execute(
        select(CompletedTrade.realized_pnl, CompletedTrade.fees)
        .where(CompletedTrade.user_id == user_id, CompletedTrade.closed_at >= since)
    )).all()
    loss = sum((Decimal(str(pnl)) - Decimal(str(fees)) for pnl, fees in rows), Decimal("0"))
    return max(Decimal("0"), -loss)


async def daily_loss(db: AsyncSession, user_id: int, now: datetime | None = None) -> Decimal:
    return await realised_loss(db, user_id, day_start(now))


async def weekly_loss(db: AsyncSession, user_id: int, now: datetime | None = None) -> Decimal:
    return await realised_loss(db, user_id, week_start(now))


async def peak_equity_drop(db: AsyncSession, user_id: int) -> Decimal:
    rows = (await db.execute(
        select(RiskEvent.equity_at_event).where(RiskEvent.user_id == user_id)
        .order_by(RiskEvent.created_at)
    )).scalars().all()
    values = [Decimal(str(v)) for v in rows if v is not None]
    if not values:
        return Decimal("0")
    peak = values[0]
    worst = Decimal("0")
    for value in values:
        peak = max(peak, value)
        if peak > 0:
            worst = max(worst, (peak - value) / peak * 100)
    return worst
