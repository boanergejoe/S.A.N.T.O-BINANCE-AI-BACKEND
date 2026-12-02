"""Fully functional paper trading engine. All balances/fills are explicitly simulated."""
from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal

from app.config import Settings, settings as global_settings


@dataclass(frozen=True)
class PaperFill:
    status: str
    fill_price: Decimal
    quantity: Decimal
    notional: Decimal
    fees: Decimal
    slippage: Decimal
    simulated: bool = True
    label: str = "SIMULATED_PAPER_FILL"


class PaperEngine:
    def __init__(self, config: Settings | None = None):
        self.config = config or global_settings

    def fill(self, *, side: str, order_type: str, reference_price: Decimal, quantity: Decimal,
             limit_price: Decimal | None = None) -> PaperFill:
        price = limit_price if order_type == "LIMIT" and limit_price else reference_price
        slippage_rate = self.config.paper_slippage_percent / 100
        if side == "BUY":
            fill_price = price * (1 + slippage_rate)
        else:
            fill_price = price * (1 - slippage_rate)
        notional = fill_price * quantity
        fees = notional * self.config.paper_fee_percent / 100
        return PaperFill("FILLED", fill_price, quantity, notional, fees,
                         abs(fill_price - price) * quantity, True)

    @staticmethod
    def unrealized(position, price: Decimal) -> Decimal:
        multiplier = Decimal("1") if position.side == "LONG" else Decimal("-1")
        return (price - Decimal(str(position.entry_price))) * Decimal(str(position.quantity)) * multiplier

    @staticmethod
    def realized(side: str, entry: Decimal, exit_price: Decimal, quantity: Decimal) -> Decimal:
        multiplier = Decimal("1") if side == "LONG" else Decimal("-1")
        return (exit_price - entry) * quantity * multiplier


paper_engine = PaperEngine()
