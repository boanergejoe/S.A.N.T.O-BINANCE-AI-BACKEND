"""Authentication, authorization and user isolation."""
from __future__ import annotations

from app.database.models import AISignal
from tests.conftest import auth_headers


async def test_health_is_public(client):
    response = await client.get("/health")
    assert response.status_code == 200
    assert response.json()["data"]["status"] == "ok"


async def test_protected_endpoint_requires_credentials(client):
    response = await client.get("/api/v1/portfolio")
    assert response.status_code == 401
    assert response.json()["error"]["code"] == "UNAUTHENTICATED"


async def test_invalid_service_token_rejected(client):
    response = await client.get("/api/v1/portfolio", headers={"X-Santo-Service-Token": "wrong-token"})
    assert response.status_code == 401


async def test_valid_assertion_grants_access(client):
    response = await client.get("/api/v1/portfolio", headers=auth_headers())
    assert response.status_code == 200
    assert response.json()["status"] == "success"


async def test_user_isolation(client, db):
    from sqlalchemy import select
    from app.database.models import User
    other = (await db.execute(select(User).where(User.external_user_id == "other-user"))).scalar_one_or_none()
    if other is None:
        other = User(external_user_id="other-user", role="USER")
        db.add(other)
        await db.commit()
    db.add(AISignal(user_id=other.id, symbol="ETHUSDT", market_type="SPOT",
                    signal_type="HOLD", strategy_name="NONE", confidence_score=0))
    await db.commit()
    response = await client.get("/api/v1/signals", headers=auth_headers())
    assert response.status_code == 200
    assert response.json()["data"]["total"] == 0


async def test_role_gate_on_risk_settings(client):
    payload = {
        "risk_per_trade_percent": "0.25", "daily_loss_limit_percent": "1",
        "weekly_loss_limit_percent": "3", "max_exposure_percent": "20",
        "max_open_positions": 3, "max_futures_leverage": 1,
        "martingale_enabled": False, "averaging_down_enabled": False,
    }
    denied = await client.put("/api/v1/risk/settings", json=payload, headers=auth_headers(role="USER"))
    assert denied.status_code == 403
    allowed = await client.put("/api/v1/risk/settings", json=payload, headers=auth_headers())
    assert allowed.status_code == 200


async def test_operator_role_satisfies_operator_or_admin_gates(client):
    payload = {
        "risk_per_trade_percent": "0.25", "daily_loss_limit_percent": "1",
        "weekly_loss_limit_percent": "3", "max_exposure_percent": "20",
        "max_open_positions": 3, "max_futures_leverage": 1,
        "martingale_enabled": False, "averaging_down_enabled": False,
    }
    operator_headers = auth_headers(role="OPERATOR")
    settings_response = await client.put("/api/v1/risk/settings", json=payload,
                                         headers=operator_headers)
    assert settings_response.status_code == 200
    user_denied = await client.post("/api/v1/bot/stop", headers=auth_headers(role="USER"))
    assert user_denied.status_code == 403
    operator_allowed = await client.post("/api/v1/bot/stop", headers=operator_headers)
    assert operator_allowed.status_code == 200
