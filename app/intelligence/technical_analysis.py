"""Deterministic technical analysis using pandas/numpy. No live data is fabricated."""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
from decimal import Decimal, InvalidOperation
from typing import Any

import numpy as np
import pandas as pd

from app.core.exceptions import DataUnavailableError

KLINE_COLUMNS = ["open_time", "open", "high", "low", "close", "volume", "close_time",
                 "quote_volume", "trades", "taker_buy_base", "taker_buy_quote", "ignore"]


def to_decimal(value: Any) -> Decimal:
    try:
        if value is None or (isinstance(value, float) and not np.isfinite(value)) or pd.isna(value):
            return Decimal("0")
        return Decimal(str(value))
    except (InvalidOperation, TypeError, ValueError):
        return Decimal("0")


def klines_to_frame(klines: list[list[Any]]) -> pd.DataFrame:
    rows = [row[:12] + [None] * (12 - len(row)) for row in klines if len(row) >= 6]
    frame = pd.DataFrame(rows, columns=KLINE_COLUMNS)
    for col in ("open", "high", "low", "close", "volume"):
        frame[col] = pd.to_numeric(frame[col], errors="coerce")
    frame["open_time"] = pd.to_datetime(frame["open_time"], unit="ms", utc=True, errors="coerce")
    return frame.dropna(subset=["open", "high", "low", "close"])


def rsi(close: pd.Series, period: int = 14) -> pd.Series:
    delta = close.diff()
    gains = delta.clip(lower=0)
    losses = -delta.clip(upper=0)
    avg_gain = gains.ewm(alpha=1 / period, adjust=False, min_periods=period).mean()
    avg_loss = losses.ewm(alpha=1 / period, adjust=False, min_periods=period).mean()
    rs = avg_gain / avg_loss.replace(0, np.nan)
    result = 100 - (100 / (1 + rs))
    return result.fillna(50)


def macd(close: pd.Series, fast: int = 12, slow: int = 26, signal: int = 9):
    fast_line = close.ewm(span=fast, adjust=False).mean()
    slow_line = close.ewm(span=slow, adjust=False).mean()
    line = fast_line - slow_line
    signal_line = line.ewm(span=signal, adjust=False).mean()
    return line, signal_line, line - signal_line


def atr(frame: pd.DataFrame, period: int = 14) -> pd.Series:
    prev_close = frame["close"].shift(1)
    ranges = pd.concat([
        frame["high"] - frame["low"],
        (frame["high"] - prev_close).abs(),
        (frame["low"] - prev_close).abs(),
    ], axis=1).max(axis=1)
    return ranges.ewm(alpha=1 / period, adjust=False, min_periods=period).mean()


def adx(frame: pd.DataFrame, period: int = 14) -> pd.Series:
    up = frame["high"].diff()
    down = -frame["low"].diff()
    plus = np.where((up > down) & (up > 0), up, 0.0)
    minus = np.where((down > up) & (down > 0), down, 0.0)
    tr = atr(frame, period)
    plus_di = 100 * pd.Series(plus, index=frame.index).ewm(alpha=1 / period, adjust=False).mean() / tr.replace(0, np.nan)
    minus_di = 100 * pd.Series(minus, index=frame.index).ewm(alpha=1 / period, adjust=False).mean() / tr.replace(0, np.nan)
    dx = ((plus_di - minus_di).abs() / (plus_di + minus_di).replace(0, np.nan)) * 100
    return dx.ewm(alpha=1 / period, adjust=False, min_periods=period).mean().fillna(0)


def bollinger(close: pd.Series, period: int = 20, std: float = 2.0):
    middle = close.rolling(period).mean()
    sigma = close.rolling(period).std()
    return middle - std * sigma, middle, middle + std * sigma


@dataclass
class TechnicalSnapshot:
    symbol: str
    interval: str
    status: str
    as_of: datetime | None
    price: Decimal | None
    trend: str
    volatility: str
    momentum: str
    support: Decimal | None
    resistance: Decimal | None
    indicators: dict[str, Any]
    summary: str

    def to_dict(self) -> dict[str, Any]:
        return {
            "symbol": self.symbol, "interval": self.interval, "status": self.status,
            "as_of": self.as_of.isoformat() if self.as_of else None,
            "price": str(self.price) if self.price is not None else None,
            "trend": self.trend, "volatility": self.volatility, "momentum": self.momentum,
            "support": str(self.support) if self.support is not None else None,
            "resistance": str(self.resistance) if self.resistance is not None else None,
            "indicators": self.indicators, "summary": self.summary,
        }


def unavailable(symbol: str, interval: str, reason: str) -> TechnicalSnapshot:
    return TechnicalSnapshot(
        symbol=symbol, interval=interval, status="DATA_UNAVAILABLE", as_of=None, price=None,
        trend="UNKNOWN", volatility="UNKNOWN", momentum="UNKNOWN", support=None, resistance=None,
        indicators={}, summary=reason,
    )


def analyze_klines(symbol: str, interval: str, klines: list[list[Any]]) -> TechnicalSnapshot:
    if not klines or len(klines) < 30:
        return unavailable(symbol, interval, "Fewer than 30 candles received; no executable signal")
    frame = klines_to_frame(klines)
    if len(frame) < 30:
        return unavailable(symbol, interval, "Candles failed validation; no executable signal")
    close = frame["close"]
    price = to_decimal(close.iloc[-1])
    if price <= 0:
        return unavailable(symbol, interval, "Invalid latest price; no executable signal")

    ema9 = close.ewm(span=9, adjust=False).mean()
    ema21 = close.ewm(span=21, adjust=False).mean()
    ema50 = close.ewm(span=50, adjust=False).mean()
    ema200 = close.ewm(span=200, adjust=False).mean() if len(close) >= 200 else close.ewm(span=min(200, len(close)), adjust=False).mean()
    sma20 = close.rolling(20).mean()
    lower, middle, upper = bollinger(close)
    macd_line, signal_line, histogram = macd(close)
    rsi_value = rsi(close)
    atr_value = atr(frame)
    adx_value = adx(frame)
    volume_sma = frame["volume"].rolling(20).mean()
    last_volume = frame["volume"].iloc[-1]
    volume_ratio = float(last_volume / volume_sma.iloc[-1]) if volume_sma.iloc[-1] and pd.notna(volume_sma.iloc[-1]) else 0.0

    window = min(50, len(frame) - 1)
    recent = frame.iloc[-window - 1:-1]
    support = to_decimal(recent["low"].min())
    resistance = to_decimal(recent["high"].max())

    trend = "UPTREND" if ema9.iloc[-1] > ema21.iloc[-1] > ema50.iloc[-1] else (
        "DOWNTREND" if ema9.iloc[-1] < ema21.iloc[-1] < ema50.iloc[-1] else "RANGE"
    )
    if price > to_decimal(ema200.iloc[-1]) and trend == "UPTREND":
        trend = "STRONG_UPTREND"
    elif price < to_decimal(ema200.iloc[-1]) and trend == "DOWNTREND":
        trend = "STRONG_DOWNTREND"

    atr_pct = float(atr_value.iloc[-1] / close.iloc[-1] * 100) if close.iloc[-1] else 0.0
    volatility = "LOW" if atr_pct < 0.5 else "HIGH" if atr_pct > 2.5 else "NORMAL"
    rsi_last = float(rsi_value.iloc[-1])
    momentum = "BULLISH" if rsi_last > 55 and histogram.iloc[-1] > 0 else (
        "BEARISH" if rsi_last < 45 and histogram.iloc[-1] < 0 else "NEUTRAL"
    )
    band_width = (upper.iloc[-1] - lower.iloc[-1]) / middle.iloc[-1] if middle.iloc[-1] else 0
    if band_width < 0.02:
        volatility = "SQUEEZE"

    indicators = {
        "rsi": round(rsi_last, 4),
        "macd": round(float(macd_line.iloc[-1]), 8),
        "macd_signal": round(float(signal_line.iloc[-1]), 8),
        "macd_histogram": round(float(histogram.iloc[-1]), 8),
        "ema9": round(float(ema9.iloc[-1]), 8),
        "ema21": round(float(ema21.iloc[-1]), 8),
        "ema50": round(float(ema50.iloc[-1]), 8),
        "ema200": round(float(ema200.iloc[-1]), 8),
        "sma20": round(float(sma20.iloc[-1]), 8),
        "bb_lower": round(float(lower.iloc[-1]), 8),
        "bb_middle": round(float(middle.iloc[-1]), 8),
        "bb_upper": round(float(upper.iloc[-1]), 8),
        "atr": round(float(atr_value.iloc[-1]), 8),
        "atr_percent": round(atr_pct, 4),
        "adx": round(float(adx_value.iloc[-1]), 4),
        "volume_ratio": round(volume_ratio, 4),
        "volume_trend": "ABOVE_AVERAGE" if volume_ratio > 1.2 else "BELOW_AVERAGE" if volume_ratio < 0.8 else "NORMAL",
        "last_volume": round(float(last_volume), 4),
        "candle_count": len(frame),
    }
    if "close_time" in frame.columns and pd.notna(frame["close_time"].iloc[-1]):
        as_of = pd.to_datetime(frame["close_time"].iloc[-1], unit="ms", utc=True).to_pydatetime()
    else:
        as_of = datetime.now(timezone.utc)
    summary = (
        f"{trend} / {momentum} momentum / {volatility} volatility; "
        f"RSI {rsi_last:.1f}, ATR% {atr_pct:.2f}, ADX {float(adx_value.iloc[-1]):.1f}"
    )
    return TechnicalSnapshot(symbol, interval, "OK", as_of, price, trend, volatility, momentum,
                             support, resistance, indicators, summary)
