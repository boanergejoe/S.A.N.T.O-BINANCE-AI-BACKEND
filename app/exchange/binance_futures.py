"""Binance USDⓈ-M Futures adapter. Disabled by default and gated server-side."""
from __future__ import annotations

from decimal import Decimal
from typing import Any

from app.config import settings
from app.core.exceptions import ExchangeError, NotConfiguredError
from app.exchange.binance_client import BinanceClient
from app.exchange.exchange_validator import ensure_trading_permissions, parse_symbol_rules, validate_account_permissions


class FuturesDisabledError(NotConfiguredError):
    code = "FUTURES_DISABLED"


class BinanceFuturesAdapter:
    market = "FUTURES"

    def __init__(self, client: BinanceClient | None = None):
        self.client = client or BinanceClient()

    def _ensure_enabled(self) -> None:
        if not settings.futures_trading_allowed:
            raise FuturesDisabledError(
                "USDⓈ-M Futures are disabled. Enable FUTURES_ENABLED and explicit live authorization on the server."
            )

    async def connectivity(self) -> dict[str, Any]:
        try:
            await self.client.ping("FUTURES")
            info = await self.client.exchange_info("FUTURES")
        except Exception as exc:
            return {"connected": False, "status": "DISCONNECTED", "reason": str(exc)}
        return {"connected": True, "status": "CONNECTED",
                "symbol_count": len(info.get("symbols", [])),
                "environment": self.client.environment}

    async def verify_credentials(self) -> dict[str, Any]:
        account = await self.client.futures_account()
        problems = validate_account_permissions(account, require_spot=False)
        if account.get("canTrade") is False:
            problems.append("API key does not permit futures trading")
        return {"status": "VERIFIED" if not problems else "INVALID",
                "environment": self.client.environment, "problems": problems,
                "wallet_balance": account.get("totalWalletBalance")}

    async def equity(self) -> Decimal:
        account = await self.client.futures_account()
        ensure_trading_permissions(account, require_spot=False)
        return BinanceClient.equity_from_futures_account(account)

    async def symbol_rules(self, symbol: str):
        info = await self.client.exchange_info("FUTURES", symbol)
        return parse_symbol_rules(info, symbol)

    async def price(self, symbol: str) -> Decimal:
        return Decimal((await self.client.ticker_price(symbol, "FUTURES"))["price"])

    async def positions(self) -> list[dict]:
        self._ensure_enabled()
        return await self.client.futures_position_risk()

    async def open_orders(self, symbol: str | None = None) -> list[dict]:
        self._ensure_enabled()
        return await self.client.futures_open_orders(symbol)

    async def place_order(self, symbol: str, side: str, order_type: str, params: dict[str, Any]) -> dict:
        self._ensure_enabled()
        if params.get("reduceOnly") and not settings.futures_trading_allowed:
            raise FuturesDisabledError("Reduce-only orders require futures to be enabled")
        return await self.client.futures_new_order(symbol, side, order_type, params)

    async def cancel_order(self, symbol: str, order_id: str | None = None,
                           client_order_id: str | None = None) -> dict:
        self._ensure_enabled()
        return await self.client.futures_cancel_order(symbol, order_id, client_order_id)

    async def query_order(self, symbol: str, order_id: str | None = None,
                          client_order_id: str | None = None) -> dict:
        self._ensure_enabled()
        return await self.client.futures_query_order(symbol, order_id, client_order_id)

    async def my_trades(self, symbol: str, limit: int = 100) -> list[dict]:
        self._ensure_enabled()
        return await self.client.futures_my_trades(symbol, limit)

    async def set_leverage_one(self, symbol: str) -> dict:
        self._ensure_enabled()
        return await self.client.futures_change_leverage(symbol, 1)
