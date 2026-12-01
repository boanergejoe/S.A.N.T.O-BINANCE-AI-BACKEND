"""Exchange connection management. Credentials are encrypted at rest and never returned."""
from __future__ import annotations

from datetime import datetime, timezone

from fastapi import APIRouter
from sqlalchemy import select

from app.api.router import ok
from app.config import settings
from app.core.exceptions import ConflictError, NotConfiguredError
from app.core.security import CredentialCipher, credential_fingerprint
from app.database.models import ExchangeConnection
from app.database.schemas import ExchangeConnect
from app.dependencies import AuthDep, CurrentUser, DbDep, audit, require_roles
from app.exchange.binance_client import BinanceClient
from app.exchange.binance_spot import BinanceSpotAdapter

router = APIRouter(prefix="/exchange", tags=["exchange"])


async def _connection(db, user_id: int) -> ExchangeConnection | None:
    return (await db.execute(select(ExchangeConnection).where(
        ExchangeConnection.user_id == user_id,
        ExchangeConnection.exchange_name == "BINANCE",
    ).order_by(ExchangeConnection.created_at.desc()))).scalar_one_or_none()


def _status_payload(row: ExchangeConnection | None, verification: dict | None = None) -> dict:
    return {
        "configured": bool(row),
        "environment": row.environment if row else settings.binance_environment,
        "connection_status": row.connection_status if row else "NOT_CONFIGURED",
        "key_fingerprint": row.api_key_fingerprint if row else None,
        "last_verified_at": row.last_verified_at.isoformat() if row and row.last_verified_at else None,
        "permissions": verification.get("permissions") if verification else (row.permissions if row else None),
        "withdrawals_enabled": bool(settings.withdrawals_enabled),
        "live_trading_allowed": settings.live_trading_allowed,
        "reason": None if row else "No encrypted exchange credentials stored for this user",
    }


@router.get("/status")
async def status(user: CurrentUser, db: DbDep) -> dict:
    return ok(_status_payload(await _connection(db, user.id)))


@router.post("/connect")
async def connect(payload: ExchangeConnect, auth: AuthDep, user: CurrentUser, db: DbDep) -> dict:
    require_roles(auth, "ADMIN")
    if payload.environment == "PRODUCTION" and not settings.live_trading_allowed:
        raise ConflictError("Production credentials cannot be stored while live trading is disabled")
    cipher = CredentialCipher(settings.exchange_credentials_encryption_key)
    row = await _connection(db, user.id)
    if row is None:
        row = ExchangeConnection(user_id=user.id, exchange_name="BINANCE")
        db.add(row)
    row.environment = payload.environment
    row.encrypted_api_key = cipher.encrypt(payload.api_key)
    row.encrypted_api_secret = cipher.encrypt(payload.api_secret)
    row.api_key_fingerprint = credential_fingerprint(payload.api_key)
    row.connection_status = "UNVERIFIED"
    row.last_verified_at = None
    row.permissions = None
    await audit(db, user.id, "EXCHANGE_CONNECTED", resource_type="exchange_connection",
                details={"environment": payload.environment, "fingerprint": row.api_key_fingerprint})
    await db.commit()
    verification = await verify(auth, user, db)
    return verification


@router.post("/verify")
async def verify(auth: AuthDep, user: CurrentUser, db: DbDep) -> dict:
    require_roles(auth, "OPERATOR", "ADMIN")
    row = await _connection(db, user.id)
    if row is None:
        if not settings.binance_api_key or not settings.binance_api_secret:
            raise NotConfiguredError("No exchange credentials configured")
        api_key, api_secret, environment = (settings.binance_api_key,
                                            settings.binance_api_secret, settings.binance_environment)
    else:
        cipher = CredentialCipher(settings.exchange_credentials_encryption_key)
        api_key, api_secret, environment = (cipher.decrypt(row.encrypted_api_key),
                                            cipher.decrypt(row.encrypted_api_secret), row.environment)
    client = BinanceClient(environment=environment, api_key=api_key, api_secret=api_secret)
    adapter = BinanceSpotAdapter(client)
    try:
        result = await adapter.verify_credentials()
    finally:
        await client.aclose()
    if row:
        row.connection_status = result["status"]
        row.last_verified_at = datetime.now(timezone.utc)
        row.permissions = result.get("permissions")
        await audit(db, user.id, "EXCHANGE_VERIFIED", resource_type="exchange_connection",
                    status=result["status"], details={"problems": result.get("problems")})
        await db.commit()
    return ok(_status_payload(row, result) | {"verification": result})


@router.delete("/disconnect")
async def disconnect(auth: AuthDep, user: CurrentUser, db: DbDep) -> dict:
    require_roles(auth, "ADMIN")
    row = await _connection(db, user.id)
    if row:
        await db.delete(row)
        await audit(db, user.id, "EXCHANGE_DISCONNECTED", resource_type="exchange_connection")
        await db.commit()
    return ok({"disconnected": True})
