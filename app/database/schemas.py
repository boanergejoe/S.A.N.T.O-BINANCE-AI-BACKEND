"""Pydantic request/response schemas for the Base44 API."""
from __future__ import annotations

from datetime import datetime
from decimal import Decimal
from typing import Any, Generic, Literal, TypeVar

from pydantic import BaseModel, ConfigDict, Field, field_validator

T = TypeVar("T")


class ApiModel(BaseModel):
    model_config = ConfigDict(from_attributes=True, populate_by_name=True)


class ApiResponse(ApiModel, Generic[T]):
    status: Literal["success"] = "success"
    data: T
    meta: dict[str, Any] | None = None


class ErrorEnvelope(ApiModel):
    status: Literal["error"] = "error"
    error: dict[str, Any]


class PaginatedData(ApiModel, Generic[T]):
    items: list[T]
    total: int
    page: int
    page_size: int


class PageParams(ApiModel):
    page: int = Field(1, ge=1)
    page_size: int = Field(50, ge=1, le=200)


class UserOut(ApiModel):
    id: int
    external_user_id: str
    email: str | None
    role: str
    is_active: bool
    created_at: datetime


class BotStatusOut(ApiModel):
    status: str
    trading_mode: str
    emergency_stop: bool
    last_heartbeat: datetime | None
    last_analysis: datetime | None
    last_trade: datetime | None
    error_message: str | None
    worker_owner: str | None = None


class DashboardOverview(ApiModel):
    trading_mode: str
    bot_status: str
    account_balance: Decimal
    available_balance: Decimal
    unrealized_pnl: Decimal
    realized_pnl: Decimal
    open_positions: int
    daily_loss: Decimal
    connection_status: str
    last_updated: datetime
    simulated: bool


class PerformanceOut(ApiModel):
    realized_pnl: Decimal
    unrealized_pnl: Decimal
    win_rate: Decimal
    total_trades: int
    maximum_drawdown: Decimal
    simulated: bool


class AnalyzeRequest(ApiModel):
    symbol: str = Field(min_length=3, max_length=32)
    market_type: Literal["SPOT", "FUTURES"] = "SPOT"
    interval: str = "1h"
    limit: int = Field(200, ge=30, le=1000)
    strategy: str | None = None

    @field_validator("symbol")
    @classmethod
    def _symbol(cls, value: str) -> str:
        v = value.upper().replace("/", "").replace("_", "")
        if not v.isalnum():
            raise ValueError("Invalid symbol")
        return v


class SignalOut(ApiModel):
    id: int | None = None
    symbol: str
    market: str
    signal: str
    strategy: str
    confidence: Decimal
    entry_price: Decimal | None = None
    stop_loss: Decimal | None = None
    take_profit: Decimal | None = None
    risk_reward_ratio: Decimal | None = None
    risk_status: str
    reason: str | None = None
    technical_summary: dict[str, Any] | None = None
    market_conditions: dict[str, Any] | None = None
    created_at: datetime | None = None
    expires_at: datetime | None = None


class OrderCreate(ApiModel):
    symbol: str = Field(min_length=3, max_length=32)
    market_type: Literal["SPOT", "FUTURES"] = "SPOT"
    side: Literal["BUY", "SELL"]
    order_type: Literal["MARKET", "LIMIT"] = "MARKET"
    quantity: Decimal | None = Field(default=None, gt=0)
    quote_quantity: Decimal | None = Field(default=None, gt=0)
    price: Decimal | None = Field(default=None, gt=0)
    stop_loss: Decimal | None = Field(default=None, gt=0)
    take_profit: Decimal | None = Field(default=None, gt=0)
    signal_id: int | None = None
    idempotency_key: str | None = Field(default=None, max_length=128)

    @field_validator("symbol")
    @classmethod
    def _symbol(cls, value: str) -> str:
        return value.upper().replace("/", "").replace("_", "")


class OrderOut(ApiModel):
    id: int
    symbol: str
    market_type: str
    side: str
    order_type: str
    quantity: Decimal
    price: Decimal | None
    status: str
    execution_mode: str
    exchange_order_id: str | None
    simulated: bool
    fees: Decimal
    slippage: Decimal
    reject_reason: str | None
    created_at: datetime
    updated_at: datetime


class PositionOut(ApiModel):
    id: int
    symbol: str
    market_type: str
    side: str
    entry_price: Decimal
    current_price: Decimal
    quantity: Decimal
    unrealized_pnl: Decimal
    stop_loss: Decimal | None
    take_profit: Decimal | None
    protective_status: str
    status: str
    simulated: bool
    opened_at: datetime
    closed_at: datetime | None


class TradeOut(ApiModel):
    id: int
    symbol: str
    market_type: str
    entry_price: Decimal
    exit_price: Decimal
    quantity: Decimal
    realized_pnl: Decimal
    fees: Decimal
    strategy_name: str | None
    simulated: bool
    closed_at: datetime


class PortfolioOut(ApiModel):
    trading_mode: str
    equity: Decimal
    cash: Decimal
    available_balance: Decimal
    unrealized_pnl: Decimal
    realized_pnl: Decimal
    exposure_percent: Decimal
    simulated: bool
    assets: list[dict[str, Any]]


class RiskReportOut(ApiModel):
    equity: Decimal
    risk_per_trade_percent: Decimal
    max_risk_amount: Decimal
    daily_loss: Decimal
    daily_loss_limit_percent: Decimal
    weekly_loss: Decimal
    weekly_loss_limit_percent: Decimal
    exposure_percent: Decimal
    max_exposure_percent: Decimal
    open_positions: int
    max_open_positions: int
    total_portfolio_risk: Decimal
    limits_source: str
    hard_ceiling_enforced: bool


class RiskSettingsOut(ApiModel):
    risk_per_trade_percent: Decimal
    daily_loss_limit_percent: Decimal
    weekly_loss_limit_percent: Decimal
    max_exposure_percent: Decimal
    max_open_positions: int
    max_futures_leverage: int
    martingale_enabled: bool
    averaging_down_enabled: bool


class RiskSettingsUpdate(ApiModel):
    risk_per_trade_percent: Decimal = Field(gt=0, le=100)
    daily_loss_limit_percent: Decimal = Field(gt=0, le=100)
    weekly_loss_limit_percent: Decimal = Field(gt=0, le=100)
    max_exposure_percent: Decimal = Field(gt=0, le=100)
    max_open_positions: int = Field(ge=1, le=100)
    max_futures_leverage: int = Field(1, ge=1, le=1)
    martingale_enabled: bool = False
    averaging_down_enabled: bool = False


class SettingsOut(ApiModel):
    trading_mode: str
    selected_markets: list[str]
    selected_symbols: list[str]
    selected_strategies: list[str]
    risk_profile: str
    automatic_trading_enabled: bool
    futures_enabled: bool
    live_trading_allowed: bool
    futures_trading_allowed: bool
    watchlist_defaults: list[str]


class SettingsUpdate(ApiModel):
    trading_mode: Literal["PAPER", "TESTNET", "LIVE"] | None = None
    selected_markets: list[Literal["SPOT", "FUTURES"]] | None = None
    selected_symbols: list[str] | None = None
    selected_strategies: list[str] | None = None
    risk_profile: Literal["CONSERVATIVE", "MODERATE", "AGGRESSIVE"] | None = None
    automatic_trading_enabled: bool | None = None
    futures_enabled: bool | None = None


class ExchangeConnect(ApiModel):
    api_key: str = Field(min_length=10, max_length=256)
    api_secret: str = Field(min_length=10, max_length=256)
    environment: Literal["TESTNET", "PRODUCTION"] = "TESTNET"


class ExchangeStatusOut(ApiModel):
    configured: bool
    environment: str
    connection_status: str
    key_fingerprint: str | None
    last_verified_at: datetime | None
    permissions: dict[str, Any] | None
    withdrawals_enabled: bool
    live_trading_allowed: bool
    reason: str | None = None


class NotificationOut(ApiModel):
    id: int
    title: str
    message: str
    notification_type: str
    is_read: bool
    created_at: datetime


class ReportSummaryOut(ApiModel):
    total_trades: int
    winning_trades: int
    losing_trades: int
    net_profit: Decimal
    realized_pnl: Decimal
    unrealized_pnl: Decimal
    simulated: bool
    generated_at: datetime


class StrategyPerformanceOut(ApiModel):
    strategy_name: str
    total_trades: int
    winning_trades: int
    losing_trades: int
    win_rate: Decimal
    net_profit: Decimal
    maximum_drawdown: Decimal


class MarketPriceOut(ApiModel):
    symbol: str
    price: Decimal
    price_change_percent: Decimal | None = None
    source: str
    as_of: datetime
    stale: bool = False


class MarketAnalysisOut(ApiModel):
    symbol: str
    interval: str
    status: str
    trend: str
    volatility: str
    momentum: str
    indicators: dict[str, Any]
    reason: str | None = None
    as_of: datetime | None = None
