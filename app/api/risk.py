"""Risk centre endpoints. User limits are always clamped to immutable server ceilings."""
from __future__ import annotations

from fastapi import APIRouter

from app.api.router import ok
from app.database.schemas import RiskSettingsUpdate
from app.dependencies import AuthDep, CurrentUser, DbDep, ensure_risk_setting, require_roles
from app.risk.risk_manager import risk_manager

router = APIRouter(prefix="/risk", tags=["risk"])


@router.get("/report")
async def report(user: CurrentUser, db: DbDep) -> dict:
    from app.services.portfolio_service import portfolio_service
    portfolio = await portfolio_service.overview(db, user.id)
    data = await risk_manager.report(user, db, portfolio["equity"])
    return ok({k: str(v) if hasattr(v, "quantize") else v for k, v in data.items()})


@router.get("/settings")
async def settings_get(user: CurrentUser, db: DbDep) -> dict:
    setting = await ensure_risk_setting(user.id, db)
    limits = risk_manager.clamped_limits(setting)
    return ok({k: str(v) if hasattr(v, "quantize") else v for k, v in limits.items()})


@router.put("/settings")
async def settings_put(payload: RiskSettingsUpdate, auth: AuthDep, user: CurrentUser, db: DbDep) -> dict:
    require_roles(auth, "OPERATOR", "ADMIN")
    setting = await ensure_risk_setting(user.id, db)
    setting.risk_per_trade_percent = min(payload.risk_per_trade_percent, risk_manager.config.HARD_MAX_RISK_PER_TRADE_PERCENT)
    setting.daily_loss_limit_percent = min(payload.daily_loss_limit_percent, risk_manager.config.HARD_MAX_DAILY_LOSS_PERCENT)
    setting.weekly_loss_limit_percent = min(payload.weekly_loss_limit_percent, risk_manager.config.HARD_MAX_WEEKLY_LOSS_PERCENT)
    setting.max_exposure_percent = min(payload.max_exposure_percent, risk_manager.config.HARD_MAX_EXPOSURE_PERCENT)
    setting.max_open_positions = min(payload.max_open_positions, risk_manager.config.HARD_MAX_OPEN_POSITIONS)
    setting.max_futures_leverage = payload.max_futures_leverage
    setting.martingale_enabled = False  # disabled globally in this release
    setting.averaging_down_enabled = payload.averaging_down_enabled and False
    from app.dependencies import audit
    await audit(db, user.id, "RISK_SETTINGS_UPDATED", resource_type="risk_settings",
                details={"clamped_to_hard_ceiling": True})
    await db.commit()
    return await settings_get(user, db)
