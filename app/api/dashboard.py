"""Dashboard overview for the Base44 UI."""
from __future__ import annotations

from datetime import datetime, timezone

from fastapi import APIRouter
from sqlalchemy import select

from app.api.router import ok
from app.config import settings
from app.dependencies import CurrentUser, DbDep, ensure_bot_status
from app.database.models import ExchangeConnection
from app.risk.drawdown_monitor import daily_loss
from app.services.performance_service import performance_service
from app.services.portfolio_service import portfolio_service

router = APIRouter(prefix="/dashboard", tags=["dashboard"])


@router.get("/overview")
async def overview(user: CurrentUser, db: DbDep) -> dict:
    portfolio = await portfolio_service.overview(db, user.id)
    status = await ensure_bot_status(user.id, db)
    perf = await performance_service.summary(db, user.id)
    daily = await daily_loss(db, user.id)
    mode = portfolio["trading_mode"]
    if mode == "PAPER":
        connection = "PAPER_MODE"
    else:
        environment = "TESTNET" if mode == "TESTNET" else "PRODUCTION"
        exchange = (await db.execute(select(ExchangeConnection).where(
            ExchangeConnection.user_id == user.id,
            ExchangeConnection.exchange_name == "BINANCE",
            ExchangeConnection.environment == environment,
        ))).scalars().first()
        connection = exchange.connection_status if exchange else "NOT_CONFIGURED"
    return ok({
        "trading_mode": portfolio["trading_mode"],
        "bot_status": status.status,
        "account_balance": str(portfolio["equity"]),
        "available_balance": str(portfolio["available_balance"]),
        "unrealized_pnl": str(portfolio["unrealized_pnl"]),
        "realized_pnl": str(portfolio["realized_pnl"]),
        "open_positions": portfolio["open_positions"],
        "daily_loss": str(daily),
        "connection_status": connection,
        "last_updated": datetime.now(timezone.utc).isoformat(),
        "simulated": portfolio["simulated"],
        "emergency_stop": status.emergency_stop,
        "stop_reason": status.error_message,
    })


@router.get("/performance")
async def performance(user: CurrentUser, db: DbDep) -> dict:
    data = await performance_service.summary(db, user.id)
    return ok({k: str(v) if hasattr(v, "quantize") else v for k, v in data.items()})
