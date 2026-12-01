"""Notification endpoints."""
from __future__ import annotations

from fastapi import APIRouter

from app.api.router import ok
from app.dependencies import CurrentUser, DbDep
from app.services.notification_service import notification_service

router = APIRouter(prefix="/notifications", tags=["notifications"])


def serialize(n) -> dict:
    return {"id": n.id, "title": n.title, "message": n.message,
            "notification_type": n.notification_type, "is_read": n.is_read,
            "created_at": n.created_at.isoformat()}


@router.get("")
async def list_notifications(user: CurrentUser, db: DbDep, unread_only: bool = False,
                             limit: int = 50) -> dict:
    rows = await notification_service.list(db, user.id, unread_only, min(limit, 200))
    return ok([serialize(n) for n in rows])


@router.post("/{notification_id}/read")
async def mark_read(notification_id: int, user: CurrentUser, db: DbDep) -> dict:
    item = await notification_service.mark_read(db, user.id, notification_id)
    await db.commit()
    return ok(serialize(item))
