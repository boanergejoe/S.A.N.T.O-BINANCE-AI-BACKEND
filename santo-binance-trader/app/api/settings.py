"""User bot settings with server-side safety gates."""
from __future__ import annotations

from fastapi import APIRouter

from app.api.router import ok
from app.config import DEFAULT_WATCHLIST, settings
from app.core.exceptions import ConflictError
from app.database.schemas import SettingsUpdate
from app.dependencies import AuthDep, CurrentUser, DbDep, audit, ensure_bot_settings, require_roles

router = APIRouter(prefix="/settings", tags=["settings"])


def serialize(bot) -> dict:
    return {
        "trading_mode": bot.trading_mode, "selected_markets": bot.selected_markets,
        "selected_symbols": bot.selected_symbols, "selected_strategies": bot.selected_strategies,
        "risk_profile": bot.risk_profile,
        "automatic_trading_enabled": bot.automatic_trading_enabled,
        "futures_enabled": bot.futures_enabled,
        "live_trading_allowed": settings.live_trading_allowed,
        "futures_trading_allowed": settings.futures_trading_allowed,
        "watchlist_defaults": DEFAULT_WATCHLIST,
    }


@router.get("")
async def get_settings(user: CurrentUser, db: DbDep) -> dict:
    return ok(serialize(await ensure_bot_settings(user.id, db)))


@router.put("")
async def put_settings(payload: SettingsUpdate, auth: AuthDep, user: CurrentUser, db: DbDep) -> dict:
    bot = await ensure_bot_settings(user.id, db)
    if payload.trading_mode == "LIVE" and not settings.live_trading_allowed:
        raise ConflictError("Live trading is not explicitly authorized on the server")
    if payload.futures_enabled is True and not settings.futures_trading_allowed:
        raise ConflictError("Futures are not enabled on the server")
    if payload.automatic_trading_enabled is True and bot.trading_mode == "LIVE" \
            and not settings.live_trading_allowed:
        raise ConflictError("Automatic live trading is disabled")
    restricted_change = (
        payload.trading_mode == "LIVE"
        or payload.futures_enabled is True
        or (
            payload.automatic_trading_enabled is True
            and (payload.trading_mode == "LIVE" or bot.trading_mode == "LIVE")
        )
    )
    if restricted_change:
        require_roles(auth, "OPERATOR", "ADMIN")

    changes = payload.model_dump(exclude_unset=True)
    for key, value in changes.items():
        if key == "selected_symbols":
            value = [str(s).upper().replace("/", "") for s in value]
        setattr(bot, key, value)
    await audit(db, user.id, "BOT_SETTINGS_UPDATED", resource_type="bot_settings",
                details={"fields": sorted(changes)})
    await db.commit()
    return ok(serialize(bot))
