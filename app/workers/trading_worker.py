"""Trading worker: state machine, analysis, risk, execution. One loop per user."""
from __future__ import annotations

import asyncio
import uuid
from datetime import datetime, timedelta, timezone
from decimal import Decimal

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import VALID_TRANSITIONS, settings
from app.core.exceptions import SantoError
from app.core.logging import logger, safe_exception_summary
from app.database.connection import SessionFactory
from app.database.models import AISignal, BotSettings, BotStatus, User, WorkerLease
from app.dependencies import ensure_bot_settings, ensure_bot_status
from app.execution.order_manager import ExecutionRequest, order_manager
from app.intelligence.signal_generator import SignalDraft, signal_generator


def _as_utc(value: datetime) -> datetime:
    """SQLite drops timezone info; treat stored lease times as UTC."""
    return value.replace(tzinfo=timezone.utc) if value.tzinfo is None else value.astimezone(timezone.utc)


async def acquire_lease(key: str, owner: str, ttl_seconds: int = 120) -> bool:
    async with SessionFactory() as db:
        now = datetime.now(timezone.utc)
        row = (await db.execute(select(WorkerLease).where(WorkerLease.lease_key == key))).scalar_one_or_none()
        if row and _as_utc(row.expires_at) > now:
            return False
        if row:
            # Reuse the expired row instead of delete+insert. A delete would
            # commit with no replacement and let another worker claim the key.
            row.owner_id = owner
            row.expires_at = now + timedelta(seconds=ttl_seconds)
        else:
            db.add(WorkerLease(lease_key=key, owner_id=owner,
                               expires_at=now + timedelta(seconds=ttl_seconds)))
        try:
            await db.commit()
            return True
        except IntegrityError:
            await db.rollback()
            return False


async def renew_lease(key: str, owner: str, ttl_seconds: int = 120) -> None:
    async with SessionFactory() as db:
        row = (await db.execute(select(WorkerLease).where(
            WorkerLease.lease_key == key, WorkerLease.owner_id == owner
        ))).scalar_one_or_none()
        if row:
            row.expires_at = datetime.now(timezone.utc) + timedelta(seconds=ttl_seconds)
            await db.commit()


async def transition(db: AsyncSession, status: BotStatus, new_state: str) -> None:
    if new_state in VALID_TRANSITIONS.get(status.status, set()):
        status.status = new_state
        status.updated_at = datetime.now(timezone.utc)
        await db.flush()


async def persist_signal(db: AsyncSession, user_id: int, draft: SignalDraft) -> AISignal:
    signal = AISignal(
        user_id=user_id, symbol=draft.symbol, market_type=draft.market,
        signal_type=draft.signal, strategy_name=draft.strategy,
        entry_price=draft.entry_price, stop_loss=draft.stop_loss,
        take_profit=draft.take_profit, confidence_score=draft.confidence,
        risk_reward_ratio=draft.risk_reward_ratio,
        technical_summary=draft.technical_summary, market_conditions=draft.market_conditions,
        risk_status=draft.risk_status, reason=draft.reason, expires_at=draft.expires_at,
    )
    db.add(signal)
    await db.flush()
    return signal


class TradingWorker:
    def __init__(self, poll_seconds: int | None = None):
        self.poll_seconds = poll_seconds or settings.worker_poll_seconds
        self.owner_id = str(uuid.uuid4())
        self._running = True

    async def stop(self) -> None:
        self._running = False

    async def tick(self, user_id: int) -> None:
        async with SessionFactory() as db:
            status = await ensure_bot_status(user_id, db)
            status.last_heartbeat = datetime.now(timezone.utc)
            if status.emergency_stop or status.status in ("PAUSED", "OFFLINE", "EMERGENCY_STOP"):
                await db.commit()
                return
            bot = await ensure_bot_settings(user_id, db)
            if not bot.automatic_trading_enabled:
                await transition(db, status, "ONLINE")
                await db.commit()
                return
            try:
                await transition(db, status, "CONNECTING")
                await transition(db, status, "ONLINE")
                await transition(db, status, "ANALYSING")
                symbols = [str(s).upper().replace("/", "") for s in bot.selected_symbols]
                if not symbols:
                    await db.commit()
                    return
                market = "FUTURES" if "FUTURES" in (bot.selected_markets or []) else "SPOT"
                for symbol in symbols:
                    draft = await signal_generator.generate(symbol, market_type=market)
                    await transition(db, status, "SIGNAL_GENERATED")
                    signal = await persist_signal(db, user_id, draft)
                    status.last_analysis = datetime.now(timezone.utc)
                    if draft.signal not in ("BUY", "SELL") or draft.status != "OK":
                        continue
                    await transition(db, status, "RISK_VALIDATION")
                    await transition(db, status, "EXECUTING")
                    try:
                        await order_manager.execute(db, await db.get(User, user_id), ExecutionRequest(
                            symbol=draft.symbol, market_type=market, side=draft.signal,
                            order_type="MARKET", stop_loss=draft.stop_loss,
                            take_profit=draft.take_profit, signal_id=signal.id,
                            idempotency_key=f"auto_{signal.id}", strategy_name=draft.strategy,
                            source="AUTO_WORKER",
                        ))
                        status.last_trade = datetime.now(timezone.utc)
                    except SantoError as exc:
                        logger.info("Auto execution skipped for %s: %s", symbol, exc.code)
                    await transition(db, status, "POSITION_MONITORING")
                    await transition(db, status, "ONLINE")
                status.error_message = None
            except Exception as exc:
                status.status = "ERROR"
                status.error_message = f"{type(exc).__name__}: {str(exc)[:200]}"
                logger.error("Trading worker tick failed: %s", status.error_message)
            await db.commit()

    async def run(self) -> None:
        logger.info("Trading worker started (owner=%s)", self.owner_id)
        while self._running:
            try:
                async with SessionFactory() as db:
                    user_ids = (await db.execute(select(BotSettings.user_id).where(
                        BotSettings.automatic_trading_enabled.is_(True)
                    ))).scalars().all()
                for user_id in user_ids:
                    key = f"trading:{user_id}"
                    if not await acquire_lease(key, self.owner_id):
                        continue
                    try:
                        await renew_lease(key, self.owner_id)
                        await self.tick(user_id)
                    finally:
                        async with SessionFactory() as db:
                            row = (await db.execute(select(WorkerLease).where(
                                WorkerLease.lease_key == key, WorkerLease.owner_id == self.owner_id
                            ))).scalar_one_or_none()
                            if row:
                                await db.delete(row)
                            await db.commit()
            except Exception as exc:
                logger.error("Trading worker loop error: %s", safe_exception_summary(exc))
            await asyncio.sleep(self.poll_seconds)


trading_worker = TradingWorker()
