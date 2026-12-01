"""Realised performance and strategy statistics from persisted trades."""
from __future__ import annotations

from decimal import Decimal

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.database.models import CompletedTrade, StrategyPerformance, TradingPosition
from app.intelligence.technical_analysis import to_decimal
from app.risk.drawdown_monitor import peak_equity_drop


class PerformanceService:
    async def summary(self, db: AsyncSession, user_id: int) -> dict:
        trades = (await db.execute(select(CompletedTrade).where(CompletedTrade.user_id == user_id))).scalars().all()
        wins = [t for t in trades if to_decimal(t.realized_pnl) > 0]
        losses = [t for t in trades if to_decimal(t.realized_pnl) < 0]
        realized = sum((to_decimal(t.realized_pnl) - to_decimal(t.fees) for t in trades), Decimal("0"))
        positions = (await db.execute(select(TradingPosition).where(
            TradingPosition.user_id == user_id, TradingPosition.status == "OPEN"
        ))).scalars().all()
        unrealized = sum((to_decimal(p.unrealized_pnl) for p in positions), Decimal("0"))
        return {
            "realized_pnl": realized, "unrealized_pnl": unrealized,
            "total_trades": len(trades), "winning_trades": len(wins), "losing_trades": len(losses),
            "win_rate": Decimal(len(wins)) / Decimal(len(trades)) * 100 if trades else Decimal("0"),
            "maximum_drawdown": await peak_equity_drop(db, user_id),
            "simulated": all(t.simulated for t in trades) if trades else True,
        }

    async def strategies(self, db: AsyncSession, user_id: int) -> list[dict]:
        rows = (await db.execute(select(StrategyPerformance).where(
            StrategyPerformance.user_id == user_id
        ))).scalars().all()
        return [{
            "strategy_name": r.strategy_name, "total_trades": r.total_trades,
            "winning_trades": r.winning_trades, "losing_trades": r.losing_trades,
            "win_rate": to_decimal(r.win_rate), "net_profit": to_decimal(r.net_profit),
            "maximum_drawdown": to_decimal(r.maximum_drawdown),
        } for r in rows]


performance_service = PerformanceService()
