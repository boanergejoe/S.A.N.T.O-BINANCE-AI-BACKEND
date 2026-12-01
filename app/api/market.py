"""Public market data endpoints (all values come from Binance or explicit unavailable status)."""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Literal

from fastapi import APIRouter, Query

from app.api.router import ok
from app.dependencies import CurrentUser, DbDep
from app.exchange.binance_client import BinanceClient
from app.intelligence.signal_generator import signal_generator
from app.intelligence.technical_analysis import analyze_klines, to_decimal
from app.services.market_scanner import market_scanner

router = APIRouter(prefix="/market", tags=["market"])


@router.get("/prices")
async def prices(
    user: CurrentUser,
    symbols: list[str] = Query(default=["BTCUSDT", "ETHUSDT", "BNBUSDT", "SOLUSDT", "XRPUSDT"]),
    market_type: Literal["SPOT", "FUTURES"] = "SPOT",
) -> dict:
    client = BinanceClient()
    items = []
    try:
        for symbol in symbols[:30]:
            symbol = symbol.upper().replace("/", "")
            try:
                payload = await client.ticker_price(symbol, market_type)
                items.append({"symbol": symbol, "price": str(to_decimal(payload["price"])),
                              "source": "BINANCE", "stale": False})
            except Exception as exc:
                items.append({"symbol": symbol, "price": None, "source": "UNAVAILABLE",
                              "stale": True, "reason": type(exc).__name__})
    finally:
        await client.aclose()
    return ok({"prices": items, "as_of": datetime.now(timezone.utc).isoformat()})


@router.get("/candles")
async def candles(
    user: CurrentUser, symbol: str = Query(...), interval: str = "1h",
    limit: int = Query(200, ge=30, le=1000),
    market_type: Literal["SPOT", "FUTURES"] = "SPOT",
) -> dict:
    client = BinanceClient()
    try:
        rows = await client.klines(symbol.upper().replace("/", ""), interval, limit, market_type)
    finally:
        await client.aclose()
    return ok({"symbol": symbol.upper(), "interval": interval,
               "candles": [{"open_time": r[0], "open": r[1], "high": r[2], "low": r[3],
                            "close": r[4], "volume": r[5]} for r in rows]})


@router.get("/analysis")
async def analysis(
    user: CurrentUser, symbol: str = Query(...), interval: str = "1h",
    limit: int = Query(200, ge=30, le=1000),
    market_type: Literal["SPOT", "FUTURES"] = "SPOT",
) -> dict:
    client = BinanceClient()
    try:
        rows = await client.klines(symbol.upper().replace("/", ""), interval, limit, market_type)
    finally:
        await client.aclose()
    snapshot = analyze_klines(symbol.upper().replace("/", ""), interval, rows)
    return ok(snapshot.to_dict())


@router.get("/scanner")
async def scanner(user: CurrentUser, db: DbDep, market_type: Literal["SPOT", "FUTURES"] = "SPOT",
                  interval: str = "1h") -> dict:
    return ok(await market_scanner.scan(db, user.id, market_type, interval))
