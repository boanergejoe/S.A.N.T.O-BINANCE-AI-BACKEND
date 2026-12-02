"""Binance Spot adapter. Separate rules from Futures."""
from __future__ import annotations

from decimal import Decimal
from typing import Any

from app.config import settings
from app.core.exceptions import ExchangeError, NotConfiguredError
from app.exchange.binance_client import BinanceClient
from app.exchange.exchange_validator import (
    ensure_trading_permissions, parse_symbol_rules, validate_account_permissions,
)


class BinanceSpotAdapter:
    market = "SPOT"

    def __init__(self, client: BinanceClient | None = None):
        self.client = client or BinanceClient()

    async def connectivity(self) -> dict[str, Any]:
        try:
            ping = await self.client.ping("SPOT")
            info = await self.client.exchange_info("SPOT")
        except Exception as exc:
            return {"connected": False, "status": "DISCONNECTED", "reason": str(exc)}
        return {
            "connected": True,
            "status": "CONNECTED",
            "environment": self.client.environment,
            "server_time": ping.get("serverTime") if isinstance(ping, dict) else None,
            "symbol_count": len(info.get("symbols", [])),
        }

    async def verify_credentials(self) -> dict[str, Any]:
        account = await self.client.spot_account()
        problems = validate_account_permissions(account)
        if self.client.environment == "PRODUCTION" and not settings.live_trading_allowed:
            problems.append("Live trading is not authorized by server configuration")
        return {
            "status": "VERIFIED" if not problems else "INVALID",
            "environment": self.client.environment,
            "can_trade": bool(account.get("canTrade")),
            "permissions": {k: account.get(k) for k in
                            ("canTrade", "canWithdraw", "canDeposit", "isLocked") if k in account},
            "problems": problems,
            "balances": [
                {"asset": b.get("asset"), "free": b.get("free"), "locked": b.get("locked")}
                for b in account.get("balances", []) if b.get("asset") in ("USDT", "BTC", "ETH")
            ],
        }

    async def equity(self, asset: str = "USDT") -> Decimal:
        account = await self.client.spot_account()
        ensure_trading_permissions(account)
        return BinanceClient.equity_from_spot_account(account, asset)

    async def symbol_rules(self, symbol: str):
        info = await self.client.exchange_info("SPOT", symbol)
        return parse_symbol_rules(info, symbol)

    async def price(self, symbol: str) -> Decimal:
        payload = await self.client.ticker_price(symbol, "SPOT")
        return Decimal(payload["price"])

    async def open_orders(self, symbol: str | None = None) -> list[dict]:
        return await self.client.spot_open_orders(symbol)

    async def place_order(self, symbol: str, side: str, order_type: str, params: dict[str, Any]) -> dict:
        if self.client.environment == "PRODUCTION" and not settings.live_trading_allowed:
            raise NotConfiguredError("Live Spot trading is disabled")
        return await self.client.spot_new_order(symbol, side, order_type, params)

    async def cancel_order(self, symbol: str, order_id: str | None = None,
                           client_order_id: str | None = None) -> dict:
        return await self.client.spot_cancel_order(symbol, order_id, client_order_id)

    async def query_order(self, symbol: str, order_id: str | None = None,
                          client_order_id: str | None = None) -> dict:
        return await self.client.spot_query_order(symbol, order_id, client_order_id)

    async def my_trades(self, symbol: str, limit: int = 100) -> list[dict]:
        return await self.client.spot_my_trades(symbol, limit)

    @staticmethod
    def position_from_trade(symbol: str, price: Decimal, quantity: Decimal, side: str) -> dict[str, Any]:
        return {
            "symbol": symbol, "market_type": "SPOT",
            "side": "LONG" if side == "BUY" else "SHORT",
            "entry_price": price, "quantity": quantity,
            "note": "Spot exposure is represented as a local position record; exchange is source of truth for asset balances.",
        }
