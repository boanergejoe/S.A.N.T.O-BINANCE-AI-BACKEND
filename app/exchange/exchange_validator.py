"""Exchange precision, notional, permission and market eligibility validation."""
from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal, ROUND_DOWN

from app.core.exceptions import ExchangeError, ValidationError

BANNED_PERMISSIONS = {"withdraw", "withdrawals", "isWithdrawEnabled", "canWithdraw"}


@dataclass
class SymbolRules:
    symbol: str
    status: str
    base_asset: str
    quote_asset: str
    price_step: Decimal
    quantity_step: Decimal
    min_quantity: Decimal
    max_quantity: Decimal
    min_notional: Decimal

    def floor_price(self, value: Decimal) -> Decimal:
        return self._floor(value, self.price_step)

    def floor_quantity(self, value: Decimal) -> Decimal:
        return self._floor(value, self.quantity_step)

    @staticmethod
    def _floor(value: Decimal, step: Decimal) -> Decimal:
        if step <= 0:
            return value
        return (value / step).to_integral_value(rounding=ROUND_DOWN) * step

    def validate(self, price: Decimal | None, quantity: Decimal) -> tuple[bool, str | None]:
        if self.status != "TRADING":
            return False, f"Symbol {self.symbol} is {self.status}, not TRADING"
        if quantity < self.min_quantity or quantity > self.max_quantity:
            return False, f"Quantity outside [{self.min_quantity}, {self.max_quantity}]"
        if (quantity / self.quantity_step) % 1 != 0:
            return False, f"Quantity does not respect step {self.quantity_step}"
        if price is not None:
            if price <= 0 or (price / self.price_step) % 1 != 0:
                return False, f"Price does not respect tick {self.price_step}"
            if price * quantity < self.min_notional:
                return False, f"Notional below minimum {self.min_notional}"
        return True, None


def parse_symbol_rules(info: dict, symbol: str) -> SymbolRules:
    symbols = info.get("symbols", [])
    item = next((s for s in symbols if s.get("symbol") == symbol), None)
    if item is None:
        raise ValidationError(f"Symbol {symbol} is not listed on this exchange environment")
    if item.get("status") not in ("TRADING", None):
        return SymbolRules(
            symbol=symbol, status=str(item.get("status")), base_asset=item.get("baseAsset", ""),
            quote_asset=item.get("quoteAsset", ""), price_step=Decimal("0"),
            quantity_step=Decimal("0"), min_quantity=Decimal("0"), max_quantity=Decimal("0"),
            min_notional=Decimal("0"),
        )
    price_step = Decimal("0.00000001")
    quantity_step = Decimal("0.00000001")
    min_quantity = Decimal("0")
    max_quantity = Decimal("Infinity")
    min_notional = Decimal("0")
    for f in item.get("filters", []):
        ftype = f.get("filterType")
        if ftype == "PRICE_FILTER":
            price_step = Decimal(f.get("tickSize", price_step))
        elif ftype == "LOT_SIZE":
            quantity_step = Decimal(f.get("stepSize", quantity_step))
            min_quantity = Decimal(f.get("minQty", min_quantity))
            max_quantity = Decimal(f.get("maxQty", max_quantity))
        elif ftype in ("MIN_NOTIONAL", "NOTIONAL"):
            min_notional = Decimal(f.get("minNotional", f.get("notional", min_notional)))
    return SymbolRules(
        symbol=symbol, status=str(item.get("status", "TRADING")),
        base_asset=item.get("baseAsset", ""), quote_asset=item.get("quoteAsset", ""),
        price_step=price_step, quantity_step=quantity_step, min_quantity=min_quantity,
        max_quantity=max_quantity, min_notional=min_notional,
    )


def validate_account_permissions(account: dict, *, require_spot: bool = True) -> list[str]:
    """Reject keys that allow withdrawal. Never enable live trading with such keys."""
    problems: list[str] = []
    for key in BANNED_PERMISSIONS:
        if account.get(key) is True:
            problems.append(f"API key has prohibited permission: {key}")
    if require_spot and account.get("canTrade") is False:
        problems.append("API key does not permit trading")
    return problems


def ensure_trading_permissions(account: dict) -> None:
    problems = validate_account_permissions(account)
    if problems:
        raise ExchangeError("Exchange credential permissions failed validation", details={"problems": problems})
