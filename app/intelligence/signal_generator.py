"""Signal orchestration: market data -> indicators -> strategies -> AI -> signal draft."""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from typing import Any

from app.config import Settings, settings as global_settings
from app.exchange.binance_client import BinanceClient
from app.intelligence.ai_engine import AIAssessment, AIEngine, ai_engine as global_ai_engine
from app.intelligence.market_classifier import classify
from app.intelligence.strategy_selector import StrategyVerdict, select
from app.intelligence.technical_analysis import TechnicalSnapshot, analyze_klines, unavailable


@dataclass
class SignalDraft:
    symbol: str
    market: str
    signal: str
    strategy: str
    confidence: Decimal
    entry_price: Decimal | None = None
    stop_loss: Decimal | None = None
    take_profit: Decimal | None = None
    risk_reward_ratio: Decimal | None = None
    risk_status: str = "NOT_APPROVED"
    reason: str | None = None
    technical_summary: dict[str, Any] = field(default_factory=dict)
    market_conditions: dict[str, Any] = field(default_factory=dict)
    ai_assessment: dict[str, Any] = field(default_factory=dict)
    status: str = "OK"
    as_of: datetime | None = None
    expires_at: datetime | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "symbol": self.symbol, "market": self.market, "signal": self.signal,
            "strategy": self.strategy,
            "confidence": str(self.confidence),
            "entry_price": str(self.entry_price) if self.entry_price is not None else None,
            "stop_loss": str(self.stop_loss) if self.stop_loss is not None else None,
            "take_profit": str(self.take_profit) if self.take_profit is not None else None,
            "risk_reward_ratio": str(self.risk_reward_ratio) if self.risk_reward_ratio is not None else None,
            "risk_status": self.risk_status, "reason": self.reason,
            "technical_summary": self.technical_summary,
            "market_conditions": self.market_conditions,
            "ai_assessment": self.ai_assessment,
            "status": self.status,
            "as_of": self.as_of.isoformat() if self.as_of else None,
            "expires_at": self.expires_at.isoformat() if self.expires_at else None,
        }


def _draft_from_snapshot(symbol: str, market: str, snapshot: TechnicalSnapshot,
                         reason: str | None = None, status: str = "OK") -> SignalDraft:
    return SignalDraft(
        symbol=symbol, market=market, signal="NO_TRADE", strategy="NONE",
        confidence=Decimal("0"), risk_status="NOT_APPROVED",
        reason=reason or snapshot.summary, technical_summary=snapshot.to_dict(),
        status=status, as_of=snapshot.as_of,
    )


def _build_levels(price: Decimal, atr: Decimal, direction: str):
    stop_distance = max(atr * Decimal("1.5"), price * Decimal("0.005"))
    stop_distance = min(stop_distance, price * Decimal("0.05"))
    reward_distance = stop_distance * Decimal("2")
    if direction == "BUY":
        return price - stop_distance, price + reward_distance, Decimal("2")
    return price + stop_distance, price - reward_distance, Decimal("2")


class SignalGenerator:
    def __init__(self, config: Settings | None = None, ai: AIEngine | None = None,
                 client: BinanceClient | None = None):
        self.config = config or global_settings
        self.ai = ai or global_ai_engine
        self.client = client

    async def generate(self, symbol: str, market_type: str = "SPOT", interval: str = "1h",
                       limit: int = 200, klines: list[list[Any]] | None = None) -> SignalDraft:
        symbol = symbol.upper().replace("/", "").replace("_", "")
        market = market_type.upper()
        if klines is None:
            client = self.client or BinanceClient(environment=self.config.binance_environment)
            owns = self.client is None
            try:
                klines = await client.klines(symbol, interval, limit, market)
            except Exception as exc:
                return SignalDraft(
                    symbol=symbol, market=market, signal="NO_TRADE", strategy="NONE",
                    confidence=Decimal("0"), risk_status="NOT_APPROVED",
                    reason=f"Market data unavailable: {type(exc).__name__}", status="DATA_UNAVAILABLE",
                )
            finally:
                if owns:
                    await client.aclose()
        snapshot = analyze_klines(symbol, interval, klines)
        if snapshot.status != "OK" or snapshot.price is None:
            return _draft_from_snapshot(symbol, market, snapshot, status="DATA_UNAVAILABLE")
        age = (datetime.now(timezone.utc) - snapshot.as_of).total_seconds() if snapshot.as_of else 1e9
        if age > self.config.market_data_max_age_seconds:
            snapshot.status = "DATA_UNAVAILABLE"
            return _draft_from_snapshot(
                symbol, market, snapshot,
                reason=f"Market data is stale ({age:.0f}s old); no executable signal",
                status="DATA_UNAVAILABLE",
            )

        conditions = classify(snapshot)
        strategy, verdicts = select(snapshot)
        assessment: AIAssessment = await self.ai.assess(snapshot, conditions, strategy)
        draft = _draft_from_snapshot(symbol, market, snapshot, reason=assessment.reason)
        draft.market_conditions = conditions
        draft.technical_summary["strategies"] = [v.__dict__ | {"strength": str(v.strength)} for v in verdicts]
        draft.technical_summary["strategy_verdict"] = strategy.reason
        draft.ai_assessment = assessment.to_dict()
        draft.strategy = strategy.name
        draft.signal = assessment.direction
        draft.confidence = assessment.confidence
        draft.as_of = snapshot.as_of

        if assessment.direction in ("BUY", "SELL"):
            atr = Decimal(str(snapshot.indicators["atr"]))
            sl, tp, rr = _build_levels(snapshot.price, atr, assessment.direction)
            draft.entry_price = snapshot.price
            draft.stop_loss = sl
            draft.take_profit = tp
            draft.risk_reward_ratio = rr
            draft.expires_at = datetime.now(timezone.utc) + timedelta(seconds=self.config.signal_max_age_seconds)
            draft.reason = "Candidate signal; risk engine approval required before execution"
        return draft


signal_generator = SignalGenerator()
