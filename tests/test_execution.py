"""Paper execution, idempotency and protective-order failure handling."""
from __future__ import annotations

from decimal import Decimal

import httpx
import pytest
from sqlalchemy import select, func

from app.core.exceptions import RiskRejectedError
from app.database.models import IdempotencyRecord, PaperAccount, TradingOrder, TradingPosition
from app.dependencies import ensure_paper_account
from app.execution.emergency_stop import activate
from app.execution.order_manager import ExecutionRequest, OrderManager
from app.execution.position_manager import position_manager
from app.execution.protective_orders import protective_orders
from app.exchange.binance_client import BinanceClient
from tests.helpers import rules

EXCHANGE_INFO = {
    "symbols": [{
        "symbol": "BTCUSDT", "status": "TRADING", "baseAsset": "BTC", "quoteAsset": "USDT",
        "filters": [
            {"filterType": "PRICE_FILTER", "tickSize": "0.01"},
            {"filterType": "LOT_SIZE", "stepSize": "0.00001", "minQty": "0.00001", "maxQty": "100"},
            {"filterType": "MIN_NOTIONAL", "minNotional": "5"},
        ],
    }]
}


def fake_client() -> BinanceClient:
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("/ticker/price"):
            return httpx.Response(200, json={"symbol": "BTCUSDT", "price": "100.00"})
        if request.url.path.endswith("/exchangeInfo"):
            return httpx.Response(200, json=EXCHANGE_INFO)
        return httpx.Response(404, json={"code": -1121, "msg": "unexpected test path"})

    return BinanceClient(environment="TESTNET", client=httpx.AsyncClient(transport=httpx.MockTransport(handler)))


async def test_paper_order_end_to_end(user, db):
    await ensure_paper_account(user.id, db)
    await db.commit()
    manager = OrderManager(client=fake_client())
    result = await manager.execute(db, user, ExecutionRequest(
        symbol="BTCUSDT", side="BUY", stop_loss=Decimal("99"), take_profit=Decimal("102"),
        idempotency_key="test-entry-1", source="TEST",
    ))
    await db.commit()
    assert result["status"] == "FILLED"
    assert result["simulated"] is True
    assert result["protective_status"] == "LOCAL_MONITOR"
    position = (await db.execute(select(TradingPosition).where(
        TradingPosition.user_id == user.id))).scalar_one()
    assert position.status == "OPEN"
    assert position.stop_loss == Decimal("99")


async def test_duplicate_order_prevention(user, db):
    await ensure_paper_account(user.id, db)
    await db.commit()
    manager = OrderManager(client=fake_client())
    request = ExecutionRequest(symbol="BTCUSDT", side="BUY", stop_loss=Decimal("99"),
                               take_profit=Decimal("102"), idempotency_key="same-key")
    first = await manager.execute(db, user, request)
    await db.commit()
    second = await manager.execute(db, user, request)
    await db.commit()
    assert first["idempotent_replay"] is False
    assert second["idempotent_replay"] is True
    count = (await db.execute(select(func.count()).select_from(TradingOrder).where(
        TradingOrder.user_id == user.id))).scalar()
    assert count == 1


async def test_paper_close_realises_pnl(user, db):
    await ensure_paper_account(user.id, db)
    await db.commit()
    manager = OrderManager(client=fake_client())
    await manager.execute(db, user, ExecutionRequest(
        symbol="BTCUSDT", side="BUY", stop_loss=Decimal("99"), take_profit=Decimal("102"),
        idempotency_key="close-test"))
    position = (await db.execute(select(TradingPosition).where(
        TradingPosition.user_id == user.id))).scalar_one()
    trade = await position_manager.close(db, position, Decimal("100"))
    await db.commit()
    assert trade.simulated is True
    assert trade.realized_pnl < 0  # slippage + fees are honoured
    account = (await db.execute(select(PaperAccount).where(PaperAccount.user_id == user.id))).scalar_one()
    assert account.cash_balance < account.starting_balance


async def test_protective_failure_triggers_emergency(user, db):
    await ensure_paper_account(user.id, db)
    await db.commit()
    manager = OrderManager(client=fake_client())
    await manager.execute(db, user, ExecutionRequest(
        symbol="BTCUSDT", side="BUY", stop_loss=Decimal("99"), take_profit=Decimal("102"),
        idempotency_key="protection-test"))
    position = (await db.execute(select(TradingPosition).where(
        TradingPosition.user_id == user.id))).scalar_one()
    status = await protective_orders.place(db, user, position, None, None, "PAPER")
    await db.commit()
    assert status == "FAILED"
    assert position.protective_status == "FAILED"
    from app.dependencies import ensure_bot_status
    bot = await ensure_bot_status(user.id, db)
    assert bot.emergency_stop is True
    await activate(db, user, "already active")  # idempotently records another event


async def test_requested_quantity_smaller_than_budget_is_honoured(user, db):
    await ensure_paper_account(user.id, db)
    await db.commit()
    manager = OrderManager(client=fake_client())
    result = await manager.execute(db, user, ExecutionRequest(
        symbol="BTCUSDT", side="BUY", stop_loss=Decimal("99"), take_profit=Decimal("102"),
        quantity=Decimal("0.1"), idempotency_key="smaller-requested-qty", source="TEST",
    ))
    await db.commit()
    assert result["status"] == "FILLED"
    assert Decimal(result["quantity"]) == Decimal("0.1")
    order = (await db.execute(select(TradingOrder).where(
        TradingOrder.user_id == user.id))).scalar_one()
    assert order.quantity == Decimal("0.1")


async def test_rejected_order_persists_audit_and_idempotency(user, db):
    await ensure_paper_account(user.id, db)
    await db.commit()
    manager = OrderManager(client=fake_client())
    with pytest.raises(RiskRejectedError):
        await manager.execute(db, user, ExecutionRequest(
            symbol="BTCUSDT", side="BUY", stop_loss=Decimal("99"),
            quantity=Decimal("100"), idempotency_key="oversized-request", source="TEST",
        ))
    rejected = (await db.execute(select(TradingOrder).where(
        TradingOrder.user_id == user.id, TradingOrder.status == "REJECTED"))).scalar_one()
    assert rejected.reject_reason
    record = (await db.execute(select(IdempotencyRecord).where(
        IdempotencyRecord.user_id == user.id,
        IdempotencyRecord.key == "oversized-request"))).scalar_one()
    assert record.response["status"] == "REJECTED"


async def test_submitted_limit_does_not_open_position(user, db, monkeypatch):
    await ensure_paper_account(user.id, db)
    await db.commit()
    manager = OrderManager(client=fake_client())

    async def fake_equity(*args, **kwargs):
        return Decimal("50"), Decimal("1")

    monkeypatch.setattr(manager, "_equity", fake_equity)

    class NewOrderAdapter:
        async def place_order(self, *args, **kwargs):
            return {"orderId": "12345", "status": "NEW",
                    "origQty": "0.10000000", "executedQty": "0"}

        async def query_order(self, *args, **kwargs):
            return {}

    manager.spot_adapter = NewOrderAdapter()
    result = await manager.execute(db, user, ExecutionRequest(
        symbol="BTCUSDT", side="BUY", order_type="LIMIT", price=Decimal("100"),
        stop_loss=Decimal("99"), take_profit=Decimal("102"),
        idempotency_key="resting-limit", source="TEST", execution_mode="TESTNET",
        rules=rules(), market_price=Decimal("100"),
    ))
    await db.commit()
    assert result["status"] == "SUBMITTED"
    assert result["position_id"] is None
    positions = (await db.execute(select(func.count()).select_from(TradingPosition).where(
        TradingPosition.user_id == user.id))).scalar()
    assert positions == 0
    order = (await db.execute(select(TradingOrder).where(
        TradingOrder.user_id == user.id))).scalar_one()
    assert order.status == "SUBMITTED"
