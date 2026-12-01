"""Position monitoring worker: prices, P&L, protective exits, reconciliation."""
from __future__ import annotations

import asyncio
from datetime import datetime, timezone

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import settings
from app.core.logging import logger
from app.database.connection import SessionFactory
from app.database.models import BotStatus, PaperAccount, TradingPosition
from app.dependencies import ensure_bot_status
from app.execution.position_manager import position_manager
from app.execution.trade_reconciliation import reconcile_unknown_orders
from app.exchange.binance_client import BinanceClient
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
                    try:
                        payload = await client.ticker_price(position.symbol, position.market_type)
                        price = to_decimal(payload["price"])
                        await position_manager.update_price(db, position, price)
                        closed = await position_manager.exit_if_triggered(db, position, price)
                        if closed:
                            logger.info("Protective exit %s for position %s", closed.id, position.id)
                    except Exception as exc:
                        logger.warning("Monitor failed for %s: %s", position.symbol, type(exc).__name__)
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
                logger.error("Monitoring worker error: %s", type(exc).__name__)
            await asyncio.sleep(self.poll_seconds)


monitoring_worker = MonitoringWorker()
