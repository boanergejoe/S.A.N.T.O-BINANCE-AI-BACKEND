"""User notifications persisted for the Base44 UI."""
from __future__ import annotations

from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import NotFoundError
from app.database.models import Notification


class NotificationService:
    async def create(self, db: AsyncSession, user_id: int, title: str, message: str,
                     notification_type: str = "INFO") -> Notification:
        item = Notification(user_id=user_id, title=title, message=message,
                            notification_type=notification_type)
        db.add(item)
        await db.flush()
        return item

    async def list(self, db: AsyncSession, user_id: int, unread_only: bool = False,
                   limit: int = 50) -> list[Notification]:
        query = select(Notification).where(Notification.user_id == user_id)
        if unread_only:
            query = query.where(Notification.is_read.is_(False))
        return list((await db.execute(query.order_by(Notification.created_at.desc()).limit(limit))).scalars().all())

    async def mark_read(self, db: AsyncSession, user_id: int, notification_id: int) -> Notification:
        item = (await db.execute(select(Notification).where(
            Notification.id == notification_id, Notification.user_id == user_id
        ))).scalar_one_or_none()
        if not item:
            raise NotFoundError("Notification not found")
        item.is_read = True
        await db.flush()
        return item


notification_service = NotificationService()
