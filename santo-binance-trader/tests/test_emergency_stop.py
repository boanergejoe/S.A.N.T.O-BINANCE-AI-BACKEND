"""Emergency stop persistence, selective cancellation and explicit reset."""
from __future__ import annotations

from decimal import Decimal

from sqlalchemy import select

from app.database.models import BotStatus, RiskEvent, TradingOrder
from app.execution.emergency_stop import cancel_pending_entry_orders
from tests.conftest import auth_headers


async def test_emergency_stop_via_api_blocks_orders(client, user, db):
    response = await client.post("/api/v1/bot/emergency-stop", headers=auth_headers())
    assert response.status_code == 200
    assert response.json()["data"]["emergency_stop"] is True
    order_response = await client.post("/api/v1/orders", headers=auth_headers(), json={
        "symbol": "BTCUSDT", "side": "BUY", "market_type": "SPOT",
        "quantity": "0.1", "stop_loss": "99", "take_profit": "102",
    })
    assert order_response.status_code == 409
    assert order_response.json()["error"]["code"] == "EMERGENCY_STOP_ACTIVE"
    status = (await db.execute(select(BotStatus).where(BotStatus.user_id == user.id))).scalar_one()
    assert status.emergency_stop is True


async def test_cancel_only_pending_entry_orders(user, db):
    entry = TradingOrder(user_id=user.id, symbol="BTCUSDT", market_type="SPOT", side="BUY",
                         order_type="LIMIT", quantity=Decimal("0.1"), price=Decimal("100"),
                         status="SUBMITTED", execution_mode="PAPER", simulated=True,
                         idempotency_key="entry")
    protective = TradingOrder(user_id=user.id, symbol="BTCUSDT", market_type="SPOT", side="SELL",
                              order_type="STOP_LOSS_LIMIT", quantity=Decimal("0.1"),
                              price=Decimal("99"), status="SUBMITTED", execution_mode="PAPER",
                              simulated=True, idempotency_key="protection")
    db.add_all([entry, protective])
    await db.commit()
    cancelled = await cancel_pending_entry_orders(db, user.id)
    await db.commit()
    assert cancelled == 1
    assert entry.status == "CANCELLED"
    assert protective.status == "SUBMITTED"


async def test_reset_requires_authorization_and_persists(client, user, db):
    await client.post("/api/v1/bot/emergency-stop", headers=auth_headers())
    denied = await client.post("/api/v1/bot/reset-emergency-stop", headers=auth_headers(),
                               json={"authorization": "no"})
    assert denied.status_code == 422
    reset = await client.post("/api/v1/bot/reset-emergency-stop", headers=auth_headers(),
                              json={"authorization": "operator-approved-restart-2026"})
    assert reset.status_code == 200
    assert reset.json()["data"]["emergency_stop"] is False
    assert reset.json()["data"]["status"] == "PAUSED"
    events = (await db.execute(select(RiskEvent).where(RiskEvent.user_id == user.id))).scalars().all()
    assert any(e.event_type == "EMERGENCY_STOP_RESET" for e in events)
