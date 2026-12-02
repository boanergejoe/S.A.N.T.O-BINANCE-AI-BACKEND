"""Seven deterministic strategies with weighted voting. No trade is guaranteed profitable."""
from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal

from app.intelligence.technical_analysis import TechnicalSnapshot


@dataclass(frozen=True)
class StrategyVerdict:
    name: str
    direction: str  # BUY / SELL / HOLD
    strength: Decimal  # 0..1
    reason: str


def _verdict(name: str, direction: str, strength: float, reason: str) -> StrategyVerdict:
    return StrategyVerdict(name, direction, Decimal(str(max(0.0, min(1.0, strength)))), reason)


def evaluate_all(snapshot: TechnicalSnapshot) -> list[StrategyVerdict]:
    if snapshot.status != "OK":
        return []
    i = snapshot.indicators
    price = snapshot.price
    assert price is not None
    rsi = float(i["rsi"])
    hist = float(i["macd_histogram"])
    e9, e21, e50, e200 = (float(i[k]) for k in ("ema9", "ema21", "ema50", "ema200"))
    atr = float(i["atr"])
    vol_ratio = float(i["volume_ratio"])

    results = [
        _verdict("TREND_FOLLOWING",
                 "BUY" if e9 > e21 > e50 and float(price) > e200 else
                 "SELL" if e9 < e21 < e50 and float(price) < e200 else "HOLD",
                 0.75 if abs(hist) > 0 else 0.4,
                 "EMA stack aligned with price" if e9 > e21 > e50 or e9 < e21 < e50 else "EMA stack not aligned"),
        _verdict("MOVING_AVERAGE_CROSSOVER",
                 "BUY" if e9 > e21 else "SELL" if e9 < e21 else "HOLD",
                 min(0.8, abs(e9 - e21) / float(price) * 20),
                 "EMA9 relative to EMA21"),
        _verdict("RSI_REVERSAL",
                 "BUY" if rsi < 32 else "SELL" if rsi > 68 else "HOLD",
                 (32 - rsi) / 32 if rsi < 32 else (rsi - 68) / 32 if rsi > 68 else 0.0,
                 f"RSI={rsi:.1f}"),
        _verdict("MACD_MOMENTUM",
                 "BUY" if hist > 0 and float(i["macd"]) > float(i["macd_signal"]) else
                 "SELL" if hist < 0 else "HOLD",
                 min(0.8, abs(hist) / max(atr, 1e-9)),
                 "MACD histogram direction"),
        _verdict("BREAKOUT",
                 "BUY" if snapshot.resistance and price > snapshot.resistance and vol_ratio > 1 else
                 "SELL" if snapshot.support and price < snapshot.support and vol_ratio > 1 else "HOLD",
                 min(0.8, vol_ratio / 3),
                 "Price range break with volume confirmation"),
        _verdict("SUPPORT_RESISTANCE",
                 "BUY" if snapshot.support and price <= snapshot.support * Decimal("1.005") else
                 "SELL" if snapshot.resistance and price >= snapshot.resistance * Decimal("0.995") else "HOLD",
                 0.5 if snapshot.support or snapshot.resistance else 0.0,
                 "Proximity to recent support/resistance"),
        _verdict("VOLATILITY",
                 "BUY" if snapshot.volatility == "SQUEEZE" and e9 > e21 else
                 "SELL" if snapshot.volatility == "SQUEEZE" and e9 < e21 else "HOLD",
                 0.45 if snapshot.volatility == "SQUEEZE" else 0.0,
                 f"Volatility regime {snapshot.volatility}; expansion trades are confirmation-gated"),
    ]
    return results


def select(snapshot: TechnicalSnapshot) -> tuple[StrategyVerdict, list[StrategyVerdict]]:
    verdicts = evaluate_all(snapshot)
    winners = [v for v in verdicts if v.direction != "HOLD"]
    if not winners:
        return _verdict("NO_TRADE", "HOLD", 0.0, "No strategy produced a directional verdict"), verdicts
    winner = max(winners, key=lambda v: v.strength)
    agreement = sum(1 for v in winners if v.direction == winner.direction)
    adjusted = _verdict(
        winner.name, winner.direction,
        float(winner.strength) * (0.7 + 0.1 * agreement),
        f"{winner.reason}; {agreement}/{sum(1 for v in verdicts if v.direction != 'HOLD')} strategies agree",
    )
    return adjusted, verdicts
