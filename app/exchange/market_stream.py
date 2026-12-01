"""WebSocket market data manager with cached latest prices and automatic reconnect."""
from __future__ import annotations

import asyncio
import json
from datetime import datetime, timezone

import websockets

from app.config import settings
from app.core.exceptions import DataUnavailableError
from app.core.logging import logger

WS_BASE = {
    ("SPOT", "TESTNET"): "wss://stream.testnet.binance.vision/ws",
    ("SPOT", "PRODUCTION"): "wss://stream.binance.com:9443/ws",
    ("FUTURES", "TESTNET"): "wss://demo-fstream.binance.com/ws",
    ("FUTURES", "PRODUCTION"): "wss://fstream.binance.com/ws",
}


class MarketStream:
    def __init__(self, environment: str | None = None):
        self.environment = (environment or settings.binance_environment).upper()
        self.latest: dict[str, tuple[object, datetime]] = {}
        self._task: asyncio.Task | None = None
        self._running = False

    @staticmethod
    def _price_from_trade(payload: dict) -> object | None:
        if "p" in payload:
            return payload["p"]
        if payload.get("e") == "24hrTicker" and "c" in payload:
            return payload["c"]
        return None

    async def _listen(self, symbols: list[str], market: str) -> None:
        streams = "/".join(f"{s.lower()}@trade" for s in symbols)
        url = f"{WS_BASE[(market.upper(), self.environment)]}/{streams}"
        while self._running:
            try:
                async with websockets.connect(url, ping_interval=20, close_timeout=5) as ws:
                    async for message in ws:
                        payload = json.loads(message)
                        price = self._price_from_trade(payload)
                        symbol = payload.get("s")
                        if price is not None and symbol:
                            self.latest[symbol.upper()] = (price, datetime.now(timezone.utc))
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                logger.warning("Market stream disconnected (%s); reconnecting", type(exc).__name__)
                await asyncio.sleep(2)

    def start(self, symbols: list[str], market: str = "SPOT") -> None:
        if self._running:
            return
        self._running = True
        self._task = asyncio.create_task(self._listen(symbols, market))

    async def stop(self) -> None:
        self._running = False
        if self._task:
            self._task.cancel()
            try:
                await self._task
            except (asyncio.CancelledError, Exception):
                pass
            self._task = None

    def get_price(self, symbol: str, max_age_seconds: int | None = None):
        entry = self.latest.get(symbol.upper())
        if not entry:
            raise DataUnavailableError(f"No WebSocket price for {symbol}")
        price, ts = entry
        age = (datetime.now(timezone.utc) - ts).total_seconds()
        if max_age_seconds and age > max_age_seconds:
            raise DataUnavailableError(f"WebSocket price for {symbol} is stale ({age:.0f}s)")
        return price


market_stream = MarketStream()
