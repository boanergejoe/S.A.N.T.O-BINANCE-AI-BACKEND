"""Independent risk rejection tests using persisted state."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from decimal import Decimal

from sqlalchemy import select

from app.database.models import CompletedTrade, PaperAccount, RiskSetting, TradingPosition
from app.dependencies import ensure_risk_setting
from app.execution.emergency_stop import activate
from app.risk.risk_manager import TradeProposal, risk_manager
from tests.helpers import rules
from tests.conftest import auth_headers  # noqa: F401


def proposal(**kwargs):
    defaults = dict(symbol="BTCUSDT", market_type="SPOT", side="BUY",
                    entry_price=Decimal("100"), stop_loss=Decimal("99"),
                    execution_mode="PAPER")
    defaults.update(kwargs)
    return TradeProposal(**defaults)


async def test_risk_approval_with_conservative_defaults(user, db):
    setting = await ensure_risk_setting(user.id, db)
    await db.commit()
    decision = await risk_manager.validate(user, db, proposal(), Decimal("50"), rules())
    assert decision.approved
    assert decision.risk_amount == Decimal("0.12500000")


async def test_daily_loss_limit_rejects(user, db):
    await ensure_risk_setting(user.id, db)
    db.add(CompletedTrade(user_id=user.id, symbol="BTCUSDT", market_type="SPOT", side="LONG",
                          entry_price=Decimal("100"), exit_price=Decimal("80"), quantity=Decimal("1"),
                          realized_pnl=Decimal("-20"), fees=Decimal("0"), simulated=True,
                          opened_at=datetime.now(timezone.utc) - timedelta(hours=2),
                          closed_at=datetime.now(timezone.utc)))
    await db.commit()
    decision = await risk_manager.validate(user, db, proposal(), Decimal("50"), rules())
    assert not decision.approved
    assert decision.checks["daily_loss"] is False


async def test_weekly_loss_limit_rejects(user, db, monkeypatch):
    await ensure_risk_setting(user.id, db)
    await db.commit()

    async def fake_weekly(*args, **kwargs):
        return Decimal("2")

    monkeypatch.setattr("app.risk.risk_manager.weekly_loss", fake_weekly)
    decision = await risk_manager.validate(user, db, proposal(), Decimal("50"), rules())
    assert not decision.approved
    assert decision.checks["weekly_loss"] is False


async def test_exposure_limit_rejects(user, db):
    await ensure_risk_setting(user.id, db)
    db.add(TradingPosition(user_id=user.id, symbol="ETHUSDT", market_type="SPOT", side="LONG",
                           entry_price=Decimal("100"), current_price=Decimal("100"),
                           quantity=Decimal("10"), unrealized_pnl=Decimal("0"), status="OPEN",
                           simulated=True))
    await db.commit()
    decision = await risk_manager.validate(user, db, proposal(), Decimal("50"), rules())
    assert not decision.approved
    assert decision.checks["exposure"] is False


async def test_min_notional_rejection(user, db):
    await ensure_risk_setting(user.id, db)
    await db.commit()
    decision = await risk_manager.validate(user, db, proposal(), Decimal("50"),
                                           rules(min_notional="100000"))
    assert not decision.approved
    assert "notional" in decision.reason.lower()


async def test_user_limits_clamped_to_hard_ceiling(user, db):
    setting = await ensure_risk_setting(user.id, db)
    setting.risk_per_trade_percent = Decimal("50")
    await db.commit()
    limits = risk_manager.clamped_limits(setting)
    assert limits["risk_per_trade_percent"] <= risk_manager.config.HARD_MAX_RISK_PER_TRADE_PERCENT


async def test_emergency_stop_blocks_all_entries(user, db):
    await ensure_risk_setting(user.id, db)
    await activate(db, user, "test")
    await db.commit()
    decision = await risk_manager.validate(user, db, proposal(), Decimal("50"), rules())
    assert not decision.approved
    assert "Emergency" in decision.reason
