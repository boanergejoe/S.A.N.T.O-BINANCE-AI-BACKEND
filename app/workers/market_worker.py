"""Market data worker: keeps the WebSocket stream alive and records heartbeats."""
from __future__ import annotations

import asyncio
from datetime import datetime, timezone
from typing import Iterable

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import DEFAULT_WATCHLIST, settings
from app.core.logging import logger
from app.database.connection import SessionFactory
from app.database.models import BotSettings, BotStatus
from app.dependencies import ensure_bot_status
from app.exchange.market_stream import market_stream
from app.exchange.binance_client import BinanceClient
from app.intelligence.technical_analysis import to_decimal


class MarketWorker:
    async def watchlist(self) -> list[str]:
        async with SessionFactory() as db:
            rows = (await db.execute(select(BotSettings.selected_symbols))).scalars().all()
        symbols: list[str] = []
        for row in rows:
            symbols.extend([str(s).upper().replace("/", "") for s in (row or [])])
        return list(dict.fromkeys(symbols + DEFAULT_WATCHLIST))[:20]

    async def run(self) -> None:
        symbols = await self.watchlist()
        market = "FUTURES" if settings.binance_environment == "TESTNET" and settings.futures_enabled else "SPOT"
        market_stream.start(symbols, market)
        logger.info("Market worker started for %s", symbols)
        client = BinanceClient(environment=settings.binance_environment)
        try:
            while True:
                for symbol in symbols:
                    try:
                        payload = await client.ticker_price(symbol, market)
                        market_stream.latest[symbol] = (
                            to_decimal(payload["price"]), datetime.now(timezone.utc)
                        )
                    except Exception:
                        pass
                async with SessionFactory() as db:
                    for status in (await db.execute(select(BotStatus))).scalars().all():
                        status.last_heartbeat = datetime.now(timezone.utc)
                    await db.commit()
                await asyncio.sleep(max(10, settings.worker_poll_seconds))
        finally:
            await market_stream.stop()
            await client.aclose()


market_worker = MarketWorker()
