"""Emergency stop independent of the AI engine. Persistent until explicitly reset."""
from __future__ import annotations

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.logging import logger
from app.database.models import BotStatus, Notification, RiskEvent, TradingOrder, User
from app.dependencies import ensure_bot_status
from app.intelligence.technical_analysis import to_decimal


async def activate(db: AsyncSession, user: User, reason: str = "Manual emergency stop") -> BotStatus:
    status = await ensure_bot_status(user.id, db)
    status.emergency_stop = True
    status.status = "EMERGENCY_STOP"
    status.error_message = reason[:500]
    db.add(RiskEvent(user_id=user.id, event_type="EMERGENCY_STOP", severity="CRITICAL",
                     description=reason, equity_at_event=None))
    db.add(Notification(user_id=user.id, title="Emergency stop activated",
                        message=f"New entries disabled. Existing protective exits are preserved. {reason}",
                        notification_type="EMERGENCY"))
    await db.flush()
    logger.warning("Emergency stop activated for user %s", user.id)
    return status


async def reset(db: AsyncSession, user: User, authorization: str) -> BotStatus:
    """Requires an explicit authorization string from an authenticated admin/user."""
    if not authorization or len(authorization.strip()) < 6:
        raise ValueError("Explicit authorization is required to reset emergency stop")
    status = await ensure_bot_status(user.id, db)
    status.emergency_stop = False
    status.error_message = None
    status.status = "PAUSED"
    db.add(RiskEvent(user_id=user.id, event_type="EMERGENCY_STOP_RESET", severity="INFO",
                     description=f"Emergency stop reset with authorization: {authorization.strip()[:40]}",
                     equity_at_event=None))
    db.add(Notification(user_id=user.id, title="Emergency stop reset",
                        message="Automated entries remain paused until explicitly started.",
                        notification_type="INFO"))
    await db.flush()
    return status


async def cancel_pending_entry_orders(db: AsyncSession, user_id: int,
                                      cancel_fn=None, symbols: list[str] | None = None) -> int:
    """Cancel pending ENTRY orders only. Never cancel protective stop-loss/take-profit orders."""
    query = db.query(TradingOrder) if hasattr(db, "query") else None
    from sqlalchemy import select
    rows = (await db.execute(select(TradingOrder).where(
        TradingOrder.user_id == user_id, TradingOrder.status.in_(["PENDING", "SUBMITTED"]),
        TradingOrder.order_type.in_(["MARKET", "LIMIT"]),
    ))).scalars().all()
    cancelled = 0
    for order in rows:
        if symbols and order.symbol not in symbols:
            continue
        if cancel_fn is not None:
            try:
                await cancel_fn(order)
            except Exception as exc:
                logger.warning("Could not cancel entry order %s: %s", order.id, type(exc).__name__)
                continue
        order.status = "CANCELLED"
        cancelled += 1
    await db.flush()
    return cancelled
