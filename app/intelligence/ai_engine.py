"""Hybrid AI: deterministic first, optional provider assessment as a veto/confirmation layer.

Confidence is a model score, NOT a probability of profit. If no provider is configured the
deterministic engine keeps working and reports NOT_CONFIGURED explicitly.
"""
from __future__ import annotations

import json
from dataclasses import dataclass
from decimal import Decimal

import httpx

from app.config import Settings, settings as global_settings
from app.core.exceptions import ValidationError
from app.core.logging import logger
from app.intelligence.strategy_selector import StrategyVerdict
from app.intelligence.technical_analysis import TechnicalSnapshot

VALID_DIRECTIONS = {"BUY", "SELL", "HOLD", "NO_TRADE"}


@dataclass(frozen=True)
class AIAssessment:
    direction: str
    confidence: Decimal
    reason: str
    provider_status: str
    provider_direction: str | None = None

    def to_dict(self) -> dict:
        return {
            "direction": self.direction, "confidence": str(self.confidence),
            "reason": self.reason, "provider_status": self.provider_status,
            "provider_direction": self.provider_direction,
            "confidence_is_probability_of_profit": False,
        }


class AIEngine:
    def __init__(self, config: Settings | None = None, client: httpx.AsyncClient | None = None):
        self.config = config or global_settings
        self._client = client

    @property
    def configured(self) -> bool:
        return self.config.ai_provider == "OPENAI_COMPATIBLE" and bool(self.config.ai_api_key)

    @staticmethod
    def _clamp(value: object) -> Decimal:
        try:
            number = Decimal(str(value))
        except Exception:
            return Decimal("0")
        return max(Decimal("0"), min(Decimal("1"), number))

    async def _provider_assessment(self, snapshot: TechnicalSnapshot, conditions: dict,
                                   strategy: StrategyVerdict) -> tuple[str, Decimal, str]:
        system = (
            "You are a conservative crypto trading analyst. Return ONLY JSON with keys: "
            "direction (BUY|SELL|HOLD|NO_TRADE), confidence (0..1), reason (<=200 chars). "
            "Confidence is a heuristic score, not a probability of profit. Never claim certainty."
        )
        user_payload = json.dumps({
            "symbol": snapshot.symbol, "market_conditions": conditions,
            "indicators": snapshot.indicators, "price": str(snapshot.price),
            "strategy": strategy.name, "strategy_direction": strategy.direction,
            "strategy_strength": str(strategy.strength),
        })
        owns_client = self._client is None
        client = self._client or httpx.AsyncClient(timeout=self.config.request_timeout_seconds)
        try:
            response = await client.post(
                f"{self.config.ai_base_url.rstrip('/')}/chat/completions",
                headers={"Authorization": f"Bearer {self.config.ai_api_key}",
                         "Content-Type": "application/json"},
                json={"model": self.config.ai_model, "temperature": 0,
                      "response_format": {"type": "json_object"},
                      "messages": [{"role": "system", "content": system},
                                   {"role": "user", "content": user_payload}]},
            )
            response.raise_for_status()
            content = response.json()["choices"][0]["message"]["content"]
            parsed = json.loads(content)
            direction = str(parsed.get("direction", "NO_TRADE")).upper()
            if direction not in VALID_DIRECTIONS:
                raise ValidationError("AI provider returned an invalid direction")
            return direction, self._clamp(parsed.get("confidence", 0)), str(parsed.get("reason", ""))[:200]
        except Exception as exc:
            logger.warning("AI provider assessment failed (%s); deterministic result retained", type(exc).__name__)
            return "NO_TRADE", Decimal("0"), "AI provider unavailable; deterministic analysis only"
        finally:
            if owns_client:
                await client.aclose()

    async def assess(self, snapshot: TechnicalSnapshot, conditions: dict,
                     strategy: StrategyVerdict) -> AIAssessment:
        base_confidence = strategy.strength if strategy.direction in ("BUY", "SELL") else Decimal("0")
        if snapshot.status != "OK":
            return AIAssessment("NO_TRADE", Decimal("0"), snapshot.summary, "DATA_UNAVAILABLE")
        if not self.configured:
            return AIAssessment(
                strategy.direction, base_confidence,
                f"Deterministic assessment only; provider={self.config.ai_provider}",
                "NOT_CONFIGURED",
            )
        direction, confidence, reason = await self._provider_assessment(snapshot, conditions, strategy)
        # AI can veto or reduce confidence. It can never create an entry the strategies did not propose.
        if direction in ("HOLD", "NO_TRADE") or direction != strategy.direction:
            return AIAssessment("NO_TRADE", Decimal("0"),
                                f"AI did not confirm deterministic {strategy.direction}: {reason}",
                                "PROVIDER_OK", provider_direction=direction)
        blended = (base_confidence + confidence) / 2
        return AIAssessment(strategy.direction, blended,
                            f"Deterministic + AI confirmation: {reason}",
                            "PROVIDER_OK", provider_direction=direction)


ai_engine = AIEngine()
