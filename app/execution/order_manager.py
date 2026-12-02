"""Controlled execution pipeline. No order is submitted before independent risk approval."""
from __future__ import annotations

import hashlib
from dataclasses import dataclass
from datetime import datetime, timezone
from decimal import Decimal

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import Settings, settings as global_settings
from app.core.exceptions import (
    DataUnavailableError, EmergencyStopError, ExchangeError, NotConfiguredError,
    RiskRejectedError, ValidationError,
)
from app.core.logging import logger
from app.database.models import (
    AuditLog, IdempotencyRecord, PaperAccount, TradingOrder, User,
)
from app.dependencies import (
    check_not_emergency, ensure_bot_settings, ensure_bot_status, ensure_paper_account,
)
from app.exchange.binance_client import BinanceClient, client_order_id
from app.exchange.binance_futures import BinanceFuturesAdapter
from app.exchange.binance_spot import BinanceSpotAdapter
from app.exchange.user_credentials import user_binance_client
from app.exchange.exchange_validator import (
    SymbolRules, ensure_trading_permissions, parse_symbol_rules,
)
from app.execution.paper_engine import paper_engine
from app.execution.position_manager import position_manager
from app.execution.protective_orders import protective_orders
from app.risk.risk_manager import RiskDecision, RiskManager, TradeProposal, risk_manager
from app.intelligence.technical_analysis import to_decimal


@dataclass
class ExecutionRequest:
    symbol: str
    market_type: str = "SPOT"
    side: str = "BUY"
    order_type: str = "MARKET"
    quantity: Decimal | None = None
    price: Decimal | None = None
    stop_loss: Decimal | None = None
    take_profit: Decimal | None = None
    signal_id: int | None = None
    idempotency_key: str | None = None
    strategy_name: str | None = None
    market_price: Decimal | None = None
    rules: SymbolRules | None = None
    execution_mode: str | None = None
    source: str = "MANUAL"


def synthetic_rules(symbol: str) -> SymbolRules:
    """Conservative engineering limits for paper mode when exchange info is unreachable."""
    return SymbolRules(symbol, "TRADING", symbol[:-4], "USDT", Decimal("0.00000001"),
                       Decimal("0.00000001"), Decimal("0.00000001"), Decimal("1000000"),
                       Decimal("5"))


def derive_idempotency(user_id: int, request: ExecutionRequest) -> str:
    if request.idempotency_key:
        return request.idempotency_key
    raw = f"{user_id}|{request.symbol}|{request.market_type}|{request.side}|{request.order_type}|" \
          f"{request.quantity}|{request.price}|{request.signal_id}"
    return "auto_" + hashlib.sha256(raw.encode()).hexdigest()[:32]


class OrderManager:
    def __init__(self, config: Settings | None = None, risk: RiskManager | None = None,
                 client: BinanceClient | None = None, spot_adapter=None, futures_adapter=None):
        self.config = config or global_settings
        self.risk = risk or risk_manager
        self.client = client
        self.spot_adapter = spot_adapter
        self.futures_adapter = futures_adapter

    def _mode(self, request: ExecutionRequest, configured_mode: str) -> str:
        mode = (request.execution_mode or configured_mode).upper()
        if mode not in ("PAPER", "TESTNET", "LIVE"):
            raise NotConfiguredError("Unsupported trading mode")
        if mode == "LIVE" and not self.config.live_trading_allowed:
            raise NotConfiguredError("Live trading not authorized")
        if (
            request.market_type.upper() == "FUTURES"
            and mode != "PAPER"
            and not self.config.futures_trading_allowed
        ):
            raise NotConfiguredError("Futures trading is disabled")
        return mode

    async def _price(
        self, request: ExecutionRequest, mode: str, client: BinanceClient | None = None
    ) -> Decimal:
        if request.market_price is not None:
            return to_decimal(request.market_price)
        market = request.market_type.upper()
        active_client = client or self.client or BinanceClient(environment=self.config.binance_environment)
        owns = client is None and self.client is None
        try:
            payload = await active_client.ticker_price(request.symbol, market)
            return to_decimal(payload["price"])
        except Exception as exc:
            raise DataUnavailableError(
                f"No validated market price for {request.symbol}; order not placed",
                details={"reason": type(exc).__name__},
            ) from exc
        finally:
            if owns:
                await active_client.aclose()

    async def _rules(
        self, request: ExecutionRequest, mode: str, client: BinanceClient | None = None
    ) -> SymbolRules:
        if request.rules is not None:
            return request.rules
        active_client = client or self.client or BinanceClient(environment=self.config.binance_environment)
        owns = client is None and self.client is None
        try:
            info = await active_client.exchange_info(request.market_type.upper(), request.symbol)
            return parse_symbol_rules(info, request.symbol)
        except Exception as exc:
            if mode == "PAPER":
                logger.warning("Using conservative synthetic rules for paper symbol %s", request.symbol)
                return synthetic_rules(request.symbol)
            raise ExchangeError(f"Exchange symbol rules unavailable: {type(exc).__name__}") from exc
        finally:
            if owns:
                await active_client.aclose()

    def _adapter(self, request: ExecutionRequest, client: BinanceClient | None = None):
        if request.market_type.upper() == "FUTURES":
            if not self.config.futures_trading_allowed:
                raise NotConfiguredError("Futures trading is disabled")
            return self.futures_adapter or BinanceFuturesAdapter(client)
        return self.spot_adapter or BinanceSpotAdapter(client)

    async def _replay(self, db: AsyncSession, user_id: int, key: str) -> dict | None:
        record = (await db.execute(select(IdempotencyRecord).where(
            IdempotencyRecord.user_id == user_id, IdempotencyRecord.key == key,
            IdempotencyRecord.scope == "order",
        ))).scalar_one_or_none()
        if record is None:
            return None
        payload = dict(record.response)
        payload["idempotent_replay"] = True
        return payload

    async def execute(self, db: AsyncSession, user: User, request: ExecutionRequest) -> dict:
        request.symbol = request.symbol.upper().replace("/", "").replace("_", "")
        request.market_type = request.market_type.upper()
        request.side = request.side.upper()
        request.order_type = request.order_type.upper()
        if request.side not in ("BUY", "SELL"):
            raise ValidationError("Side must be BUY or SELL")
        if request.order_type not in ("MARKET", "LIMIT"):
            raise ValidationError("Only MARKET and LIMIT orders are supported")
        if request.order_type == "LIMIT" and (request.price is None or request.price <= 0):
            raise ValidationError("LIMIT orders require a positive price")

        key = derive_idempotency(user.id, request)
        replay = await self._replay(db, user.id, key)
        if replay is not None:
            return replay
        bot_settings = await ensure_bot_settings(user.id, db)
        mode = self._mode(request, bot_settings.trading_mode)
        client = self.client
        owns_client = False
        if mode in ("TESTNET", "LIVE") and client is None:
            client = await user_binance_client(db, user.id, mode)
            owns_client = True
        try:
            return await self._execute(db, user, request, mode, client)
        finally:
            if owns_client and client is not None:
                await client.aclose()

    async def _execute(
        self, db: AsyncSession, user: User, request: ExecutionRequest,
        mode: str, client: BinanceClient | None,
    ) -> dict:
        key = derive_idempotency(user.id, request)
        await check_not_emergency(user, db)
        status = await ensure_bot_status(user.id, db)
        price = await self._price(request, mode, client)
        rules = await self._rules(request, mode, client)
        reference = request.price if request.order_type == "LIMIT" and request.price else price

        proposal = TradeProposal(
            symbol=request.symbol, market_type=request.market_type, side=request.side,
            entry_price=reference, stop_loss=request.stop_loss, take_profit=request.take_profit,
            quantity=request.quantity, rules=rules, strategy_name=request.strategy_name,
            execution_mode=mode,
        )
        if mode == "PAPER":
            equity = await self._paper_equity(db, user)
            available_balance = None
            if request.side == "BUY" and reference > 0:
                account = await ensure_paper_account(user.id, db)
                available_balance = to_decimal(account.cash_balance) / reference
        else:
            equity, available_balance = await self._equity(
                user, mode, request.market_type, client, rules, request.side, reference
            )
        decision: RiskDecision = await self.risk.validate(
            db=db, user=user, proposal=proposal, equity=equity, rules=rules,
            available_asset_balance=available_balance,
        )

        if request.quantity is not None and request.quantity > decision.quantity:
            decision = RiskDecision(False, "Requested quantity exceeds the approved risk budget",
                                    checks={"requested_vs_approved": False}, limits=decision.limits)
        await self.risk.reject_and_persist(db, user, decision, equity, proposal)

        if not decision.approved:
            order = TradingOrder(
                user_id=user.id, signal_id=request.signal_id, idempotency_key=key,
                symbol=request.symbol, market_type=request.market_type, side=request.side,
                order_type=request.order_type, quantity=request.quantity or decision.quantity,
                price=reference, status="REJECTED", execution_mode=mode, simulated=mode == "PAPER",
                reject_reason=decision.reason, strategy_name=request.strategy_name,
            )
            db.add(order)
            await db.flush()
            db.add(IdempotencyRecord(user_id=user.id, key=key, scope="order",
                                     response={"order_id": order.id, "status": "REJECTED",
                                               "reason": decision.reason}))
            db.add(AuditLog(user_id=user.id, action="ORDER_REJECTED", resource_type="order",
                            resource_id=str(order.id), status="REJECTED", details={"reason": decision.reason}))
            # Terminal outcomes must survive the API error response. Without an
            # explicit commit the session closes and rolls back this audit trail.
            await db.commit()
            raise RiskRejectedError(decision.reason,
                                    details={"order_id": order.id, "checks": decision.checks,
                                             "limits": {k: str(v) for k, v in decision.limits.items()}})

        quantity = decision.quantity
        if request.quantity is not None:
            if request.quantity <= 0:
                raise ValidationError("Requested quantity must be positive")
            requested = rules.floor_quantity(request.quantity)
            valid, reason = rules.validate(reference, requested)
            if not valid:
                await self.risk.reject_and_persist(
                    db, user,
                    RiskDecision(False, reason or "Requested quantity is invalid",
                                 checks={"requested_quantity": False}, limits=decision.limits),
                    equity, proposal,
                )
                raise RiskRejectedError(reason or "Requested quantity is invalid")
            quantity = requested
        order = TradingOrder(
            user_id=user.id, signal_id=request.signal_id, idempotency_key=key,
            symbol=request.symbol, market_type=request.market_type, side=request.side,
            order_type=request.order_type, quantity=quantity, price=reference,
            status="PENDING", execution_mode=mode, simulated=mode == "PAPER",
            fees=decision.fees, slippage=decision.slippage, strategy_name=request.strategy_name,
        )
        db.add(order)
        await db.flush()

        try:
            if mode == "PAPER":
                fill = paper_engine.fill(side=request.side, order_type=request.order_type,
                                         reference_price=price, quantity=quantity,
                                         limit_price=request.price)
                fill_price = fill.fill_price
                order.status = "FILLED"
                order.price = fill_price
                order.fees = fill.fees
                order.slippage = fill.slippage
                account = await ensure_paper_account(user.id, db)
                if request.side == "BUY":
                    account.cash_balance = to_decimal(account.cash_balance) - fill.notional - fill.fees
            else:
                adapter = self._adapter(request, client)
                params: dict = {"quantity": str(quantity), "idempotencyKey": key}
                if request.order_type == "LIMIT":
                    params["price"] = str(request.price)
                    params["timeInForce"] = "GTC"
                if request.market_type == "FUTURES":
                    params["reduceOnly"] = "false"
                cid = client_order_id("ORDER", key, request.symbol, request.side)
                order.client_order_id = cid
                def _is_confirmed_fill(payload: dict) -> bool:
                    status = str(payload.get("status", "")).upper()
                    executed = to_decimal(payload.get("executedQty") or payload.get("cumQty") or 0)
                    original = to_decimal(payload.get("origQty") or quantity)
                    return status == "FILLED" or (original > 0 and executed >= original)

                try:
                    result = await adapter.place_order(request.symbol, request.side,
                                                       request.order_type, params)
                    order.exchange_order_id = str(result.get("orderId", "")) or None
                    # A LIMIT order can be accepted (NEW) without executing. Only
                    # create a local position after a confirmed fill.
                    order.status = "FILLED" if _is_confirmed_fill(result) else "SUBMITTED"
                    fill_price = to_decimal(result.get("avgPrice") or result.get("price") or reference)
                except Exception as exc:
                    # Never blindly retry an order with unknown execution status. Reconcile first.
                    try:
                        found = await adapter.query_order(request.symbol, client_order_id=cid)
                        order.exchange_order_id = str(found.get("orderId", ""))
                        order.status = "FILLED" if _is_confirmed_fill(found) else "SUBMITTED"
                        fill_price = to_decimal(found.get("avgPrice") or found.get("price") or reference)
                    except Exception:
                        order.status = "UNKNOWN"
                        fill_price = reference
                        await self.risk.reject_and_persist(
                            db, user,
                            RiskDecision(False, "Order status unknown after submit; manual reconciliation required",
                                         checks={"reconciliation": False}, limits=decision.limits),
                            equity, proposal,
                        )
                        db.add(IdempotencyRecord(user_id=user.id, key=key, scope="order",
                                                 response={"order_id": order.id, "status": "UNKNOWN",
                                                           "client_order_id": cid,
                                                           "reason": "Manual reconciliation required"}))
                        # Persist UNKNOWN state before the error response; a
                        # rollback here would make duplicate submission likely.
                        await db.commit()
                        raise ExchangeError("Order submission status unknown; reconciled as UNKNOWN",
                                            details={"client_order_id": cid, "cause": type(exc).__name__})
        except (DataUnavailableError, NotConfiguredError, ExchangeError):
            await db.flush()
            raise

        position = None
        protective = "PENDING_RECONCILIATION"
        if order.status == "FILLED":
            position = await position_manager.open(db, user.id, order, fill_price,
                                                   request.stop_loss, request.take_profit)
            futures_adapter = self.futures_adapter
            if request.market_type == "FUTURES" and mode != "PAPER":
                futures_adapter = futures_adapter or BinanceFuturesAdapter(client)
            protective = await protective_orders.place(
                db, user, position, request.stop_loss, request.take_profit, mode, futures_adapter
            )
        else:
            # Accepted but not filled (e.g. resting LIMIT): no local position.
            # Monitoring/reconciliation must update it once a fill is confirmed.
            logger.info("Order %s is %s; position creation deferred until confirmed fill",
                        order.id, order.status)
        if position is not None:
            status.last_trade = datetime.now(timezone.utc)
        status.last_heartbeat = datetime.now(timezone.utc)
        db.add(AuditLog(user_id=user.id, action="ORDER_SUBMITTED", resource_type="order",
                        resource_id=str(order.id), details={
                            "symbol": request.symbol, "side": request.side, "mode": mode,
                            "quantity": str(quantity), "simulated": order.simulated,
                            "protective_status": protective, "source": request.source,
                        }))
        response = {
            "order_id": order.id, "position_id": position.id if position else None,
            "status": order.status,
            "execution_mode": mode, "simulated": order.simulated,
            "symbol": request.symbol, "side": request.side, "quantity": str(quantity),
            "fill_price": str(fill_price), "fees": str(order.fees),
            "risk_decision": decision.to_dict(), "protective_status": protective,
            "idempotency_key": key, "idempotent_replay": False,
        }
        db.add(IdempotencyRecord(user_id=user.id, key=key, scope="order", response=response))
        await db.flush()
        return response

    async def _paper_equity(self, db: AsyncSession, user: User) -> Decimal:
        account = await ensure_paper_account(user.id, db)
        positions = await position_manager_open_positions(db, user.id)
        unrealized = sum((p.unrealized_pnl for p in positions), Decimal("0"))
        return to_decimal(account.cash_balance) + unrealized

    async def _equity(
        self, user: User, mode: str, market_type: str, client: BinanceClient | None,
        rules: SymbolRules, side: str, reference_price: Decimal,
    ) -> tuple[Decimal, Decimal | None]:
        if mode in ("TESTNET", "LIVE"):
            if mode == "LIVE" and not self.config.live_trading_allowed:
                raise NotConfiguredError("Live trading not authorized")
            if client is None:
                raise NotConfiguredError("Verified Binance credentials are required")
            if market_type.upper() == "FUTURES":
                account = await client.futures_account()
                ensure_trading_permissions(account, require_spot=False)
                available_balance = Decimal(str(account.get("availableBalance", "0")))
                available_quantity = (
                    available_balance / reference_price
                    if reference_price > 0 else Decimal("0")
                )
                return BinanceClient.equity_from_futures_account(account), available_quantity
            account = await client.spot_account()
            ensure_trading_permissions(account)
            equity = BinanceClient.equity_from_spot_account(account)
            asset = rules.quote_asset if side == "BUY" else rules.base_asset
            free_balance = sum(
                (to_decimal(balance.get("free", "0"))
                 for balance in account.get("balances", [])
                 if balance.get("asset") == asset),
                Decimal("0"),
            )
            available_quantity = (
                free_balance / reference_price
                if side == "BUY" and reference_price > 0
                else free_balance
            )
            return equity, available_quantity
        raise NotConfiguredError("Unsupported exchange trading mode")


async def position_manager_open_positions(db: AsyncSession, user_id: int):
    from app.database.models import TradingPosition
    return (await db.execute(select(TradingPosition).where(
        TradingPosition.user_id == user_id, TradingPosition.status == "OPEN"
    ))).scalars().all()


order_manager = OrderManager()
