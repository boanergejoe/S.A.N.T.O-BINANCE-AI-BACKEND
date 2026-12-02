"""Order endpoints with ownership checks and idempotency."""
from __future__ import annotations

from decimal import Decimal

from fastapi import APIRouter
from sqlalchemy import select

from app.api.router import ok, paginate
from app.core.exceptions import NotFoundError
from app.database.models import TradingOrder
from app.database.schemas import OrderCreate, OrderOut
from app.dependencies import CurrentUser, DbDep
from app.exchange.binance_futures import BinanceFuturesAdapter
from app.exchange.binance_spot import BinanceSpotAdapter
from app.exchange.user_credentials import user_binance_client
from app.execution.order_manager import ExecutionRequest, order_manager

router = APIRouter(prefix="/orders", tags=["orders"])


def serialize(order: TradingOrder) -> dict:
    return {
        "id": order.id, "symbol": order.symbol, "market_type": order.market_type,
        "side": order.side, "order_type": order.order_type, "quantity": str(order.quantity),
        "price": str(order.price) if order.price is not None else None,
        "status": order.status, "execution_mode": order.execution_mode,
        "exchange_order_id": order.exchange_order_id, "simulated": order.simulated,
        "fees": str(order.fees), "slippage": str(order.slippage),
        "reject_reason": order.reject_reason,
        "created_at": order.created_at.isoformat(), "updated_at": order.updated_at.isoformat(),
    }


@router.get("")
async def list_orders(user: CurrentUser, db: DbDep, symbol: str | None = None, status: str | None = None,
                      page: int = 1, page_size: int = 50) -> dict:
    query = select(TradingOrder).where(TradingOrder.user_id == user.id)
    if symbol:
        query = query.where(TradingOrder.symbol == symbol.upper())
    if status:
        query = query.where(TradingOrder.status == status.upper())
    rows = (await db.execute(query.order_by(TradingOrder.created_at.desc()))).scalars().all()
    return paginate([serialize(o) for o in rows], page, min(page_size, 200))


@router.post("", status_code=201)
async def create_order(payload: OrderCreate, user: CurrentUser, db: DbDep) -> dict:
    result = await order_manager.execute(db, user, ExecutionRequest(
        symbol=payload.symbol, market_type=payload.market_type, side=payload.side,
        order_type=payload.order_type, quantity=payload.quantity, price=payload.price,
        stop_loss=payload.stop_loss, take_profit=payload.take_profit,
        signal_id=payload.signal_id, idempotency_key=payload.idempotency_key,
        source="API_MANUAL",
    ))
    await db.commit()
    return ok(result)


@router.get("/{order_id}")
async def get_order(order_id: int, user: CurrentUser, db: DbDep) -> dict:
    order = (await db.execute(select(TradingOrder).where(
        TradingOrder.id == order_id, TradingOrder.user_id == user.id
    ))).scalar_one_or_none()
    if not order:
        raise NotFoundError("Order not found")
    return ok(serialize(order))


@router.post("/{order_id}/cancel")
async def cancel_order(order_id: int, user: CurrentUser, db: DbDep) -> dict:
    order = (await db.execute(select(TradingOrder).where(
        TradingOrder.id == order_id, TradingOrder.user_id == user.id
    ))).scalar_one_or_none()
    if not order:
        raise NotFoundError("Order not found")
    if order.status in ("FILLED", "CANCELLED", "REJECTED", "UNKNOWN"):
        from app.core.exceptions import ConflictError
        if order.status == "UNKNOWN":
            raise ConflictError(
                "Order status is UNKNOWN; reconcile with the exchange before cancelling"
            )
        raise ConflictError(f"Order cannot be cancelled from status {order.status}")
    if not order.simulated and order.exchange_order_id:
        client = await user_binance_client(db, user.id, order.execution_mode)
        try:
            if order.market_type == "FUTURES":
                await BinanceFuturesAdapter(client).cancel_order(
                    order.symbol, order_id=order.exchange_order_id
                )
            else:
                await BinanceSpotAdapter(client).cancel_order(
                    order.symbol, order_id=order.exchange_order_id
                )
        finally:
            await client.aclose()
    order.status = "CANCELLED"
    await db.commit()
    return ok({"order_id": order.id, "status": "CANCELLED"})
