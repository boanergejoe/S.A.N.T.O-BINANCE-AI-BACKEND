"""Central configuration. All secrets come from environment variables."""
from __future__ import annotations

import os
from functools import lru_cache
from decimal import Decimal
from typing import Literal

from pydantic import Field, field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env", env_file_encoding="utf-8", extra="ignore", case_sensitive=False
    )

    environment: Literal["development", "test", "production"] = "development"
    log_level: str = "INFO"
    database_url: str = "sqlite+aiosqlite:///./santo.db"

    # Base44 / identity
    santo_backend_url: str = ""
    santo_service_token: str = ""
    allowed_origins: str = ""
    jwt_public_key: str = ""
    jwt_jwks_url: str = ""
    jwt_algorithm: str = "RS256"
    jwt_audience: str = ""
    jwt_issuer: str = ""
    dev_jwt_secret: str = ""
    identity_assertion_audience: str = "santo-backend"

    # Exchange / crypto
    binance_environment: Literal["TESTNET", "PRODUCTION"] = "TESTNET"
    exchange_credentials_encryption_key: str = ""

    # AI
    ai_provider: Literal["NONE", "OPENAI_COMPATIBLE"] = "NONE"
    ai_api_key: str = ""
    ai_model: str = "gpt-4o-mini"
    ai_base_url: str = "https://api.openai.com/v1"

    # Trading safety gates
    trading_mode: Literal["PAPER", "TESTNET", "LIVE"] = "PAPER"
    live_trading_enabled: bool = False
    explicit_live_authorization: bool = False
    futures_enabled: bool = False
    automatic_trading_enabled: bool = False
    withdrawals_enabled: bool = False
    starting_paper_balance: Decimal = Decimal("50")

    risk_per_trade_percent: Decimal = Decimal("0.25")
    daily_loss_limit_percent: Decimal = Decimal("1")
    weekly_loss_limit_percent: Decimal = Decimal("3")
    max_exposure_percent: Decimal = Decimal("20")
    max_open_positions: int = 3
    max_futures_leverage: int = 1
    martingale_enabled: bool = False

    paper_fee_percent: Decimal = Decimal("0.1")
    paper_slippage_percent: Decimal = Decimal("0.05")
    signal_max_age_seconds: int = 180
    market_data_max_age_seconds: int = 60
    request_timeout_seconds: float = 10.0
    rate_limit_per_minute: int = 120

    redis_url: str = ""
    run_background_workers: bool = True
    worker_poll_seconds: int = 15

    # Immutable engineering ceilings. Frontend/user risk settings may be stricter, never looser.
    HARD_MAX_RISK_PER_TRADE_PERCENT: Decimal = Decimal("1")
    HARD_MAX_DAILY_LOSS_PERCENT: Decimal = Decimal("2")
    HARD_MAX_WEEKLY_LOSS_PERCENT: Decimal = Decimal("6")
    HARD_MAX_EXPOSURE_PERCENT: Decimal = Decimal("35")
    HARD_MAX_OPEN_POSITIONS: int = 6

    @field_validator("jwt_public_key", mode="before")
    @classmethod
    def _normalize_pem(cls, value: str) -> str:
        return (value or "").replace("\\n", "\n").strip()

    @field_validator("trading_mode", "binance_environment", "ai_provider", mode="before")
    @classmethod
    def _upper(cls, value: str) -> str:
        return str(value).upper()

    @field_validator("santo_service_token")
    @classmethod
    def _token_strength(cls, value: str) -> str:
        if value and len(value) < 24:
            raise ValueError("SANTO_SERVICE_TOKEN must be at least 24 characters")
        return value

    @model_validator(mode="after")
    def _validate(self) -> "Settings":
        if (
            os.getenv("RENDER", "").lower() == "true" or os.getenv("RENDER_SERVICE_ID")
        ) and self.environment != "production":
            raise ValueError("ENVIRONMENT=production is required on Render")
        if self.trading_mode == "LIVE" and not (
            self.live_trading_enabled and self.explicit_live_authorization
        ):
            raise ValueError(
                "TRADING_MODE=LIVE requires LIVE_TRADING_ENABLED=true AND "
                "EXPLICIT_LIVE_AUTHORIZATION=true"
            )
        if self.max_open_positions > self.HARD_MAX_OPEN_POSITIONS:
            raise ValueError("MAX_OPEN_POSITIONS exceeds hard ceiling")
        for name, value, ceiling in (
            ("RISK_PER_TRADE_PERCENT", self.risk_per_trade_percent, self.HARD_MAX_RISK_PER_TRADE_PERCENT),
            ("DAILY_LOSS_LIMIT_PERCENT", self.daily_loss_limit_percent, self.HARD_MAX_DAILY_LOSS_PERCENT),
            ("WEEKLY_LOSS_LIMIT_PERCENT", self.weekly_loss_limit_percent, self.HARD_MAX_WEEKLY_LOSS_PERCENT),
            ("MAX_EXPOSURE_PERCENT", self.max_exposure_percent, self.HARD_MAX_EXPOSURE_PERCENT),
        ):
            if value <= 0 or value > ceiling:
                raise ValueError(f"{name} must be > 0 and <= {ceiling}")
        if self.max_futures_leverage > 1:
            raise ValueError("MAX_FUTURES_LEVERAGE must be 1 in this release")
        if self.withdrawals_enabled:
            raise ValueError("WITHDRAWALS_ENABLED must remain false")
        if self.environment == "production":
            if not self.santo_service_token:
                raise ValueError("SANTO_SERVICE_TOKEN is required in production")
            if not self.allowed_origins:
                raise ValueError("ALLOWED_ORIGINS is required in production")
            if not (self.jwt_public_key or self.jwt_jwks_url):
                raise ValueError("JWT_PUBLIC_KEY or JWT_JWKS_URL is required in production")
            if not self.exchange_credentials_encryption_key:
                raise ValueError("EXCHANGE_CREDENTIALS_ENCRYPTION_KEY is required in production")
            if not self.database_url.startswith(("postgresql", "postgres")):
                raise ValueError("PostgreSQL DATABASE_URL is required in production")
            if self.dev_jwt_secret:
                raise ValueError("DEV_JWT_SECRET must not be set in production")
        return self

    @property
    def cors_origins(self) -> list[str]:
        return [o.strip() for o in self.allowed_origins.split(",") if o.strip()]

    @property
    def live_trading_allowed(self) -> bool:
        return (
            self.trading_mode == "LIVE"
            and self.live_trading_enabled
            and self.explicit_live_authorization
            and not self.withdrawals_enabled
        )

    @property
    def futures_trading_allowed(self) -> bool:
        return self.futures_enabled and self.live_trading_allowed and self.max_futures_leverage == 1


@lru_cache
def get_settings() -> Settings:
    return Settings()  # type: ignore[arg-type]


settings = get_settings()

DEFAULT_WATCHLIST = ["BTCUSDT", "ETHUSDT", "BNBUSDT", "SOLUSDT", "XRPUSDT"]
VALID_STATES = [
    "OFFLINE", "CONNECTING", "ONLINE", "ANALYSING", "SIGNAL_GENERATED",
    "RISK_VALIDATION", "EXECUTING", "POSITION_MONITORING", "PAUSED",
    "EMERGENCY_STOP", "ERROR",
]
VALID_TRANSITIONS: dict[str, set[str]] = {
    "OFFLINE": {"CONNECTING"},
    "CONNECTING": {"ONLINE", "ERROR", "OFFLINE"},
    "ONLINE": {"ANALYSING", "PAUSED", "EMERGENCY_STOP", "OFFLINE", "ERROR"},
    "ANALYSING": {"SIGNAL_GENERATED", "ONLINE", "ERROR", "EMERGENCY_STOP"},
    "SIGNAL_GENERATED": {"RISK_VALIDATION", "ONLINE", "EMERGENCY_STOP", "ERROR"},
    "RISK_VALIDATION": {"EXECUTING", "ONLINE", "EMERGENCY_STOP", "ERROR"},
    "EXECUTING": {"POSITION_MONITORING", "ONLINE", "EMERGENCY_STOP", "ERROR"},
    "POSITION_MONITORING": {"ONLINE", "ANALYSING", "EMERGENCY_STOP", "ERROR"},
    "PAUSED": {"ONLINE", "OFFLINE", "EMERGENCY_STOP"},
    "EMERGENCY_STOP": {"PAUSED", "OFFLINE"},
    "ERROR": {"OFFLINE", "CONNECTING", "PAUSED"},
}
