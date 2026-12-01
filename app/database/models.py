"""SQLAlchemy 2.x models. Decimal/NUMERIC columns are used for all monetary values."""
from __future__ import annotations

from datetime import datetime, timezone

from sqlalchemy import (
    Boolean, DateTime, ForeignKey, Index, Integer, JSON, Numeric, String,
    Text, UniqueConstraint, CheckConstraint,
)
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


MONEY = Numeric(22, 8)
PCT = Numeric(12, 6)


class Base(DeclarativeBase):
    pass


class TimestampMixin:
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, onupdate=utcnow, nullable=False
    )


class User(Base, TimestampMixin):
    __tablename__ = "users"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    external_user_id: Mapped[str] = mapped_column(String(255), unique=True, index=True, nullable=False)
    email: Mapped[str | None] = mapped_column(String(320), nullable=True)
    role: Mapped[str] = mapped_column(String(32), default="USER", nullable=False)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)

    exchange_connections: Mapped[list["ExchangeConnection"]] = relationship(back_populates="user", cascade="all, delete-orphan")
    bot_settings: Mapped[list["BotSettings"]] = relationship(back_populates="user", cascade="all, delete-orphan")
    signals: Mapped[list["AISignal"]] = relationship(back_populates="user", cascade="all, delete-orphan")
    orders: Mapped[list["TradingOrder"]] = relationship(back_populates="user", cascade="all, delete-orphan")
    positions: Mapped[list["TradingPosition"]] = relationship(back_populates="user", cascade="all, delete-orphan")
    trades: Mapped[list["CompletedTrade"]] = relationship(back_populates="user", cascade="all, delete-orphan")
    risk_events: Mapped[list["RiskEvent"]] = relationship(back_populates="user", cascade="all, delete-orphan")
    strategy_performance: Mapped[list["StrategyPerformance"]] = relationship(back_populates="user", cascade="all, delete-orphan")
    notifications: Mapped[list["Notification"]] = relationship(back_populates="user", cascade="all, delete-orphan")
    audit_logs: Mapped[list["AuditLog"]] = relationship(back_populates="user", cascade="all, delete-orphan")
    bot_status: Mapped[list["BotStatus"]] = relationship(back_populates="user", cascade="all, delete-orphan")
    paper_account: Mapped[list["PaperAccount"]] = relationship(back_populates="user", cascade="all, delete-orphan")
    risk_setting: Mapped[list["RiskSetting"]] = relationship(back_populates="user", cascade="all, delete-orphan")


class ExchangeConnection(Base, TimestampMixin):
    __tablename__ = "exchange_connections"
    __table_args__ = (
        UniqueConstraint("user_id", "exchange_name", "environment", name="uq_exchange_connection"),
    )
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True, nullable=False)
    exchange_name: Mapped[str] = mapped_column(String(32), default="BINANCE", nullable=False)
    environment: Mapped[str] = mapped_column(String(16), default="TESTNET", nullable=False)
    encrypted_api_key: Mapped[str] = mapped_column(Text, nullable=False)
    encrypted_api_secret: Mapped[str] = mapped_column(Text, nullable=False)
    api_key_fingerprint: Mapped[str | None] = mapped_column(String(16), nullable=True)
    connection_status: Mapped[str] = mapped_column(String(32), default="UNVERIFIED", nullable=False)
    last_verified_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    permissions: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    user: Mapped["User"] = relationship(back_populates="exchange_connections")


class BotSettings(Base, TimestampMixin):
    __tablename__ = "bot_settings"
    __table_args__ = (UniqueConstraint("user_id", name="uq_bot_settings_user"),)
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True, nullable=False)
    trading_mode: Mapped[str] = mapped_column(String(16), default="PAPER", nullable=False)
    selected_markets: Mapped[list] = mapped_column(JSON, default=lambda: ["SPOT"], nullable=False)
    selected_symbols: Mapped[list] = mapped_column(JSON, default=list, nullable=False)
    selected_strategies: Mapped[list] = mapped_column(JSON, default=list, nullable=False)
    risk_profile: Mapped[str] = mapped_column(String(16), default="CONSERVATIVE", nullable=False)
    automatic_trading_enabled: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    futures_enabled: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    user: Mapped["User"] = relationship(back_populates="bot_settings")


class RiskSetting(Base, TimestampMixin):
    """Persisted risk limits. Server hard ceilings are always enforced in code."""
    __tablename__ = "risk_settings"
    __table_args__ = (UniqueConstraint("user_id", name="uq_risk_settings_user"),)
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True, nullable=False)
    risk_per_trade_percent: Mapped[object] = mapped_column(MONEY, default=0.25, nullable=False)
    daily_loss_limit_percent: Mapped[object] = mapped_column(MONEY, default=1, nullable=False)
    weekly_loss_limit_percent: Mapped[object] = mapped_column(MONEY, default=3, nullable=False)
    max_exposure_percent: Mapped[object] = mapped_column(MONEY, default=20, nullable=False)
    max_open_positions: Mapped[int] = mapped_column(Integer, default=3, nullable=False)
    max_futures_leverage: Mapped[int] = mapped_column(Integer, default=1, nullable=False)
    martingale_enabled: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    averaging_down_enabled: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    user: Mapped["User"] = relationship(back_populates="risk_setting")


class AISignal(Base):
    __tablename__ = "ai_signals"
    __table_args__ = (
        Index("ix_signal_user_symbol_created", "user_id", "symbol", "created_at"),
    )
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True, nullable=False)
    symbol: Mapped[str] = mapped_column(String(32), index=True, nullable=False)
    market_type: Mapped[str] = mapped_column(String(16), default="SPOT", nullable=False)
    signal_type: Mapped[str] = mapped_column(String(16), nullable=False)
    strategy_name: Mapped[str] = mapped_column(String(64), nullable=False)
    entry_price: Mapped[object | None] = mapped_column(MONEY)
    stop_loss: Mapped[object | None] = mapped_column(MONEY)
    take_profit: Mapped[object | None] = mapped_column(MONEY)
    confidence_score: Mapped[object] = mapped_column(PCT, default=0, nullable=False)
    risk_reward_ratio: Mapped[object | None] = mapped_column(MONEY)
    technical_summary: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    market_conditions: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    risk_status: Mapped[str] = mapped_column(String(32), default="NOT_APPROVED", nullable=False)
    reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)
    user: Mapped["User"] = relationship(back_populates="signals")
    orders: Mapped[list["TradingOrder"]] = relationship(back_populates="signal")


class TradingOrder(Base, TimestampMixin):
    __tablename__ = "trading_orders"
    __table_args__ = (
        UniqueConstraint("user_id", "idempotency_key", name="uq_order_idempotency"),
        Index("ix_order_user_created", "user_id", "created_at"),
    )
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True, nullable=False)
    signal_id: Mapped[int | None] = mapped_column(ForeignKey("ai_signals.id", ondelete="SET NULL"))
    idempotency_key: Mapped[str] = mapped_column(String(128), nullable=False)
    exchange_order_id: Mapped[str | None] = mapped_column(String(128), index=True)
    client_order_id: Mapped[str | None] = mapped_column(String(128), index=True)
    symbol: Mapped[str] = mapped_column(String(32), index=True, nullable=False)
    market_type: Mapped[str] = mapped_column(String(16), default="SPOT", nullable=False)
    side: Mapped[str] = mapped_column(String(16), nullable=False)
    order_type: Mapped[str] = mapped_column(String(16), default="MARKET", nullable=False)
    quantity: Mapped[object] = mapped_column(MONEY, nullable=False)
    price: Mapped[object | None] = mapped_column(MONEY)
    stop_loss: Mapped[object | None] = mapped_column(MONEY)
    take_profit: Mapped[object | None] = mapped_column(MONEY)
    status: Mapped[str] = mapped_column(String(24), default="PENDING", index=True, nullable=False)
    execution_mode: Mapped[str] = mapped_column(String(16), default="PAPER", nullable=False)
    simulated: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    fees: Mapped[object] = mapped_column(MONEY, default=0, nullable=False)
    slippage: Mapped[object] = mapped_column(MONEY, default=0, nullable=False)
    reject_reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    parent_order_id: Mapped[int | None] = mapped_column(ForeignKey("trading_orders.id", ondelete="SET NULL"))
    strategy_name: Mapped[str | None] = mapped_column(String(64))
    user: Mapped["User"] = relationship(back_populates="orders")
    signal: Mapped["AISignal | None"] = relationship(back_populates="orders")


class TradingPosition(Base, TimestampMixin):
    __tablename__ = "trading_positions"
    __table_args__ = (Index("ix_position_user_status", "user_id", "status"),)
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True, nullable=False)
    order_id: Mapped[int | None] = mapped_column(ForeignKey("trading_orders.id", ondelete="SET NULL"))
    symbol: Mapped[str] = mapped_column(String(32), index=True, nullable=False)
    market_type: Mapped[str] = mapped_column(String(16), default="SPOT", nullable=False)
    side: Mapped[str] = mapped_column(String(16), default="LONG", nullable=False)
    entry_price: Mapped[object] = mapped_column(MONEY, nullable=False)
    current_price: Mapped[object] = mapped_column(MONEY, nullable=False)
    quantity: Mapped[object] = mapped_column(MONEY, nullable=False)
    unrealized_pnl: Mapped[object] = mapped_column(MONEY, default=0, nullable=False)
    stop_loss: Mapped[object | None] = mapped_column(MONEY)
    take_profit: Mapped[object | None] = mapped_column(MONEY)
    protective_status: Mapped[str] = mapped_column(String(24), default="NONE", nullable=False)
    status: Mapped[str] = mapped_column(String(16), default="OPEN", nullable=False)
    simulated: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    strategy_name: Mapped[str | None] = mapped_column(String(64))
    opened_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)
    closed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    user: Mapped["User"] = relationship(back_populates="positions")


class CompletedTrade(Base):
    __tablename__ = "completed_trades"
    __table_args__ = (Index("ix_trade_user_closed", "user_id", "closed_at"),)
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True, nullable=False)
    position_id: Mapped[int | None] = mapped_column(Integer)
    symbol: Mapped[str] = mapped_column(String(32), index=True, nullable=False)
    market_type: Mapped[str] = mapped_column(String(16), default="SPOT", nullable=False)
    side: Mapped[str] = mapped_column(String(16), default="LONG", nullable=False)
    entry_price: Mapped[object] = mapped_column(MONEY, nullable=False)
    exit_price: Mapped[object] = mapped_column(MONEY, nullable=False)
    quantity: Mapped[object] = mapped_column(MONEY, nullable=False)
    realized_pnl: Mapped[object] = mapped_column(MONEY, default=0, nullable=False)
    fees: Mapped[object] = mapped_column(MONEY, default=0, nullable=False)
    strategy_name: Mapped[str | None] = mapped_column(String(64))
    simulated: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    opened_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    closed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)
    user: Mapped["User"] = relationship(back_populates="trades")


class RiskEvent(Base):
    __tablename__ = "risk_events"
    __table_args__ = (Index("ix_risk_event_user_created", "user_id", "created_at"),)
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True, nullable=False)
    event_type: Mapped[str] = mapped_column(String(48), nullable=False)
    severity: Mapped[str] = mapped_column(String(16), default="WARNING", nullable=False)
    description: Mapped[str] = mapped_column(Text, nullable=False)
    equity_at_event: Mapped[object | None] = mapped_column(MONEY)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)
    user: Mapped["User"] = relationship(back_populates="risk_events")


class StrategyPerformance(Base, TimestampMixin):
    __tablename__ = "strategy_performance"
    __table_args__ = (UniqueConstraint("user_id", "strategy_name", name="uq_strategy_perf"),)
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True, nullable=False)
    strategy_name: Mapped[str] = mapped_column(String(64), nullable=False)
    total_trades: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    winning_trades: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    losing_trades: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    win_rate: Mapped[object] = mapped_column(PCT, default=0, nullable=False)
    net_profit: Mapped[object] = mapped_column(MONEY, default=0, nullable=False)
    maximum_drawdown: Mapped[object] = mapped_column(PCT, default=0, nullable=False)
    user: Mapped["User"] = relationship(back_populates="strategy_performance")


class Notification(Base):
    __tablename__ = "notifications"
    __table_args__ = (Index("ix_notification_user_read", "user_id", "is_read"),)
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True, nullable=False)
    title: Mapped[str] = mapped_column(String(200), nullable=False)
    message: Mapped[str] = mapped_column(Text, nullable=False)
    notification_type: Mapped[str] = mapped_column(String(32), default="INFO", nullable=False)
    is_read: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)
    user: Mapped["User"] = relationship(back_populates="notifications")


class AuditLog(Base):
    __tablename__ = "audit_logs"
    __table_args__ = (Index("ix_audit_user_created", "user_id", "created_at"),)
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    user_id: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    action: Mapped[str] = mapped_column(String(80), nullable=False)
    resource_type: Mapped[str | None] = mapped_column(String(48))
    resource_id: Mapped[str | None] = mapped_column(String(64))
    status: Mapped[str] = mapped_column(String(16), default="SUCCESS", nullable=False)
    details: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)
    user: Mapped["User | None"] = relationship(back_populates="audit_logs")


class BotStatus(Base, TimestampMixin):
    __tablename__ = "bot_status"
    __table_args__ = (UniqueConstraint("user_id", name="uq_bot_status_user"),)
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True, nullable=False)
    status: Mapped[str] = mapped_column(String(32), default="OFFLINE", nullable=False)
    trading_mode: Mapped[str] = mapped_column(String(16), default="PAPER", nullable=False)
    emergency_stop: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    emergency_stop_reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    last_heartbeat: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    last_analysis: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    last_trade: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    error_message: Mapped[str | None] = mapped_column(Text, nullable=True)
    user: Mapped["User"] = relationship(back_populates="bot_status")


class PaperAccount(Base, TimestampMixin):
    __tablename__ = "paper_accounts"
    __table_args__ = (UniqueConstraint("user_id", name="uq_paper_account_user"),)
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True, nullable=False)
    starting_balance: Mapped[object] = mapped_column(MONEY, nullable=False)
    cash_balance: Mapped[object] = mapped_column(MONEY, nullable=False)
    realized_pnl: Mapped[object] = mapped_column(MONEY, default=0, nullable=False)
    simulation_label: Mapped[str] = mapped_column(String(32), default="SIMULATED_PAPER", nullable=False)
    user: Mapped["User"] = relationship(back_populates="paper_account")


class WorkerLease(Base):
    __tablename__ = "worker_leases"
    __table_args__ = (UniqueConstraint("lease_key", name="uq_worker_lease_key"),)
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    lease_key: Mapped[str] = mapped_column(String(128), nullable=False)
    owner_id: Mapped[str] = mapped_column(String(128), nullable=False)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


class IdempotencyRecord(Base):
    __tablename__ = "idempotency_records"
    __table_args__ = (UniqueConstraint("user_id", "key", name="uq_idem_user_key"),)
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True, nullable=False)
    key: Mapped[str] = mapped_column(String(128), nullable=False)
    scope: Mapped[str] = mapped_column(String(48), default="order", nullable=False)
    response: Mapped[dict] = mapped_column(JSON, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)
