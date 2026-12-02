"""Multi-symbol market scanner over validated public market data."""
from __future__ import annotations

from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from app.config import DEFAULT_WATCHLIST, settings
from app.dependencies import ensure_bot_settings
from app.exchange.binance_client import BinanceClient
from app.intelligence.technical_analysis import analyze_klines, to_decimal


class MarketScanner:
    def __init__(self, client: BinanceClient | None = None):
        self.client = client

    async def watchlist(self, db: AsyncSession, user_id: int) -> list[str]:
        bot = await ensure_bot_settings(user_id, db)
        selected = [str(s).upper().replace("/", "") for s in (bot.selected_symbols or [])]
        return list(dict.fromkeys(selected + DEFAULT_WATCHLIST))[:15]

    async def scan(self, db: AsyncSession, user_id: int, market: str = "SPOT",
                   interval: str = "1h") -> dict[str, Any]:
        client = self.client or BinanceClient(environment=settings.binance_environment)
        owns = self.client is None
        items: list[dict[str, Any]] = []
        errors: list[str] = []
        try:
            for symbol in await self.watchlist(db, user_id):
                try:
                    ticker = await client.ticker_24hr(symbol, market)
                    klines = await client.klines(symbol, interval, 200, market)
                    snapshot = analyze_klines(symbol, interval, klines)
                    items.append({
                        "symbol": symbol, "status": snapshot.status,
                        "price": str(snapshot.price) if snapshot.price else str(to_decimal(ticker.get("lastPrice"))),
                        "change_percent": str(to_decimal(ticker.get("priceChangePercent"))),
                        "trend": snapshot.trend, "volatility": snapshot.volatility,
                        "momentum": snapshot.momentum, "as_of": snapshot.as_of.isoformat() if snapshot.as_of else None,
                        "reason": snapshot.summary if snapshot.status != "OK" else None,
                    })
                except Exception as exc:
                    errors.append(f"{symbol}: {type(exc).__name__}")
        finally:
            if owns:
                await client.aclose()
        return {"items": items, "errors": errors, "market": market, "interval": interval}


market_scanner = MarketScanner()
