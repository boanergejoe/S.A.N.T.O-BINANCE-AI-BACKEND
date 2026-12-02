"""Report aggregation for Base44 reporting endpoints."""
from __future__ import annotations

from datetime import datetime, timezone

from sqlalchemy.ext.asyncio import AsyncSession

from app.services.performance_service import performance_service


class ReportService:
    async def summary(self, db: AsyncSession, user_id: int) -> dict:
        data = await performance_service.summary(db, user_id)
        data["generated_at"] = datetime.now(timezone.utc)
        return data

    async def strategy_performance(self, db: AsyncSession, user_id: int) -> list[dict]:
        return await performance_service.strategies(db, user_id)


report_service = ReportService()
