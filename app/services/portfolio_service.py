"""Portfolio valuation from persisted positions and paper cash."""
from __future__ import annotations

from decimal import Decimal

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.database.models import PaperAccount, TradingPosition
from app.dependencies import ensure_bot_settings, ensure_paper_account
from app.execution.paper_engine import paper_engine
from app.exchange.binance_client import BinanceClient
from app.exchange.binance_spot import BinanceSpotAdapter
from app.intelligence.technical_analysis import to_decimal


class PortfolioService:
    def __init__(self, client: BinanceClient | None = None):
        self.client = client

    async def overview(self, db: AsyncSession, user_id: int) -> dict:
        bot = await ensure_bot_settings(user_id, db)
        mode = bot.trading_mode
        positions = (await db.execute(select(TradingPosition).where(
            TradingPosition.user_id == user_id, TradingPosition.status == "OPEN"
        ))).scalars().all()
        account = await ensure_paper_account(user_id, db)
        if mode == "PAPER":
            equity = to_decimal(account.cash_balance)
            cash = equity
        else:
            try:
                equity = await BinanceSpotAdapter().equity()
                cash = equity
            except Exception:
                equity = to_decimal(account.cash_balance)
                cash = equity
        unrealized = Decimal("0")
        assets: list[dict] = []
        for p in positions:
            price = to_decimal(p.current_price)
            if self.client:
                try:
                    price = to_decimal((await self.client.ticker_price(p.symbol, p.market_type))["price"])
                    p.current_price = price
                except Exception:
                    pass
            pnl = paper_engine.unrealized(p, price)
            p.unrealized_pnl = pnl
            unrealized += pnl
            assets.append({
                "symbol": p.symbol, "quantity": str(p.quantity), "price": str(price),
                "unrealized_pnl": str(pnl), "simulated": p.simulated,
            })
        equity += unrealized
        exposure = sum((to_decimal(p.quantity) * to_decimal(p.current_price) for p in positions), Decimal("0"))
        exposure_pct = exposure / equity * 100 if equity > 0 else Decimal("0")

        # Keep money fields at exchange-style precision so API strings are stable.
        q8 = lambda value: value.quantize(Decimal("0.00000000"))
        return {
            "trading_mode": mode, "equity": q8(equity), "cash": q8(cash),
            "available_balance": q8(cash), "unrealized_pnl": q8(unrealized),
            "realized_pnl": q8(to_decimal(account.realized_pnl)),
            "exposure_percent": exposure_pct, "simulated": mode == "PAPER",
            "assets": assets, "open_positions": len(positions),
        }

    async def balances(self, db: AsyncSession, user_id: int) -> list[dict]:
        data = await self.overview(db, user_id)
        return [
            {"asset": "USDT", "balance": str(data["cash"]), "available": str(data["available_balance"]),
             "equity": str(data["equity"]), "simulated": data["simulated"],
             "label": "SIMULATED_PAPER" if data["simulated"] else "EXCHANGE_REPORTED"},
        ]


portfolio_service = PortfolioService()
