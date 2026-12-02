"""Position creation, updates and closing with realised P&L persisted."""
from __future__ import annotations

from datetime import datetime, timezone
from decimal import Decimal

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import ConflictError, NotFoundError
from app.database.models import (
    CompletedTrade, PaperAccount, StrategyPerformance, TradingOrder, TradingPosition,
)
from app.execution.paper_engine import paper_engine
from app.intelligence.technical_analysis import to_decimal


class PositionManager:
    async def open(self, db: AsyncSession, user_id: int, order: TradingOrder, fill_price: Decimal,
                   stop_loss: Decimal | None, take_profit: Decimal | None,
                   protective_status: str = "NONE") -> TradingPosition:
        position = TradingPosition(
            user_id=user_id, order_id=order.id, symbol=order.symbol,
            market_type=order.market_type, side="LONG" if order.side == "BUY" else "SHORT",
            entry_price=fill_price, current_price=fill_price, quantity=order.quantity,
            unrealized_pnl=Decimal("0"), stop_loss=stop_loss, take_profit=take_profit,
            protective_status=protective_status, status="OPEN", simulated=order.simulated,
            strategy_name=order.strategy_name, opened_at=datetime.now(timezone.utc),
        )
        db.add(position)
        await db.flush()
        return position

    async def update_price(self, db: AsyncSession, position: TradingPosition, price: Decimal) -> None:
        position.current_price = price
        position.unrealized_pnl = paper_engine.unrealized(position, price)

    async def close(self, db: AsyncSession, position: TradingPosition, exit_price: Decimal,
                    fees: Decimal = Decimal("0"), reason: str = "MANUAL",
                    exchange_confirmed: bool = False) -> CompletedTrade:
        if position.status != "OPEN":
            raise NotFoundError("Position is not open")
        if not position.simulated and not exchange_confirmed:
            raise ConflictError("A real position must be closed through Binance")
        pnl = paper_engine.realized(position.side, to_decimal(position.entry_price),
                                    exit_price, to_decimal(position.quantity)) - fees
        trade = CompletedTrade(
            user_id=position.user_id, position_id=position.id, symbol=position.symbol,
            market_type=position.market_type, side=position.side,
            entry_price=position.entry_price, exit_price=exit_price,
            quantity=position.quantity, realized_pnl=pnl, fees=fees,
            strategy_name=position.strategy_name, simulated=position.simulated,
            opened_at=position.opened_at, closed_at=datetime.now(timezone.utc),
        )
        db.add(trade)
        position.status = "CLOSED"
        position.closed_at = trade.closed_at
        position.current_price = exit_price
        position.unrealized_pnl = Decimal("0")
        if position.simulated:
            result = await db.execute(select(PaperAccount).where(PaperAccount.user_id == position.user_id))
            account = result.scalar_one_or_none()
            if account:
                qty = to_decimal(position.quantity)
                cash_delta = qty * exit_price - fees if position.side == "LONG" \
                    else qty * (to_decimal(position.entry_price) - exit_price) - fees
                account.cash_balance = to_decimal(account.cash_balance) + cash_delta
                account.realized_pnl = to_decimal(account.realized_pnl) + pnl
        await self._update_strategy_performance(db, position.user_id, position.strategy_name, pnl)
        await db.flush()
        return trade

    async def _update_strategy_performance(self, db: AsyncSession, user_id: int,
                                           strategy: str | None, pnl: Decimal) -> None:
        if not strategy:
            return
        result = await db.execute(
            select(StrategyPerformance).where(StrategyPerformance.user_id == user_id,
                                              StrategyPerformance.strategy_name == strategy)
        )
        perf = result.scalar_one_or_none()
        if perf is None:
            perf = StrategyPerformance(user_id=user_id, strategy_name=strategy)
            db.add(perf)
        perf.total_trades += 1
        perf.winning_trades += 1 if pnl > 0 else 0
        perf.losing_trades += 1 if pnl < 0 else 0
        perf.win_rate = Decimal(perf.winning_trades) / Decimal(perf.total_trades) * 100
        perf.net_profit = to_decimal(perf.net_profit) + pnl

    @staticmethod
    def exit_trigger(position: TradingPosition, price: Decimal) -> tuple[Decimal, str] | None:
        stop = to_decimal(position.stop_loss) if position.stop_loss else Decimal("0")
        target = to_decimal(position.take_profit) if position.take_profit else Decimal("0")
        long = position.side == "LONG"
        if stop > 0 and ((long and price <= stop) or (not long and price >= stop)):
            return stop, "STOP_LOSS"
        if target > 0 and ((long and price >= target) or (not long and price <= target)):
            return target, "TAKE_PROFIT"
        return None

    async def exit_if_triggered(self, db: AsyncSession, position: TradingPosition,
                                price: Decimal) -> CompletedTrade | None:
        if not position.simulated:
            raise ConflictError("Real positions must be closed through Binance")
        trigger = self.exit_trigger(position, price)
        if trigger is None:
            return None
        exit_price, reason = trigger
        return await self.close(db, position, exit_price, reason=reason)


position_manager = PositionManager()
