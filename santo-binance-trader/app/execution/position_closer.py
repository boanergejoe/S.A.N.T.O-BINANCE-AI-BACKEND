"""Submit and account for an exchange-backed position close."""
from __future__ import annotations

from decimal import Decimal

from app.core.exceptions import ExchangeError, NotConfiguredError
from app.database.models import CompletedTrade, TradingOrder, TradingPosition, User
from app.execution.position_manager import position_manager
from app.exchange.binance_client import BinanceClient, client_order_id
from app.exchange.binance_futures import BinanceFuturesAdapter
from app.exchange.binance_spot import BinanceSpotAdapter


async def close_exchange_position(
    db, user: User, position: TradingPosition, order: TradingOrder,
    client: BinanceClient, reason: str = "MANUAL",
) -> CompletedTrade:
    if position.simulated or order.execution_mode not in ("TESTNET", "LIVE"):
        raise NotConfiguredError("Exchange close requires a non-simulated TESTNET or LIVE position")

    market = position.market_type.upper()
    side = "SELL" if position.side == "LONG" else "BUY"
    close_id = client_order_id("POSITION_CLOSE", str(position.id))
    params = {
        "quantity": str(position.quantity),
        "newClientOrderId": close_id,
    }
    if market == "FUTURES":
        params["reduceOnly"] = "true"
        adapter = BinanceFuturesAdapter(client)
    elif market == "SPOT":
        params["newOrderRespType"] = "FULL"
        adapter = BinanceSpotAdapter(client)
    else:
        raise NotConfiguredError(f"Unsupported position market: {market}")

    try:
        result = await adapter.query_order(position.symbol, client_order_id=close_id)
    except ExchangeError as lookup_error:
        if (lookup_error.details or {}).get("binance_code") != -2013:
            raise ExchangeError(
                "Could not confirm whether a prior position-close order exists"
            ) from lookup_error
        try:
            result = await adapter.place_order(position.symbol, side, "MARKET", params)
        except Exception as submit_error:
            try:
                result = await adapter.query_order(position.symbol, client_order_id=close_id)
            except Exception as query_error:
                raise ExchangeError(
                    "Position close status is unknown; the position remains open for reconciliation"
                ) from query_error
            if not result:
                raise ExchangeError(
                    "Position close status is unknown; the position remains open for reconciliation"
                ) from submit_error

    executed = Decimal(str(result.get("executedQty") or result.get("cumQty") or "0"))
    requested = Decimal(str(position.quantity))
    if str(result.get("status", "")).upper() != "FILLED" or executed < requested:
        raise ExchangeError(
            "Binance did not confirm a complete position close; reconcile the exchange order"
        )

    fill_price = Decimal(str(result.get("avgPrice") or result.get("price") or "0"))
    if fill_price <= 0:
        quote_quantity = result.get("cummulativeQuoteQty") or result.get("cumQuote")
        if quote_quantity and executed > 0:
            fill_price = Decimal(str(quote_quantity)) / executed
        else:
            fills = result.get("fills") or []
            total_quote = sum(
                (Decimal(str(fill.get("price", "0"))) *
                 Decimal(str(fill.get("qty", "0"))) for fill in fills),
                Decimal("0"),
            )
            total_quantity = sum(
                (Decimal(str(fill.get("qty", "0"))) for fill in fills),
                Decimal("0"),
            )
            if total_quantity > 0:
                fill_price = total_quote / total_quantity
    if fill_price <= 0:
        raise ExchangeError(
            "Binance confirmed the close but returned no usable fill price; reconcile the position"
        )

    return await position_manager.close(
        db, position, fill_price, reason=reason, exchange_confirmed=True
    )
