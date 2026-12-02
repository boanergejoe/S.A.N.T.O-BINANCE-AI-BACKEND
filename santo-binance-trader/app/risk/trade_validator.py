"""Signal freshness and pre-risk validation. Independent from the AI engine."""
from __future__ import annotations

from datetime import datetime, timezone
from decimal import Decimal

from app.config import Settings, settings as global_settings
from app.intelligence.signal_generator import SignalDraft


class TradeValidator:
    def __init__(self, config: Settings | None = None):
        self.config = config or global_settings

    def validate_signal(self, draft: SignalDraft) -> tuple[bool, str]:
        if draft.status == "DATA_UNAVAILABLE":
            return False, "Market data unavailable or stale"
        if draft.signal not in ("BUY", "SELL"):
            return False, f"Signal is {draft.signal}; no executable direction"
        if draft.entry_price is None or draft.stop_loss is None or draft.take_profit is None:
            return False, "Signal is missing entry, stop loss or take profit"
        if draft.confidence <= 0:
            return False, "Signal has no positive confidence score"
        if draft.expires_at is None or draft.expires_at <= datetime.now(timezone.utc):
            return False, "Signal has expired; re-analyse required"
        if draft.risk_status == "NOT_APPROVED":
            return False, "Signal has not been approved by the risk engine"
        if draft.risk_reward_ratio is None or draft.risk_reward_ratio < Decimal("1"):
            return False, "Risk-to-reward ratio is below 1"
        return True, "Signal structure valid"

    def validate_order_type(self, order_type: str) -> tuple[bool, str]:
        if order_type.upper() not in ("MARKET", "LIMIT"):
            return False, "Only MARKET and LIMIT orders are enabled in this release"
        return True, "Order type supported"


trade_validator = TradeValidator()
