"""Conservative Decimal position sizing. Never increases risk to satisfy exchange minimums."""
from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal, ROUND_DOWN

from app.exchange.exchange_validator import SymbolRules


@dataclass(frozen=True)
class SizeResult:
    approved: bool
    quantity: Decimal
    notional: Decimal
    risk_amount: Decimal
    max_loss_per_unit: Decimal
    fees: Decimal
    slippage: Decimal
    reason: str | None = None

    def to_dict(self) -> dict:
        return {
            "approved": self.approved, "quantity": str(self.quantity),
            "notional": str(self.notional), "risk_amount": str(self.risk_amount),
            "max_loss_per_unit": str(self.max_loss_per_unit), "fees": str(self.fees),
            "slippage": str(self.slippage), "reason": self.reason,
        }


def _floor(value: Decimal, step: Decimal) -> Decimal:
    if step <= 0:
        return value
    return (value / step).to_integral_value(rounding=ROUND_DOWN) * step


def calculate_position_size(
    *,
    equity: Decimal,
    entry_price: Decimal,
    stop_loss: Decimal,
    rules: SymbolRules,
    risk_percent: Decimal,
    fee_percent: Decimal = Decimal("0.1"),
    slippage_percent: Decimal = Decimal("0.05"),
    max_exposure_percent: Decimal = Decimal("20"),
    available_asset_balance: Decimal | None = None,
    direction: str = "BUY",
) -> SizeResult:
    zero = Decimal("0")
    if equity <= 0 or entry_price <= 0 or stop_loss <= 0:
        return SizeResult(False, zero, zero, zero, zero, zero, zero, "Invalid equity or price")
    # Validate the protective stop before adding any slippage allowance. A
    # slippage buffer must never make an invalid stop direction look tradeable.
    if direction == "BUY" and stop_loss >= entry_price:
        return SizeResult(False, zero, zero, zero, zero, zero, zero,
                          "Stop loss is not on the correct side of entry price")
    if direction == "SELL" and stop_loss <= entry_price:
        return SizeResult(False, zero, zero, zero, zero, zero, zero,
                          "Stop loss is not on the correct side of entry price")
    risk_amount = (equity * risk_percent / 100).quantize(Decimal("0.00000001"), rounding=ROUND_DOWN)
    slippage_allowance = entry_price * slippage_percent / 100
    if direction == "BUY":
        per_unit_risk = entry_price - stop_loss + slippage_allowance
    else:
        per_unit_risk = stop_loss - entry_price + slippage_allowance
    if per_unit_risk <= 0:
        return SizeResult(False, zero, zero, risk_amount, per_unit_risk, zero, slippage_allowance,
                          "Stop loss is not on the correct side of entry price")

    quantity = risk_amount / per_unit_risk
    exposure_cap = (equity * max_exposure_percent / 100) / entry_price
    quantity = min(quantity, exposure_cap)
    if available_asset_balance is not None:
        quantity = min(quantity, available_asset_balance)
    quantity = rules.floor_quantity(quantity)
    if quantity <= 0:
        return SizeResult(False, zero, zero, risk_amount, per_unit_risk, zero, slippage_allowance,
                          "Risk budget is too small for one valid unit")
    if not _is_multiple(quantity, rules.quantity_step):
        quantity = _floor(quantity, rules.quantity_step)
    notional = quantity * entry_price
    fees = notional * fee_percent / 100
    if notional < rules.min_notional:
        return SizeResult(False, zero, notional, risk_amount, per_unit_risk, fees, slippage_allowance,
                          f"Minimum notional {rules.min_notional} not met; risk budget not increased")
    if fees >= risk_amount:
        return SizeResult(False, zero, notional, risk_amount, per_unit_risk, fees, slippage_allowance,
                          "Fees consume the entire risk budget")
    ok, reason = rules.validate(entry_price, quantity)
    if not ok:
        return SizeResult(False, zero, notional, risk_amount, per_unit_risk, fees, slippage_allowance, reason)
    return SizeResult(True, quantity, notional, risk_amount, per_unit_risk, fees, slippage_allowance)


def _is_multiple(value: Decimal, step: Decimal) -> bool:
    if step <= 0:
        return True
    return (value / step) == (value / step).to_integral_value()
