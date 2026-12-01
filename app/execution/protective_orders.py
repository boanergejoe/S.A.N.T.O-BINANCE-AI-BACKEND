"""Stop-loss / take-profit placement and emergency handling."""
from __future__ import annotations

from decimal import Decimal

from sqlalchemy.ext.asyncio import AsyncSession

from app.config import settings
from app.core.logging import logger
from app.database.models import TradingPosition, User
from app.execution.emergency_stop import activate as activate_emergency_stop


class ProtectiveOrders:
    async def place(
        self, db: AsyncSession, user: User, position: TradingPosition,
        stop_loss: Decimal | None, take_profit: Decimal | None,
        execution_mode: str, futures_adapter=None,
    ) -> str:
        if stop_loss is None or take_profit is None:
            await self.emergency_procedure(db, user, position, "Missing protective levels")
            return "FAILED"
        if execution_mode == "PAPER":
            position.protective_status = "LOCAL_MONITOR"
            return "LOCAL_MONITOR"
        if position.market_type == "FUTURES":
            if not settings.futures_trading_allowed or futures_adapter is None:
                await self.emergency_procedure(db, user, position, "Futures protective orders unavailable")
                return "FAILED"
            try:
                close_side = "SELL" if position.side == "LONG" else "BUY"
                await futures_adapter.place_order(
                    position.symbol, close_side, "STOP_MARKET",
                    {"stopPrice": str(stop_loss), "reduceOnly": "true", "closePosition": "false"},
                )
                await futures_adapter.place_order(
                    position.symbol, close_side, "TAKE_PROFIT_MARKET",
                    {"stopPrice": str(take_profit), "reduceOnly": "true", "closePosition": "false"},
                )
                position.protective_status = "EXCHANGE_PROTECTED"
                return "EXCHANGE_PROTECTED"
            except Exception as exc:
                await self.emergency_procedure(db, user, position,
                                               f"Futures protective order failed: {type(exc).__name__}")
                return "FAILED"
        # Spot: only MARKET/LIMIT entries are enabled; protection is monitored locally
        # against exchange prices in the monitoring worker. Binance Spot stop orders are
        # not silently assumed to exist for this deployment.
        position.protective_status = "LOCAL_MONITOR"
        logger.info("Spot position %s uses local protective monitoring", position.id)
        return "LOCAL_MONITOR"

    async def emergency_procedure(self, db: AsyncSession, user: User,
                                  position: TradingPosition, reason: str) -> None:
        position.protective_status = "FAILED"
        await activate_emergency_stop(db, user, f"Unprotected position detected: {reason}")


protective_orders = ProtectiveOrders()
