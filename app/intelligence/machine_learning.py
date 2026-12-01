"""Optional ML evaluation. Honest UNAVAILABLE/NOT_TRAINED statuses; never fabricated outputs."""
from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal

from app.config import settings
from app.core.logging import logger
from app.intelligence.technical_analysis import TechnicalSnapshot

ENABLED = False  # opt-in; disabled until validated on out-of-sample data


@dataclass(frozen=True)
class MLEvaluation:
    status: str
    direction: str
    confidence: Decimal
    reason: str

    def to_dict(self) -> dict:
        return {"status": self.status, "direction": self.direction,
                "confidence": str(self.confidence), "reason": self.reason}


class MLEvaluator:
    def __init__(self, enabled: bool = ENABLED):
        self.enabled = enabled

    def evaluate(self, snapshot: TechnicalSnapshot, closes: list[float]) -> MLEvaluation:
        if not self.enabled:
            return MLEvaluation("DISABLED", "NO_TRADE", Decimal("0"),
                                "ML module is opt-in and not enabled for trading")
        if len(closes) < 120:
            return MLEvaluation("NOT_TRAINED", "NO_TRADE", Decimal("0"),
                                "Insufficient historical rows to train/evaluate")
        try:
            import numpy as np
            from sklearn.linear_model import LogisticRegression
            series = np.asarray(closes, dtype=float)
            returns = series[1:] / series[:-1] - 1
            features = np.column_stack([returns[1:], returns[:-1]])
            labels = (returns[1:] > 0).astype(int)
            if len(labels) < 60:
                return MLEvaluation("NOT_TRAINED", "NO_TRADE", Decimal("0"), "Insufficient labelled examples")
            model = LogisticRegression(max_iter=200).fit(features, labels)
            prediction = model.predict_proba(features[-1:])[0][1]
            direction = "BUY" if prediction > 0.6 else "SELL" if prediction < 0.4 else "NO_TRADE"
            return MLEvaluation("OK", direction, Decimal(str(round(float(prediction), 4))),
                                "Supervised logistic model on lagged returns; informational only")
        except Exception as exc:
            logger.warning("ML evaluation failed (%s)", type(exc).__name__)
            return MLEvaluation("UNAVAILABLE", "NO_TRADE", Decimal("0"), "ML evaluation failed")


ml_evaluator = MLEvaluator()
