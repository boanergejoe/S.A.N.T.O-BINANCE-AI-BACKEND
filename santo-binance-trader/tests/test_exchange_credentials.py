from __future__ import annotations

from decimal import Decimal

import pytest
from pydantic import ValidationError
from sqlalchemy import select

from app.config import Settings, settings
from app.core.exceptions import ExchangeError
from app.core.security import CredentialCipher
from app.database.models import BotSettings, ExchangeConnection, TradingOrder, TradingPosition
from app.exchange.binance_client import BinanceClient
from app.exchange.exchange_validator import validate_account_permissions
from app.exchange.user_credentials import user_binance_client
from app.execution.order_manager import ExecutionRequest, OrderManager
from app.execution.position_closer import close_exchange_position
from app.services.portfolio_service import PortfolioService
from tests.conftest import auth_headers
from tests.helpers import rules


def test_withdrawal_permission_is_rejected():
    assert validate_account_permissions({"canTrade": True, "canWithdraw": True}) == [
        "API key has prohibited permission: canWithdraw"
    ]


def test_render_requires_production_environment(monkeypatch):
    monkeypatch.setenv("RENDER", "true")
    with pytest.raises(ValidationError, match="ENVIRONMENT=production is required on Render"):
        Settings(environment="development")


async def test_connect_encrypts_credentials_and_does_not_return_them(client, db, user, monkeypatch):
    async def fake_verify(current_user, session, environment=None):
        return {"status": "success", "data": {"configured": True}}

    monkeypatch.setattr("app.api.exchange.verify", fake_verify)
    api_key = "test-binance-api-key-123"
    api_secret = "test-binance-api-secret-456"

    response = await client.post(
        "/api/v1/exchange/connect",
        headers=auth_headers(role="USER"),
        json={"api_key": api_key, "api_secret": api_secret, "environment": "TESTNET"},
    )

    assert response.status_code == 200
    row = (await db.execute(select(ExchangeConnection).where(
        ExchangeConnection.user_id == user.id
    ))).scalar_one()
    cipher = CredentialCipher(settings.exchange_credentials_encryption_key)
    assert row.encrypted_api_key != api_key
    assert row.encrypted_api_secret != api_secret
    assert cipher.decrypt(row.encrypted_api_key) == api_key
    assert cipher.decrypt(row.encrypted_api_secret) == api_secret
    assert api_key not in response.text
    assert api_secret not in response.text


async def test_user_binance_client_decrypts_verified_user_credentials(db, user):
    api_key = "user-binance-api-key-123"
    api_secret = "user-binance-api-secret-456"
    cipher = CredentialCipher(settings.exchange_credentials_encryption_key)
    row = ExchangeConnection(
        user_id=user.id,
        exchange_name="BINANCE",
        environment="TESTNET",
        encrypted_api_key=cipher.encrypt(api_key),
        encrypted_api_secret=cipher.encrypt(api_secret),
        connection_status="VERIFIED",
    )
    db.add(row)
    await db.commit()

    client = await user_binance_client(db, user.id, "TESTNET")
    try:
        assert client.environment == "TESTNET"
        assert client.api_key == api_key
        assert client.api_secret == api_secret
    finally:
        await client.aclose()


async def test_exchange_position_close_submits_and_persists_confirmed_fill(
    db, user, monkeypatch
):
    order = TradingOrder(
        user_id=user.id, idempotency_key="position-close-test", symbol="BTCUSDT",
        market_type="SPOT", side="BUY", order_type="MARKET", quantity=Decimal("0.1"),
        status="FILLED", execution_mode="TESTNET", simulated=False,
    )
    db.add(order)
    await db.flush()
    position = TradingPosition(
        user_id=user.id, order_id=order.id, symbol="BTCUSDT", market_type="SPOT",
        side="LONG", entry_price=Decimal("90"), current_price=Decimal("100"),
        quantity=Decimal("0.1"), unrealized_pnl=Decimal("1"), status="OPEN",
        simulated=False,
    )
    db.add(position)
    await db.commit()

    class FakeSpotAdapter:
        def __init__(self, client):
            pass

        async def query_order(self, symbol, client_order_id=None):
            raise ExchangeError("Order does not exist", details={"binance_code": -2013})

        async def place_order(self, symbol, side, order_type, params):
            assert (symbol, side, order_type) == ("BTCUSDT", "SELL", "MARKET")
            assert params["quantity"] == "0.1"
            return {
                "status": "FILLED",
                "executedQty": "0.1",
                "cummulativeQuoteQty": "10",
            }

    monkeypatch.setattr("app.execution.position_closer.BinanceSpotAdapter", FakeSpotAdapter)
    client = BinanceClient(environment="TESTNET")
    try:
        trade = await close_exchange_position(db, user, position, order, client)
    finally:
        await client.aclose()
    await db.commit()

    assert position.status == "CLOSED"
    assert trade.simulated is False
    assert trade.exit_price == Decimal("100")


async def test_order_manager_uses_verified_user_client_for_testnet(
    db, user, monkeypatch
):
    bot = BotSettings(
        user_id=user.id, trading_mode="TESTNET", selected_markets=["SPOT"],
        selected_symbols=[], selected_strategies=[], automatic_trading_enabled=False,
        futures_enabled=False,
    )
    db.add(bot)
    await db.commit()

    class FakeClient:
        environment = "TESTNET"

        def __init__(self):
            self.closed = False
            self.order_submitted = False

        async def aclose(self):
            self.closed = True

        async def spot_account(self):
            return {
                "canTrade": True,
                "canWithdraw": False,
                "balances": [{"asset": "USDT", "free": "5", "locked": "45"}],
            }

        async def spot_new_order(self, symbol, side, order_type, params):
            self.order_submitted = True
            return {
                "status": "FILLED",
                "executedQty": params["quantity"],
                "origQty": params["quantity"],
                "orderId": 123,
                "avgPrice": "100",
            }

    client = FakeClient()
    async def resolve_client(session, user_id, mode):
        assert user_id == user.id
        assert mode == "TESTNET"
        return client

    monkeypatch.setattr("app.execution.order_manager.user_binance_client", resolve_client)
    manager = OrderManager()

    result = await manager.execute(db, user, ExecutionRequest(
        symbol="BTCUSDT", side="BUY",
        stop_loss=Decimal("99"), take_profit=Decimal("102"),
        market_price=Decimal("100"), rules=rules(), idempotency_key="user-key-test",
    ))
    await db.commit()

    assert result["execution_mode"] == "TESTNET"
    assert result["simulated"] is False
    assert result["quantity"] == "0.05"
    assert client.order_submitted is True
    assert client.closed is True


async def test_portfolio_uses_user_exchange_balance(db, user, monkeypatch):
    bot = BotSettings(
        user_id=user.id, trading_mode="TESTNET", selected_markets=["SPOT"],
        selected_symbols=[], selected_strategies=[], automatic_trading_enabled=False,
        futures_enabled=False,
    )
    db.add(bot)
    await db.commit()

    class FakeClient:
        def __init__(self):
            self.closed = False

        async def spot_account(self):
            return {
                "canTrade": True,
                "canWithdraw": False,
                "balances": [{"asset": "USDT", "free": "70", "locked": "5"}],
            }

        async def aclose(self):
            self.closed = True

    client = FakeClient()

    async def resolve_client(session, user_id, mode):
        assert user_id == user.id
        assert mode == "TESTNET"
        return client

    monkeypatch.setattr("app.services.portfolio_service.user_binance_client", resolve_client)
    result = await PortfolioService().overview(db, user.id)

    assert result["equity"] == Decimal("75.00000000")
    assert result["available_balance"] == Decimal("70.00000000")
    assert result["simulated"] is False
    assert client.closed is True
