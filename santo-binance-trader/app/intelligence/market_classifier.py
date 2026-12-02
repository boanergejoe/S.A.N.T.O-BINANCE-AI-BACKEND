"""Market regime classification from deterministic indicators."""
from __future__ import annotations

from app.intelligence.technical_analysis import TechnicalSnapshot


def classify(snapshot: TechnicalSnapshot) -> dict[str, str]:
    if snapshot.status != "OK":
        return {"regime": "UNKNOWN", "trend": "UNKNOWN", "volatility": "UNKNOWN",
                "momentum": "UNKNOWN", "suitability": "NO_TRADE"}
    suitable = snapshot.trend in ("UPTREND", "STRONG_UPTREND", "DOWNTREND", "STRONG_DOWNTREND") \
        and snapshot.volatility != "SQUEEZE"
    return {
        "regime": snapshot.trend if snapshot.momentum == "BULLISH" else
                  ("REVERSAL_RISK" if snapshot.momentum == "BEARISH" and "UP" in snapshot.trend else snapshot.trend),
        "trend": snapshot.trend,
        "volatility": snapshot.volatility,
        "momentum": snapshot.momentum,
        "suitability": "TREND_CONFIRMED" if suitable else "WAIT",
    }
