"""Bot controls and persisted status."""
from __future__ import annotations

from pydantic import BaseModel, Field
from fastapi import APIRouter
from sqlalchemy import select

from app.api.router import ok
from app.config import VALID_TRANSITIONS
from app.core.exceptions import ConflictError
from app.database.models import WorkerLease
from app.dependencies import AuthDep, CurrentUser, DbDep, audit, ensure_bot_status, require_roles
from app.execution.emergency_stop import activate as activate_emergency, reset as reset_emergency
from app.workers.trading_worker import transition

router = APIRouter(prefix="/bot", tags=["bot"])


class ResetRequest(BaseModel):
    authorization: str = Field(min_length=6, max_length=200)


def serialize(status, owner: str | None = None) -> dict:
    return {
        "status": status.status, "trading_mode": status.trading_mode,
        "emergency_stop": status.emergency_stop,
        "last_heartbeat": status.last_heartbeat.isoformat() if status.last_heartbeat else None,
        "last_analysis": status.last_analysis.isoformat() if status.last_analysis else None,
        "last_trade": status.last_trade.isoformat() if status.last_trade else None,
        "error_message": status.error_message, "worker_owner": owner,
    }


@router.get("/status")
async def get_status(user: CurrentUser, db: DbDep) -> dict:
    status = await ensure_bot_status(user.id, db)
    row = (await db.execute(select(WorkerLease).where(WorkerLease.lease_key == f"trading:{user.id}"))).scalar_one_or_none()
    await db.commit()
    return ok(serialize(status, row.owner_id if row else None))


async def _control(db, user, auth, target: str) -> dict:
    require_roles(auth, "OPERATOR", "ADMIN")
    status = await ensure_bot_status(user.id, db)
    if status.emergency_stop and target in ("ONLINE", "CONNECTING"):
        raise ConflictError("Reset emergency stop before starting the bot")
    if target != status.status and target in VALID_TRANSITIONS.get(status.status, set()):
        await transition(db, status, target)
    elif target == status.status:
        pass
    else:
        raise ConflictError(f"Invalid state transition {status.status} -> {target}")
    await audit(db, user.id, f"BOT_{target}", resource_type="bot_status")
    await db.commit()
    return ok(serialize(status))


@router.post("/start")
async def start(auth: AuthDep, user: CurrentUser, db: DbDep) -> dict:
    return await _control(db, user, auth, "ONLINE")


@router.post("/pause")
async def pause(auth: AuthDep, user: CurrentUser, db: DbDep) -> dict:
    return await _control(db, user, auth, "PAUSED")


@router.post("/stop")
async def stop(auth: AuthDep, user: CurrentUser, db: DbDep) -> dict:
    return await _control(db, user, auth, "OFFLINE")


@router.post("/emergency-stop")
async def emergency(auth: AuthDep, user: CurrentUser, db: DbDep) -> dict:
    require_roles(auth, "OPERATOR", "ADMIN")
    status = await activate_emergency(db, user, "Emergency stop requested via API")
    await audit(db, user.id, "EMERGENCY_STOP", resource_type="bot_status", status="SUCCESS")
    await db.commit()
    return ok(serialize(status))


@router.post("/reset-emergency-stop")
async def reset(payload: ResetRequest, auth: AuthDep, user: CurrentUser, db: DbDep) -> dict:
    require_roles(auth, "OPERATOR", "ADMIN")
    status = await reset_emergency(db, user, payload.authorization)
    await audit(db, user.id, "EMERGENCY_STOP_RESET", resource_type="bot_status")
    await db.commit()
    return ok(serialize(status))
