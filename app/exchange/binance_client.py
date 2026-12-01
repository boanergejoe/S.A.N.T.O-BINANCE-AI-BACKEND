"""Binance REST adapter. Uses official Spot and USDⓈ-M Futures REST endpoints.

Spot: https://api.binance.com | Testnet: https://testnet.binance.vision
Futures: https://fapi.binance.com | Demo: https://demo-fapi.binance.com
Signed requests use HMAC-SHA256 with timestamp and recvWindow <= 60000.
"""
from __future__ import annotations

import asyncio
import hashlib
import hmac
import time
from decimal import Decimal
from typing import Any

import httpx

from app.config import settings
from app.core.exceptions import ExchangeError, NotConfiguredError

ENDPOINTS = {
    ("SPOT", "TESTNET"): "https://testnet.binance.vision",
    ("SPOT", "PRODUCTION"): "https://api.binance.com",
    ("FUTURES", "TESTNET"): "https://demo-fapi.binance.com",
    ("FUTURES", "PRODUCTION"): "https://fapi.binance.com",
}

ERROR_HINTS = {
    -1003: "EXCHANGE_RATE_LIMIT", -1013: "INVALID_QUANTITY", -1022: "INVALID_SIGNATURE",
    -1111: "PRECISION_VIOLATION", -1121: "INVALID_SYMBOL", -2010: "INSUFFICIENT_BALANCE",
    -2011: "UNKNOWN_ORDER", -2014: "INVALID_API_KEY", -2015: "INVALID_API_PERMISSIONS",
    -2019: "INSUFFICIENT_MARGIN", -2100: "INVALID_TRIGGER_PRICE", -4164: "MIN_NOTIONAL_VIOLATION",
    -4131: "FILTER_NOT_ALLOWED", -4046: "REDUCE_ONLY_REQUIRED",
}


def client_order_id(*parts: str) -> str:
    """Deterministic Binance-safe client order id (<=36 chars) from an idempotency key."""
    digest = hashlib.sha256("|".join(parts).encode()).hexdigest()[:28]
    return f"SANTO_{digest}"


class BinanceClient:
    def __init__(
        self,
        environment: str | None = None,
        api_key: str = "",
        api_secret: str = "",
        client: httpx.AsyncClient | None = None,
        timeout: float | None = None,
    ):
        self.environment = (environment or settings.binance_environment).upper()
        self.api_key = api_key or settings.binance_api_key
        self.api_secret = api_secret or settings.binance_api_secret
        self._owns_client = client is None
        self.client = client or httpx.AsyncClient(
            timeout=timeout or settings.request_timeout_seconds,
            limits=httpx.Limits(max_connections=20, max_keepalive_connections=5),
        )

    async def __aenter__(self) -> "BinanceClient":
        return self

    async def __aexit__(self, *args: Any) -> None:
        await self.aclose()

    async def aclose(self) -> None:
        if self._owns_client:
            await self.client.aclose()

    def _base(self, market: str) -> str:
        return ENDPOINTS[(market.upper(), self.environment)]

    def _path(self, market: str, path: str) -> str:
        prefix = "/api/v3" if market.upper() == "SPOT" else "/fapi/v1"
        if path.startswith("/fapi/") or path.startswith("/api/"):
            return path
        return prefix + (path if path.startswith("/") else "/" + path)

    def _signed_params(self, params: dict[str, Any]) -> dict[str, str]:
        if not self.api_key or not self.api_secret:
            raise NotConfiguredError("Binance credentials are not configured",
                                     details={"hint": "Paper mode or Testnet credentials required"})
        payload = {k: str(v) for k, v in params.items() if v is not None}
        payload["timestamp"] = str(int(time.time() * 1000))
        payload["recvWindow"] = "5000"
        query = "&".join(f"{k}={v}" for k, v in sorted(payload.items()))
        signature = hmac.new(self.api_secret.encode(), query.encode(), hashlib.sha256).hexdigest()
        payload["signature"] = signature
        return payload

    def _headers(self, signed: bool) -> dict[str, str]:
        return {"X-MBX-APIKEY": self.api_key} if signed else {}

    @staticmethod
    def _interpret(payload: dict[str, Any], status: int) -> ExchangeError:
        code = payload.get("code")
        msg = payload.get("msg") or payload.get("message") or "Binance API error"
        return ExchangeError(
            f"{ERROR_HINTS.get(code, 'EXCHANGE_ERROR')}: {msg}",
            details={"binance_code": code, "http_status": status},
        )

    async def request(
        self,
        method: str,
        path: str,
        *,
        market: str = "SPOT",
        params: dict[str, Any] | None = None,
        signed: bool = False,
        retry: bool = True,
    ) -> Any:
        """Safe retries only for GET/public calls. Order submissions are never retried here."""
        params = dict(params or {})
        data = self._signed_params(params) if signed else {k: str(v) for k, v in params.items() if v is not None}
        url = self._base(market) + self._path(market, path)
        attempts = 3 if retry and method.upper() == "GET" else 1
        last_exc: Exception | None = None
        for attempt in range(attempts):
            try:
                response = await self.client.request(
                    method.upper(), url, params=data, headers=self._headers(signed)
                )
            except (httpx.TimeoutException, httpx.NetworkError) as exc:
                last_exc = exc
                if attempt + 1 < attempts:
                    await asyncio.sleep(0.05 * (2 ** attempt))
                    continue
                raise ExchangeError(f"Network error contacting Binance: {type(exc).__name__}") from exc
            try:
                payload = response.json()
            except ValueError:
                payload = {"msg": response.text[:200]}
            if response.status_code >= 400 or (isinstance(payload, dict) and "code" in payload and "msg" in payload):
                error = self._interpret(payload if isinstance(payload, dict) else {}, response.status_code)
                retryable = response.status_code == 429 or response.status_code >= 500
                if retryable and attempt + 1 < attempts:
                    last_exc = error
                    await asyncio.sleep(0.05 * (2 ** attempt))
                    continue
                raise error
            return payload
        raise ExchangeError("Binance request failed after retries") from last_exc

    # ----- Public market data -----
    async def ping(self, market: str = "SPOT") -> dict:
        return await self.request("GET", "/ping", market=market)

    async def server_time(self, market: str = "SPOT") -> dict:
        return await self.request("GET", "/time", market=market)

    async def exchange_info(self, market: str = "SPOT", symbol: str | None = None) -> dict:
        params = {"symbol": symbol} if symbol else None
        return await self.request("GET", "/exchangeInfo", market=market, params=params)

    async def ticker_price(self, symbol: str, market: str = "SPOT") -> dict:
        return await self.request("GET", "/ticker/price", market=market, params={"symbol": symbol})

    async def ticker_24hr(self, symbol: str, market: str = "SPOT") -> dict:
        return await self.request("GET", "/ticker/24hr", market=market, params={"symbol": symbol})

    async def klines(self, symbol: str, interval: str = "1h", limit: int = 200,
                     market: str = "SPOT") -> list[list[Any]]:
        return await self.request(
            "GET", "/klines", market=market,
            params={"symbol": symbol, "interval": interval, "limit": min(int(limit), 1000)},
        )

    async def order_book(self, symbol: str, limit: int = 20, market: str = "SPOT") -> dict:
        return await self.request("GET", "/depth", market=market,
                                  params={"symbol": symbol, "limit": min(int(limit), 5000)})

    # ----- Spot account / trading -----
    async def spot_account(self) -> dict:
        return await self.request("GET", "/account", market="SPOT", signed=True)

    async def spot_open_orders(self, symbol: str | None = None) -> list[dict]:
        return await self.request("GET", "/openOrders", market="SPOT",
                                  params={"symbol": symbol} if symbol else None, signed=True)

    async def spot_new_order(self, symbol: str, side: str, order_type: str,
                             params: dict[str, Any]) -> dict:
        body = {"symbol": symbol, "side": side, "type": order_type, **params}
        if "newClientOrderId" not in body:
            body["newClientOrderId"] = client_order_id("SPOT", str(body.get("idempotencyKey", "")), symbol, side)
        body.pop("idempotencyKey", None)
        return await self.request("POST", "/order", market="SPOT", params=body,
                                  signed=True, retry=False)

    async def spot_cancel_order(self, symbol: str, order_id: str | None = None,
                                client_order_id: str | None = None) -> dict:
        params: dict[str, Any] = {"symbol": symbol}
        if order_id:
            params["orderId"] = order_id
        if client_order_id:
            params["newClientOrderId"] = client_order_id
        return await self.request("DELETE", "/order", market="SPOT", params=params,
                                  signed=True, retry=False)

    async def spot_query_order(self, symbol: str, order_id: str | None = None,
                               client_order_id: str | None = None) -> dict:
        params: dict[str, Any] = {"symbol": symbol}
        if order_id:
            params["orderId"] = order_id
        if client_order_id:
            params["origClientOrderId"] = client_order_id
        return await self.request("GET", "/order", market="SPOT", params=params, signed=True)

    async def spot_my_trades(self, symbol: str, limit: int = 100) -> list[dict]:
        return await self.request("GET", "/myTrades", market="SPOT",
                                  params={"symbol": symbol, "limit": limit}, signed=True)

    # ----- USDⓈ-M Futures -----
    async def futures_account(self) -> dict:
        return await self.request("GET", "/fapi/v2/account", market="FUTURES", signed=True)

    async def futures_position_risk(self, symbol: str | None = None) -> list[dict]:
        return await self.request("GET", "/fapi/v2/positionRisk", market="FUTURES",
                                  params={"symbol": symbol} if symbol else None, signed=True)

    async def futures_open_orders(self, symbol: str | None = None) -> list[dict]:
        return await self.request("GET", "/openOrders", market="FUTURES",
                                  params={"symbol": symbol} if symbol else None, signed=True)

    async def futures_new_order(self, symbol: str, side: str, order_type: str,
                                params: dict[str, Any]) -> dict:
        body = {"symbol": symbol, "side": side, "type": order_type, **params}
        if "newClientOrderId" not in body:
            body["newClientOrderId"] = client_order_id("FUTURES", str(body.get("idempotencyKey", "")), symbol, side)
        body.pop("idempotencyKey", None)
        return await self.request("POST", "/order", market="FUTURES", params=body,
                                  signed=True, retry=False)

    async def futures_cancel_order(self, symbol: str, order_id: str | None = None,
                                   client_order_id: str | None = None) -> dict:
        params: dict[str, Any] = {"symbol": symbol}
        if order_id:
            params["orderId"] = order_id
        if client_order_id:
            params["origClientOrderId"] = client_order_id
        return await self.request("DELETE", "/order", market="FUTURES", params=params,
                                  signed=True, retry=False)

    async def futures_query_order(self, symbol: str, order_id: str | None = None,
                                  client_order_id: str | None = None) -> dict:
        params: dict[str, Any] = {"symbol": symbol}
        if order_id:
            params["orderId"] = order_id
        if client_order_id:
            params["origClientOrderId"] = client_order_id
        return await self.request("GET", "/order", market="FUTURES", params=params, signed=True)

    async def futures_my_trades(self, symbol: str, limit: int = 100) -> list[dict]:
        return await self.request("GET", "/myTrades", market="FUTURES",
                                  params={"symbol": symbol, "limit": limit}, signed=True)

    async def futures_change_leverage(self, symbol: str, leverage: int = 1) -> dict:
        if leverage != 1:
            raise ExchangeError("Leverage above 1x is disabled")
        return await self.request("POST", "/fapi/v1/leverage", market="FUTURES",
                                  params={"symbol": symbol, "leverage": 1}, signed=True, retry=False)

    @staticmethod
    def equity_from_spot_account(account: dict, asset: str = "USDT") -> Decimal:
        for balance in account.get("balances", []):
            if balance.get("asset") == asset:
                return Decimal(balance["free"]) + Decimal(balance["locked"])
        return Decimal("0")

    @staticmethod
    def equity_from_futures_account(account: dict) -> Decimal:
        return Decimal(account.get("totalWalletBalance", "0"))
