"""Worker lease recovery after restart."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

from sqlalchemy import select
from sqlalchemy.exc import ProgrammingError

from app.core.logging import safe_exception_summary
from app.database.models import BotStatus, WorkerLease
from app.workers.trading_worker import _as_utc, acquire_lease, renew_lease


def test_worker_error_summary_omits_sql_and_bound_values():
    exc = ProgrammingError(
        "SELECT * FROM exchange_connections WHERE encrypted_api_secret = %s",
        {"encrypted_api_secret": "sensitive-value"},
        Exception('relation "trading_positions" does not exist'),
    )

    summary = safe_exception_summary(exc)

    assert 'relation "trading_positions" does not exist' in summary
    assert "sensitive-value" not in summary
    assert "SELECT" not in summary


async def test_only_one_worker_holds_lease(user, db):
    assert await acquire_lease("trading:1", "worker-a") is True
    assert await acquire_lease("trading:1", "worker-b") is False
    await renew_lease("trading:1", "worker-a")
    assert await acquire_lease("trading:1", "worker-b") is False


async def test_expired_lease_recovered_after_restart(user, db):
    assert await acquire_lease("trading:2", "worker-old") is True
    row = (await db.execute(select(WorkerLease).where(WorkerLease.lease_key == "trading:2"))).scalar_one()
    row.expires_at = datetime.now(timezone.utc) - timedelta(seconds=1)
    await db.commit()
    assert await acquire_lease("trading:2", "worker-new") is True
    recovered = (await db.execute(select(WorkerLease).where(WorkerLease.lease_key == "trading:2"))).scalar_one()
    await db.refresh(recovered)
    assert recovered.owner_id == "worker-new"
    assert _as_utc(recovered.expires_at) > datetime.now(timezone.utc)


async def test_bot_status_survives_restart(user, db):
    from app.dependencies import ensure_bot_status
    status = await ensure_bot_status(user.id, db)
    status.status = "PAUSED"
    status.last_heartbeat = datetime.now(timezone.utc)
    await db.commit()
    # Simulate a fresh session/process without triggering async lazy loads.
    db.expunge_all()
    restored = (await db.execute(select(BotStatus).where(BotStatus.user_id == user.id))).scalar_one()
    assert restored.status == "PAUSED"
