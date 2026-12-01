"""Decimal position sizing and exchange minimum-notional rejection."""
from __future__ import annotations

from decimal import Decimal

from app.risk.position_sizing import calculate_position_size
from tests.helpers import rules


def test_position_size_respects_risk_budget():
    result = calculate_position_size(
        equity=Decimal("50"), entry_price=Decimal("100"), stop_loss=Decimal("99"),
        rules=rules(), risk_percent=Decimal("0.25"),
    )
    assert result.approved
    assert result.risk_amount == Decimal("0.12500000")
    assert result.quantity * Decimal("100") <= Decimal("50") * Decimal("0.20")
    assert result.fees > 0


def test_exposure_cap_applied():
    result = calculate_position_size(
        equity=Decimal("50"), entry_price=Decimal("100"), stop_loss=Decimal("99"),
        rules=rules(min_notional="1"), risk_percent=Decimal("1"), max_exposure_percent=Decimal("2"),
    )
    assert result.approved
    assert result.notional <= Decimal("1.00")


def test_min_notional_rejection_never_increases_risk():
    strict = rules(min_notional="100000")
    result = calculate_position_size(
        equity=Decimal("50"), entry_price=Decimal("100"), stop_loss=Decimal("99"),
        rules=strict, risk_percent=Decimal("0.25"),
    )
    assert not result.approved
    assert result.quantity == 0
    assert "notional" in result.reason.lower()


def test_wrong_stop_side_rejected():
    result = calculate_position_size(
        equity=Decimal("50"), entry_price=Decimal("100"), stop_loss=Decimal("101"),
        rules=rules(), risk_percent=Decimal("0.25"),
    )
    assert not result.approved
    assert "side" in result.reason.lower()


def test_step_precision_applied():
    rule = rules(step="0.1")
    result = calculate_position_size(
        equity=Decimal("50"), entry_price=Decimal("100"), stop_loss=Decimal("99"),
        rules=rule, risk_percent=Decimal("0.25"),
    )
    assert result.approved
    assert (result.quantity / Decimal("0.1")) == (result.quantity / Decimal("0.1")).to_integral_value()
