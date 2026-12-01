"""Independent risk engine. AI recommendations have no authority to bypass these checks."""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
from decimal import Decimal

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import Settings, settings as global_settings
from app.core.exceptions import RiskRejectedError
from app.database.models import RiskEvent, RiskSetting, TradingPosition, User
from app.dependencies import check_not_emergency, ensure_bot_status, ensure_risk_setting
from app.exchange.exchange_validator import SymbolRules
from app.risk.drawdown_monitor import daily_loss, weekly_loss
from app.risk.exposure_manager import current_exposure, open_position_count
from app.risk.position_sizing import SizeResult, calculate_position_size


@dataclass
class TradeProposal:
    symbol: str
    market_type: str
    side: str
    entry_price: Decimal
    stop_loss: Decimal | None
    take_profit: Decimal | None = None
    quantity: Decimal | None = None
    rules: SymbolRules | None = None
    expires_at: datetime | None = None
    signal_id: int | None = None
    strategy_name: str | None = None
    execution_mode: str = "PAPER"


@dataclass
class RiskDecision:
    approved: bool
    reason: str
    quantity: Decimal = Decimal("0")
    risk_amount: Decimal = Decimal("0")
    fees: Decimal = Decimal("0")
    slippage: Decimal = Decimal("0")
    checks: dict = field(default_factory=dict)
    limits: dict = field(default_factory=dict)

    def to_dict(self) -> dict:
        return {"approved": self.approved, "reason": self.reason,
                "quantity": str(self.quantity), "risk_amount": str(self.risk_amount),
                "fees": str(self.fees), "slippage": str(self.slippage),
                "checks": self.checks,
                "limits": {k: str(v) for k, v in self.limits.items()}}


def _d(value: object, default: Decimal = Decimal("0")) -> Decimal:
    try:
        return Decimal(str(value))
    except Exception:
        return default


class RiskManager:
    def __init__(self, config: Settings | None = None):
        self.config = config or global_settings

    def clamped_limits(self, setting: RiskSetting) -> dict:
        """User limits may be stricter; server ceilings can never be exceeded."""
        c = self.config
        return {
            "risk_per_trade_percent": min(_d(setting.risk_per_trade_percent), c.HARD_MAX_RISK_PER_TRADE_PERCENT),
            "daily_loss_limit_percent": min(_d(setting.daily_loss_limit_percent), c.HARD_MAX_DAILY_LOSS_PERCENT),
            "weekly_loss_limit_percent": min(_d(setting.weekly_loss_limit_percent), c.HARD_MAX_WEEKLY_LOSS_PERCENT),
            "max_exposure_percent": min(_d(setting.max_exposure_percent), c.HARD_MAX_EXPOSURE_PERCENT),
            "max_open_positions": min(int(setting.max_open_positions), c.HARD_MAX_OPEN_POSITIONS),
            "martingale_enabled": bool(setting.martingale_enabled) and c.martingale_enabled,
            "averaging_down_enabled": bool(setting.averaging_down_enabled),
        }

    async def report(self, user: User, db: AsyncSession, equity: Decimal) -> dict:
        setting = await ensure_risk_setting(user.id, db)
        limits = self.clamped_limits(setting)
        exposure = await current_exposure(db, user.id, equity)
        d_loss = await daily_loss(db, user.id)
        w_loss = await weekly_loss(db, user.id)
        count = await open_position_count(db, user.id)
        return {
            "equity": equity,
            "risk_per_trade_percent": limits["risk_per_trade_percent"],
            "max_risk_amount": equity * limits["risk_per_trade_percent"] / 100,
            "daily_loss": d_loss,
            "daily_loss_limit_percent": limits["daily_loss_limit_percent"],
            "weekly_loss": w_loss,
            "weekly_loss_limit_percent": limits["weekly_loss_limit_percent"],
            "exposure_percent": exposure,
            "max_exposure_percent": limits["max_exposure_percent"],
            "open_positions": count,
            "max_open_positions": limits["max_open_positions"],
            "total_portfolio_risk": exposure + d_loss / equity * 100 if equity > 0 else Decimal("1000000"),
            "limits_source": "PERSISTED_USER_LIMITS_CLAMPED_TO_SERVER_CEILINGS",
            "hard_ceiling_enforced": True,
        }

    async def async_report(self, *args, **kwargs) -> dict:  # backwards-friendly alias
        return await self.report(*args, **kwargs)

    async def _record_rejection(self, db: AsyncSession, user_id: int, reason: str,
                                equity: Decimal, proposal: TradeProposal) -> None:
        db.add(RiskEvent(
            user_id=user_id, event_type="TRADE_REJECTED", severity="WARNING",
            description=f"{proposal.symbol} {proposal.side}: {reason}",
            equity_at_event=equity,
        ))
        await db.flush()

    async def validate(
        self,
        user: User,
        db: AsyncSession,
        proposal: TradeProposal,
        equity: Decimal,
        rules: SymbolRules | None = None,
        available_asset_balance: Decimal | None = None,
    ) -> RiskDecision:
        setting = await ensure_risk_setting(user.id, db)
        limits = self.clamped_limits(setting)
        rules = rules or proposal.rules
        checks: dict[str, bool | str] = {}

        def reject(reason: str, check: str) -> RiskDecision:
            checks[check] = False
            decision = RiskDecision(False, reason, checks=checks, limits=limits)
            return decision

        try:
            await check_not_emergency(user, db)
            checks["emergency_stop"] = True
        except Exception:
            return reject("Emergency stop is active; entries disabled", "emergency_stop")

        if proposal.execution_mode == "LIVE" and not self.config.live_trading_allowed:
            return reject("Live trading is not explicitly authorized on the server", "live_gate")
        if proposal.market_type.upper() == "FUTURES" and not self.config.futures_trading_allowed:
            return reject("Futures trading is disabled", "futures_gate")
        checks["trading_gate"] = True

        if proposal.stop_loss is None or proposal.stop_loss <= 0:
            return reject("A stop loss is required for every proposed trade", "stop_loss")
        if proposal.expires_at and proposal.expires_at < datetime.now(timezone.utc):
            return reject("Signal has expired", "signal_freshness")
        if proposal.entry_price <= 0:
            return reject("Invalid entry price", "entry_price")
        checks["signal_validity"] = True

        d_loss = await daily_loss(db, user.id)
        w_loss = await weekly_loss(db, user.id)
        if equity > 0:
            if d_loss / equity * 100 >= limits["daily_loss_limit_percent"]:
                return reject(f"Daily loss limit reached ({d_loss}/{equity})", "daily_loss")
            if w_loss / equity * 100 >= limits["weekly_loss_limit_percent"]:
                return reject(f"Weekly loss limit reached ({w_loss}/{equity})", "weekly_loss")
        checks["drawdown"] = True

        count = await open_position_count(db, user.id)
        if count >= limits["max_open_positions"]:
            return reject(f"Maximum open positions reached ({count})", "max_positions")

        same_symbol = (await db.execute(
            select(TradingPosition).where(TradingPosition.user_id == user.id,
                                          TradingPosition.symbol == proposal.symbol,
                                          TradingPosition.status == "OPEN")
        )).scalars().all()
        if same_symbol and not limits["averaging_down_enabled"]:
            return reject("An open position already exists for this symbol; averaging down disabled",
                          "duplicate_position")
        if same_symbol and not limits["martingale_enabled"] and proposal.quantity:
            prior_qty = max((_d(p.quantity) for p in same_symbol), default=Decimal("0"))
            if proposal.quantity > prior_qty:
                return reject("Martingale size increase is disabled", "martingale")
        checks["position_limits"] = True

        exposure = await current_exposure(db, user.id, equity)
        if rules is None:
            return reject("Exchange symbol rules are unavailable", "symbol_rules")
        size: SizeResult = calculate_position_size(
            equity=equity, entry_price=proposal.entry_price, stop_loss=proposal.stop_loss,
            rules=rules, risk_percent=limits["risk_per_trade_percent"],
            fee_percent=self.config.paper_fee_percent if proposal.execution_mode == "PAPER" else Decimal("0.1"),
            max_exposure_percent=limits["max_exposure_percent"],
            available_asset_balance=available_asset_balance, direction=proposal.side,
        )
        if not size.approved:
            return reject(size.reason or "Position sizing rejected", "position_sizing")
        projected_exposure = exposure + size.notional / equity * 100 if equity > 0 else Decimal("1000000")
        if projected_exposure > limits["max_exposure_percent"]:
            return reject(f"Projected exposure {projected_exposure}% exceeds limit", "exposure")
        checks["exposure"] = True
        checks["sizing"] = True

        decision = RiskDecision(
            True, "All independent risk checks passed", size.quantity, size.risk_amount,
            size.fees, size.slippage, checks, limits,
        )
        return decision

    async def reject_and_persist(self, db: AsyncSession, user: User, decision: RiskDecision,
                                 equity: Decimal, proposal: TradeProposal) -> RiskDecision:
        if not decision.approved:
            await self._record_rejection(db, user.id, decision.reason, equity, proposal)
        return decision


risk_manager = RiskManager()
