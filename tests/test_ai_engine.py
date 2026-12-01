"""Deterministic analysis and optional AI evaluation."""
from __future__ import annotations

from decimal import Decimal

from app.config import settings
from app.intelligence.ai_engine import AIEngine
from app.intelligence.strategy_selector import select
from app.intelligence.technical_analysis import analyze_klines
from app.intelligence.signal_generator import SignalGenerator
from tests.helpers import make_klines


def test_indicators():
    snapshot = analyze_klines("BTCUSDT", "1h", make_klines())
    assert snapshot.status == "OK"
    for key in ("rsi", "macd", "ema9", "ema21", "ema50", "ema200", "atr", "adx", "bb_upper", "volume_ratio"):
        assert key in snapshot.indicators


def test_strategy_selector_returns_verdicts():
    snapshot = analyze_klines("BTCUSDT", "1h", make_klines())
    winner, verdicts = select(snapshot)
    assert len(verdicts) == 7
    assert winner.direction in ("BUY", "SELL", "HOLD")


async def test_ai_not_configured_keeps_deterministic_analysis():
    snapshot = analyze_klines("BTCUSDT", "1h", make_klines(slope=0.3))
    winner, _ = select(snapshot)
    engine = AIEngine(config=settings)
    assert engine.configured is False
    assessment = await engine.assess(snapshot, {"regime": "TEST"}, winner)
    assert assessment.provider_status == "NOT_CONFIGURED"
    assert assessment.direction == winner.direction
    assert assessment.to_dict()["confidence_is_probability_of_profit"] is False


async def test_signal_draft_contains_required_fields():
    generator = SignalGenerator(config=settings)
    draft = await generator.generate("BTCUSDT", klines=make_klines(slope=0.4))
    payload = draft.to_dict()
    for key in ("symbol", "market", "signal", "strategy", "confidence", "risk_status",
                "stop_loss", "take_profit", "as_of", "expires_at"):
        assert key in payload
    assert draft.signal in ("BUY", "SELL", "HOLD", "NO_TRADE")
    assert draft.risk_status == "NOT_APPROVED"


async def test_no_fabricated_price_when_data_missing():
    draft = await SignalGenerator(config=settings).generate("BTCUSDT", klines=[])
    assert draft.status == "DATA_UNAVAILABLE"
    assert draft.signal == "NO_TRADE"
    assert draft.entry_price is None
    assert draft.confidence == Decimal("0")
