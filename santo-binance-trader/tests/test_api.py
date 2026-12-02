"""Base44 endpoint smoke tests with consistent response envelopes."""
from __future__ import annotations

from app.config import settings
from app.intelligence.signal_generator import SignalDraft
from decimal import Decimal
from tests.conftest import auth_headers


async def test_root_is_not_a_404(client):
    response = await client.get("/")
    assert response.status_code == 200
    assert response.json() == {
        "status": "success",
        "data": {"docs": "/docs", "health": "/health"},
        "meta": None,
    }


async def test_dashboard_shape(client):
    response = await client.get("/api/v1/dashboard/overview", headers=auth_headers())
    assert response.status_code == 200
    data = response.json()["data"]
    for key in ("trading_mode", "bot_status", "account_balance", "available_balance",
                "unrealized_pnl", "realized_pnl", "open_positions", "daily_loss",
                "connection_status", "last_updated"):
        assert key in data
    assert data["trading_mode"] == "PAPER"
    assert data["account_balance"] == "50.00000000"


async def test_core_read_endpoints(client):
    headers = auth_headers()
    paths = [
        "/api/v1/portfolio", "/api/v1/portfolio/balances", "/api/v1/bot/status",
        "/api/v1/signals", "/api/v1/orders", "/api/v1/positions",
        "/api/v1/trades/history", "/api/v1/trades/performance",
        "/api/v1/risk/report", "/api/v1/risk/settings", "/api/v1/settings",
        "/api/v1/notifications", "/api/v1/reports/summary",
        "/api/v1/reports/strategy-performance", "/api/v1/exchange/status",
        "/api/v1/dashboard/performance", "/api/v1/health",
    ]
    for path in paths:
        response = await client.get(path, headers=headers)
        assert response.status_code == 200, (path, response.text)
        assert response.json()["status"] == "success"


async def test_secret_never_returned(client):
    response = await client.get("/api/v1/exchange/status", headers=auth_headers())
    assert response.status_code == 200
    assert settings.santo_service_token not in response.text
    assert "api_secret" not in response.text


async def test_settings_gate_rejects_live_mode(client):
    response = await client.put("/api/v1/settings", headers=auth_headers(), json={"trading_mode": "LIVE"})
    assert response.status_code == 409


async def test_user_can_select_testnet_mode_for_their_own_account(client):
    response = await client.put(
        "/api/v1/settings",
        headers=auth_headers(role="USER"),
        json={"trading_mode": "TESTNET"},
    )
    assert response.status_code == 200
    assert response.json()["data"]["trading_mode"] == "TESTNET"


async def test_pagination_envelope(client):
    response = await client.get("/api/v1/orders?page=2&page_size=10", headers=auth_headers())
    data = response.json()["data"]
    assert data["page"] == 2 and data["page_size"] == 10 and data["items"] == []


async def test_signal_analysis_endpoint(client, monkeypatch):
    draft = SignalDraft(symbol="BTCUSDT", market="SPOT", signal="HOLD", strategy="NO_TRADE",
                        confidence=Decimal("0"), risk_status="NOT_APPROVED",
                        reason="Waiting for validated market conditions", status="OK")

    async def fake_generate(*args, **kwargs):
        return draft

    monkeypatch.setattr("app.api.signals.signal_generator.generate", fake_generate)
    response = await client.post("/api/v1/signals/analyse", headers=auth_headers(),
                                 json={"symbol": "BTCUSDT"})
    assert response.status_code == 200
    data = response.json()["data"]
    assert data["signal"] == "HOLD"
    assert data["risk_status"] == "NOT_APPROVED"
    assert data["entry_price"] is None


async def test_cors_rejects_unconfigured_origin(client):
    response = await client.options("/api/v1/portfolio", headers={
        "Origin": "https://evil.example",
        "Access-Control-Request-Method": "GET",
    })
    assert response.headers.get("access-control-allow-origin") is None


async def test_cors_allows_base44_origin_and_exchange_headers(client):
    response = await client.options("/api/v1/exchange/connect", headers={
        "Origin": "https://test.base44.app",
        "Access-Control-Request-Method": "POST",
        "Access-Control-Request-Headers": (
            "content-type,x-santo-service-token,x-santo-user-assertion"
        ),
    })
    assert response.status_code == 200
    assert response.headers["access-control-allow-origin"] == "https://test.base44.app"
    assert "X-Santo-User-Assertion" in response.headers["access-control-allow-headers"]


async def test_unknown_order_cancellation_requires_reconciliation(client, db, user):
    from app.database.models import TradingOrder
    order = TradingOrder(
        user_id=user.id, idempotency_key="unknown-cancel-test", symbol="BTCUSDT",
        side="BUY", quantity=Decimal("0.1"), price=Decimal("100"), status="UNKNOWN",
        execution_mode="TESTNET", simulated=False, exchange_order_id="exchange-123",
    )
    db.add(order)
    await db.commit()
    response = await client.post(f"/api/v1/orders/{order.id}/cancel", headers=auth_headers())
    assert response.status_code == 409
    assert "reconcil" in response.json()["error"]["message"].lower()
