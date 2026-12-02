"""Binance public market data with mocked HTTP responses."""
from __future__ import annotations

import json

import httpx

from app.exchange.binance_client import BinanceClient
from app.intelligence.technical_analysis import analyze_klines
from tests.helpers import make_klines


def mock_client(handler):
    return BinanceClient(environment="TESTNET", client=httpx.AsyncClient(transport=httpx.MockTransport(handler)))


async def test_ticker_price_parsing():
    calls = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(request.url.path)
        return httpx.Response(200, json={"symbol": "BTCUSDT", "price": "64000.12"})

    client = mock_client(handler)
    try:
        payload = await client.ticker_price("BTCUSDT", "SPOT")
        assert payload["price"] == "64000.12"
        assert calls == ["/api/v3/ticker/price"]
    finally:
        await client.aclose()


async def test_klines_and_indicators():
    candles = make_klines()

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json=candles)

    client = mock_client(handler)
    try:
        rows = await client.klines("BTCUSDT", "1h", 220, "SPOT")
        snapshot = analyze_klines("BTCUSDT", "1h", rows)
        assert snapshot.status == "OK"
        assert snapshot.price and snapshot.price > 0
        assert snapshot.indicators["rsi"] > 0
        assert snapshot.trend in ("UPTREND", "STRONG_UPTREND", "DOWNTREND", "STRONG_DOWNTREND", "RANGE")
    finally:
        await client.aclose()


async def test_exchange_error_interpretation():
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(400, json={"code": -1121, "msg": "Invalid symbol."})

    client = mock_client(handler)
    try:
        import pytest
        from app.core.exceptions import ExchangeError
        with pytest.raises(ExchangeError) as exc:
            await client.ticker_price("FAKE", "SPOT")
        assert "INVALID_SYMBOL" in str(exc.value)
        assert exc.value.details["binance_code"] == -1121
    finally:
        await client.aclose()


async def test_stale_or_missing_market_data_is_explicit():
    snapshot = analyze_klines("BTCUSDT", "1h", [])
    assert snapshot.status == "DATA_UNAVAILABLE"
    assert snapshot.price is None
    assert "no executable signal" in snapshot.summary.lower()


async def test_futures_uses_separate_endpoint():
    seen = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(str(request.url))
        return httpx.Response(200, json=[])

    client = mock_client(handler)
    try:
        await client.exchange_info("FUTURES", "BTCUSDT")
        assert seen[0].startswith("https://demo-fapi.binance.com/fapi/v1/exchangeInfo")
    finally:
        await client.aclose()
