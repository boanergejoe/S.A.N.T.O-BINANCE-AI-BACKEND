"""End-to-end smoke flow: public endpoints, auth, signal analysis and paper fill."""
from __future__ import annotations

from decimal import Decimal

from app.dependencies import ensure_paper_account
from app.execution.order_manager import ExecutionRequest, OrderManager
from app.intelligence.signal_generator import SignalDraft
from tests.conftest import auth_headers
from tests.test_execution import fake_client


async def test_smoke_flow(client, db, user, monkeypatch):
    headers = auth_headers()

    public = await client.get("/health")
    assert public.status_code == 200
    assert public.json()["status"] == "success"
    assert public.json()["data"]["status"] == "ok"

    docs = await client.get("/docs")
    assert docs.status_code == 200
    assert b"swagger-ui" in docs.content.lower()

    dashboard = await client.get("/api/v1/dashboard/overview", headers=headers)
    assert dashboard.status_code == 200
    assert dashboard.json()["data"]["trading_mode"] == "PAPER"

    draft = SignalDraft(symbol="BTCUSDT", market="SPOT", signal="HOLD", strategy="NO_TRADE",
                        confidence=Decimal("0"), risk_status="NOT_APPROVED",
                        reason="Waiting for validated market conditions", status="OK")

    async def fake_generate(*args, **kwargs):
        return draft

    monkeypatch.setattr("app.api.signals.signal_generator.generate", fake_generate)
    analysed = await client.post("/api/v1/signals/analyse", headers=headers,
                                 json={"symbol": "BTCUSDT"})
    assert analysed.status_code == 200
    assert analysed.json()["data"]["signal"] == "HOLD"

    await ensure_paper_account(user.id, db)
    await db.commit()
    manager = OrderManager(client=fake_client())
    result = await manager.execute(db, user, ExecutionRequest(
        symbol="BTCUSDT", side="BUY", stop_loss=Decimal("99"), take_profit=Decimal("102"),
        idempotency_key="smoke-flow-1", source="SMOKE_TEST",
    ))
    await db.commit()
    assert result["status"] == "FILLED"
    assert result["simulated"] is True

    orders = await client.get("/api/v1/orders", headers=headers)
    assert orders.status_code == 200
    assert orders.json()["data"]["total"] == 1

    positions = await client.get("/api/v1/positions", headers=headers)
    assert positions.status_code == 200
    assert positions.json()["data"]["total"] == 1

    portfolio = await client.get("/api/v1/portfolio", headers=headers)
    assert portfolio.status_code == 200
    assert portfolio.json()["data"]["simulated"] is True
