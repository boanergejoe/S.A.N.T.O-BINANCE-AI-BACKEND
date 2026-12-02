"""Load a user's verified Binance credentials for private API operations."""
from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import settings
from app.core.exceptions import NotConfiguredError
from app.core.security import CredentialCipher
from app.database.models import ExchangeConnection
from app.exchange.binance_client import BinanceClient


def environment_for_execution_mode(execution_mode: str) -> str:
    execution_mode = execution_mode.upper()
    if execution_mode == "TESTNET":
        return "TESTNET"
    if execution_mode == "LIVE":
        return "PRODUCTION"
    raise NotConfiguredError("Private Binance operations require TESTNET or LIVE mode")


async def user_binance_client(
    db: AsyncSession, user_id: int, execution_mode: str
) -> BinanceClient:
    if execution_mode == "LIVE" and not settings.live_trading_allowed:
        raise NotConfiguredError("Live trading not authorized")
    environment = environment_for_execution_mode(execution_mode)
    row = (await db.execute(select(ExchangeConnection).where(
        ExchangeConnection.user_id == user_id,
        ExchangeConnection.exchange_name == "BINANCE",
        ExchangeConnection.environment == environment,
    ))).scalar_one_or_none()
    if row is None:
        raise NotConfiguredError(
            f"No Binance {environment} credentials are connected for this user"
        )
    if row.connection_status != "VERIFIED":
        raise NotConfiguredError("Verify the Binance connection before private operations")
    cipher = CredentialCipher(settings.exchange_credentials_encryption_key)
    return BinanceClient(
        environment=environment,
        api_key=cipher.decrypt(row.encrypted_api_key),
        api_secret=cipher.decrypt(row.encrypted_api_secret),
    )
