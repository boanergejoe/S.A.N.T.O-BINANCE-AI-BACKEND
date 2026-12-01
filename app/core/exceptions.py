"""Consistent application errors and JSON error envelope."""
from __future__ import annotations


class SantoError(Exception):
    status_code = 400
    code = "BAD_REQUEST"

    def __init__(self, message: str, *, code: str | None = None, status_code: int | None = None,
                 details: dict | None = None):
        super().__init__(message)
        self.message = message
        if code is not None:
            self.code = code
        if status_code is not None:
            self.status_code = status_code
        self.details = details or {}

    def as_dict(self) -> dict:
        return {
            "status": "error",
            "error": {"code": self.code, "message": self.message, "details": self.details},
        }


class AuthenticationError(SantoError):
    status_code = 401
    code = "UNAUTHENTICATED"


class AuthorizationError(SantoError):
    status_code = 403
    code = "FORBIDDEN"


class NotFoundError(SantoError):
    status_code = 404
    code = "NOT_FOUND"


class ConflictError(SantoError):
    status_code = 409
    code = "CONFLICT"


class ValidationError(SantoError):
    status_code = 422
    code = "VALIDATION_ERROR"


class NotConfiguredError(SantoError):
    status_code = 503
    code = "NOT_CONFIGURED"


class DataUnavailableError(SantoError):
    status_code = 503
    code = "DATA_UNAVAILABLE"


class ExchangeError(SantoError):
    status_code = 502
    code = "EXCHANGE_ERROR"


class RiskRejectedError(SantoError):
    status_code = 403
    code = "RISK_REJECTED"


class EmergencyStopError(SantoError):
    status_code = 409
    code = "EMERGENCY_STOP_ACTIVE"


class RateLimitError(SantoError):
    status_code = 429
    code = "RATE_LIMITED"
