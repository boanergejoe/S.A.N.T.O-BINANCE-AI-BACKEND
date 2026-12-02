"""Position monitoring worker: prices, P&L, protective exits, reconciliation."""
from __future__ import annotations

import asyncio
from datetime import datetime, timezone

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import settings
from app.core.logging import logger, safe_exception_summary
from app.database.connection import SessionFactory
from app.database.models import BotStatus, TradingOrder, TradingPosition, User
from app.dependencies import ensure_bot_status
from app.execution.emergency_stop import activate as activate_emergency_stop
from app.execution.position_closer import close_exchange_position
from app.execution.position_manager import position_manager
from app.execution.trade_reconciliation import reconcile_unknown_orders
from app.exchange.binance_client import BinanceClient
from app.exchange.user_credentials import user_binance_client
from app.intelligence.technical_analysis import to_decimal


class MonitoringWorker:
    def __init__(self, poll_seconds: int | None = None, client: BinanceClient | None = None):
        self.poll_seconds = poll_seconds or max(5, settings.worker_poll_seconds)
        self.client = client
        self._running = True

    async def stop(self) -> None:
        self._running = False

    async def tick(self) -> None:
        client = self.client or BinanceClient(environment=settings.binance_environment)
        owns = self.client is None
        async with SessionFactory() as db:
            positions = (await db.execute(select(TradingPosition).where(
                TradingPosition.status == "OPEN"
            ))).scalars().all()
            try:
                for position in positions:
                    position_client = client
                    owns_position_client = False
                    try:
                        order = None
                        if not position.simulated:
                            order = await db.get(TradingOrder, position.order_id) if position.order_id else None
                            if order is None:
                                raise RuntimeError("Missing source order for exchange-backed position")
                            position_client = await user_binance_client(
                                db, position.user_id, order.execution_mode
                            )
                            owns_position_client = True
                        payload = await position_client.ticker_price(
                            position.symbol, position.market_type
                        )
                        price = to_decimal(payload["price"])
                        await position_manager.update_price(db, position, price)
                        if position.simulated:
                            closed = await position_manager.exit_if_triggered(db, position, price)
                            if closed:
                                logger.info("Protective exit %s for position %s", closed.id, position.id)
                        else:
                            trigger = position_manager.exit_trigger(position, price)
                            if trigger and order:
                                user = await db.get(User, position.user_id)
                                if user is None:
                                    raise RuntimeError("Missing owner for exchange-backed position")
                                closed = await close_exchange_position(
                                    db, user, position, order, position_client, reason=trigger[1]
                                )
                                logger.info("Protective exit %s for position %s", closed.id, position.id)
                    except Exception as exc:
                        logger.warning("Monitor failed for %s: %s", position.symbol, type(exc).__name__)
                        if not position.simulated:
                            user = await db.get(User, position.user_id)
                            if user is not None:
                                status = await ensure_bot_status(user.id, db)
                                if not status.emergency_stop:
                                    await activate_emergency_stop(
                                        db, user,
                                        f"Exchange-backed position monitoring failed for {position.symbol}",
                                    )
                    finally:
                        if owns_position_client and position_client is not None:
                            await position_client.aclose()
                statuses = (await db.execute(select(BotStatus))).scalars().all()
                for status in statuses:
                    status.last_heartbeat = datetime.now(timezone.utc)
            finally:
                await db.commit()
            if owns:
                await client.aclose()

    async def run(self) -> None:
        logger.info("Monitoring worker started")
        while self._running:
            try:
                await self.tick()
            except Exception as exc:
                logger.error("Monitoring worker error: %s", safe_exception_summary(exc))
            await asyncio.sleep(self.poll_seconds)


monitoring_worker = MonitoringWorker()
