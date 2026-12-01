"""Deterministic synthetic candles for offline tests (not live market data)."""
from __future__ import annotations

import time
from decimal import Decimal


def make_klines(start: float = 100.0, slope: float = 0.2, count: int = 220,
                interval_ms: int = 3_600_000) -> list[list]:
    now_ms = int(time.time() * 1000)
    rows = []
    price = start
    for i in range(count):
        open_price = price
        price = max(1.0, price + slope * (1 + 0.3 * (i % 5)))
        high = max(open_price, price) * 1.003
        low = min(open_price, price) * 0.997
        close = price
        volume = 100 + (i % 10) * 5
        open_time = now_ms - (count - i) * interval_ms
        rows.append([open_time, str(open_price), str(high), str(low), str(close),
                     str(volume), open_time + interval_ms - 1, "0", "0", "0", "0", "0"])
    return rows


def rules(symbol: str = "BTCUSDT", min_notional: str = "5", step: str = "0.00000001"):
    from app.exchange.exchange_validator import SymbolRules
    return SymbolRules(symbol, "TRADING", symbol[:-4], "USDT", Decimal(step), Decimal(step),
                       Decimal(step), Decimal("1000000"), Decimal(min_notional))
