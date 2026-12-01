"""FastAPI dependencies: authentication, current user, shared services."""
from __future__ import annotations

from decimal import Decimal
from typing import Annotated

from fastapi import Depends, Request
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import settings
from app.core.exceptions import AuthenticationError, AuthorizationError, EmergencyStopError
from app.core.security import AuthContext, verify_service_assertion, verify_service_token, verify_user_token
from app.database.connection import get_db
from app.database.models import (
    BotSettings, BotStatus, PaperAccount, RiskSetting, User,
)

DbDep = Annotated[AsyncSession, Depends(get_db)]


async def resolve_auth(request: Request) -> AuthContext:
    service_token = request.headers.get("x-santo-service-token")
    if verify_service_token(service_token, settings.santo_service_token):
        assertion = request.headers.get("x-santo-user-assertion")
        if assertion:
            return verify_service_assertion(assertion, settings)
        return AuthContext(user_id=None, role="ADMIN", source="SERVICE")

    authorization = request.headers.get("authorization", "")
    if authorization.lower().startswith("bearer "):
        token = authorization[7:].strip()
        if token:
            return verify_user_token(token, settings)

    raise AuthenticationError("Missing or invalid credentials")


AuthDep = Annotated[AuthContext, Depends(resolve_auth)]


async def get_current_user(auth: AuthDep, db: DbDep) -> User:
    if not auth.user_id:
        raise AuthenticationError("A verified end-user identity is required for this operation")
    result = await db.execute(select(User).where(User.external_user_id == auth.user_id))
    user = result.scalar_one_or_none()
    if user is None:
        role = auth.role if auth.role in ("USER", "TRADER", "ANALYST", "OPERATOR", "ADMIN") else "USER"
        user = User(external_user_id=auth.user_id, email=auth.email, role=role)
        db.add(user)
        await db.flush()
    if not user.is_active:
        raise AuthenticationError("User account is inactive")
    return user


CurrentUser = Annotated[User, Depends(get_current_user)]


def require_roles(auth: AuthContext, *roles: str) -> None:
    from app.core.permissions import ROLE_LEVEL
    # Caller only needs to meet the lowest accepted role level. Using max()
    # here incorrectly denied OPERATOR on endpoints allowing OPERATOR or ADMIN.
    required = min((ROLE_LEVEL[r] for r in roles), default=0)
    if ROLE_LEVEL.get(auth.role, -1) < required:
        raise AuthorizationError("Insufficient role for this operation")


async def ensure_bot_status(user_id: int, db: AsyncSession) -> BotStatus:
    result = await db.execute(select(BotStatus).where(BotStatus.user_id == user_id))
    obj = result.scalar_one_or_none()
    if obj is None:
        obj = BotStatus(user_id=user_id, status="OFFLINE", trading_mode=settings.trading_mode)
        db.add(obj)
        await db.flush()
    return obj


async def ensure_bot_settings(user_id: int, db: AsyncSession) -> BotSettings:
    result = await db.execute(select(BotSettings).where(BotSettings.user_id == user_id))
    obj = result.scalar_one_or_none()
    if obj is None:
        obj = BotSettings(
            user_id=user_id,
            trading_mode=settings.trading_mode,
            selected_markets=["SPOT"],
            selected_symbols=[],
            selected_strategies=[],
            automatic_trading_enabled=False,
            futures_enabled=False,
        )
        db.add(obj)
        await db.flush()
    return obj


async def ensure_risk_setting(user_id: int, db: AsyncSession) -> RiskSetting:
    result = await db.execute(select(RiskSetting).where(RiskSetting.user_id == user_id))
    obj = result.scalar_one_or_none()
    if obj is None:
        obj = RiskSetting(
            user_id=user_id,
            risk_per_trade_percent=settings.risk_per_trade_percent,
            daily_loss_limit_percent=settings.daily_loss_limit_percent,
            weekly_loss_limit_percent=settings.weekly_loss_limit_percent,
            max_exposure_percent=settings.max_exposure_percent,
            max_open_positions=settings.max_open_positions,
            max_futures_leverage=settings.max_futures_leverage,
            martingale_enabled=False,
            averaging_down_enabled=False,
        )
        db.add(obj)
        await db.flush()
    return obj


async def ensure_paper_account(user_id: int, db: AsyncSession) -> PaperAccount:
    result = await db.execute(select(PaperAccount).where(PaperAccount.user_id == user_id))
    obj = result.scalar_one_or_none()
    if obj is None:
        starting = Decimal(settings.starting_paper_balance)
        obj = PaperAccount(
            user_id=user_id, starting_balance=starting, cash_balance=starting,
            realized_pnl=Decimal("0"), simulation_label="SIMULATED_PAPER",
        )
        db.add(obj)
        await db.flush()
    return obj


async def check_not_emergency(user: User, db: AsyncSession) -> BotStatus:
    status = await ensure_bot_status(user.id, db)
    if status.emergency_stop:
        raise EmergencyStopError("Emergency stop is active; restart entries explicitly")
    return status


async def audit(db: AsyncSession, user_id: int | None, action: str, *, resource_type: str | None = None,
                resource_id: str | None = None, status: str = "SUCCESS", details: dict | None = None) -> None:
    from app.database.models import AuditLog
    db.add(AuditLog(user_id=user_id, action=action, resource_type=resource_type,
                    resource_id=resource_id, status=status, details=details))
