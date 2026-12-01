"""AI signal endpoints. Signals are candidates until the risk engine approves them."""
from __future__ import annotations

from fastapi import APIRouter

from app.api.router import ok, paginate
from app.database.connection import SessionFactory
from app.database.models import AISignal
from app.database.schemas import AnalyzeRequest
from app.dependencies import CurrentUser, DbDep
from app.intelligence.signal_generator import signal_generator
from app.risk.trade_validator import trade_validator
from sqlalchemy import select

router = APIRouter(prefix="/signals", tags=["intelligence"])


def serialize(signal: AISignal) -> dict:
    return {
        "id": signal.id, "symbol": signal.symbol, "market": signal.market_type,
        "signal": signal.signal_type, "strategy": signal.strategy_name,
        "confidence": str(signal.confidence_score),
        "entry_price": str(signal.entry_price) if signal.entry_price is not None else None,
        "stop_loss": str(signal.stop_loss) if signal.stop_loss is not None else None,
        "take_profit": str(signal.take_profit) if signal.take_profit is not None else None,
        "risk_reward_ratio": str(signal.risk_reward_ratio) if signal.risk_reward_ratio is not None else None,
        "risk_status": signal.risk_status, "reason": signal.reason,
        "technical_summary": signal.technical_summary, "market_conditions": signal.market_conditions,
        "created_at": signal.created_at.isoformat() if signal.created_at else None,
        "expires_at": signal.expires_at.isoformat() if signal.expires_at else None,
    }


@router.post("/analyse")
async def analyse(payload: AnalyzeRequest, user: CurrentUser, db: DbDep) -> dict:
    draft = await signal_generator.generate(payload.symbol, payload.market_type, payload.interval, payload.limit)
    from datetime import datetime, timezone
    from app.intelligence.technical_analysis import to_decimal
    signal = AISignal(
        user_id=user.id, symbol=draft.symbol, market_type=draft.market,
        signal_type=draft.signal, strategy_name=draft.strategy,
        entry_price=draft.entry_price, stop_loss=draft.stop_loss, take_profit=draft.take_profit,
        confidence_score=draft.confidence, risk_reward_ratio=draft.risk_reward_ratio,
        technical_summary=draft.technical_summary, market_conditions=draft.market_conditions,
        risk_status=draft.risk_status, reason=draft.reason, expires_at=draft.expires_at,
    )
    db.add(signal)
    await db.commit()
    result = serialize(signal)
    result["status"] = draft.status
    result["ai_assessment"] = draft.ai_assessment
    result["executable"] = trade_validator.validate_signal(draft)[0]
    return ok(result)


@router.get("")
async def list_signals(user: CurrentUser, db: DbDep, symbol: str | None = None,
                       page: int = 1, page_size: int = 50) -> dict:
    query = select(AISignal).where(AISignal.user_id == user.id)
    if symbol:
        query = query.where(AISignal.symbol == symbol.upper())
    rows = (await db.execute(query.order_by(AISignal.created_at.desc()))).scalars().all()
    return paginate([serialize(s) for s in rows], page, min(page_size, 200))


@router.get("/{signal_id}")
async def get_signal(signal_id: int, user: CurrentUser, db: DbDep) -> dict:
    signal = (await db.execute(select(AISignal).where(
        AISignal.id == signal_id, AISignal.user_id == user.id
    ))).scalar_one_or_none()
    if signal is None:
        from app.core.exceptions import NotFoundError
        raise NotFoundError("Signal not found")
    return ok(serialize(signal))
