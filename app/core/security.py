"""Service-to-service and end-user identity verification, credential encryption."""
from __future__ import annotations

import hashlib
import hmac
import threading
from dataclasses import dataclass
from datetime import datetime, timezone

import jwt
from cryptography.fernet import Fernet, InvalidToken

from app.config import Settings
from app.core.exceptions import AuthenticationError, NotConfiguredError

_jwks_client: jwt.PyJWKClient | None = None
_jwks_lock = threading.Lock()


@dataclass(frozen=True)
class AuthContext:
    user_id: str | None
    role: str
    source: str  # USER_JWT | SERVICE_ASSERTION | SERVICE
    email: str | None = None


def verify_service_token(provided: str | None, expected: str) -> bool:
    if not provided or not expected:
        return False
    return hmac.compare_digest(provided.encode(), expected.encode())


def verify_service_assertion(assertion: str, settings: Settings) -> AuthContext:
    """Base44 backend functions sign a short-lived assertion after verifying the end user.

    Raw user ids in headers/bodies are never trusted; only this signed assertion is.
    """
    try:
        claims = jwt.decode(
            assertion,
            settings.santo_service_token,
            algorithms=["HS256"],
            audience=settings.identity_assertion_audience,
            options={"require": ["sub", "exp", "aud"]},
        )
    except jwt.PyJWTError as exc:
        raise AuthenticationError("Invalid or expired identity assertion") from exc
    user_id = claims.get("sub")
    if not isinstance(user_id, str) or not user_id:
        raise AuthenticationError("Identity assertion has no subject")
    role = str(claims.get("role", "USER")).upper()
    return AuthContext(user_id=user_id, role=role, source="SERVICE_ASSERTION",
                       email=claims.get("email"))


def verify_user_token(token: str, settings: Settings) -> AuthContext:
    """Verify a Base44-issued identity token using configured public key/JWKS."""
    options = {"require": ["exp"]}
    kwargs: dict = {"options": options}
    if settings.jwt_audience:
        kwargs["audience"] = settings.jwt_audience
    if settings.jwt_issuer:
        kwargs["issuer"] = settings.jwt_issuer

    try:
        if settings.environment != "production" and settings.dev_jwt_secret and not (
            settings.jwt_public_key or settings.jwt_jwks_url
        ):
            claims = jwt.decode(token, settings.dev_jwt_secret, algorithms=["HS256"], **kwargs)
        elif settings.jwt_public_key:
            claims = jwt.decode(token, settings.jwt_public_key,
                                algorithms=[settings.jwt_algorithm], **kwargs)
        elif settings.jwt_jwks_url:
            global _jwks_client
            with _jwks_lock:
                if _jwks_client is None:
                    _jwks_client = jwt.PyJWKClient(settings.jwt_jwks_url, cache_jwk_set=True)
            signing_key = _jwks_client.get_signing_key_from_jwt(token)
            claims = jwt.decode(token, signing_key.key,
                                algorithms=[settings.jwt_algorithm], **kwargs)
        else:
            raise NotConfiguredError(
                "User identity verification is not configured (JWT_PUBLIC_KEY/JWT_JWKS_URL)"
            )
    except jwt.PyJWTError as exc:
        raise AuthenticationError("Invalid or expired identity token") from exc

    user_id = claims.get("sub") or claims.get("user_id")
    if not isinstance(user_id, str) or not user_id:
        raise AuthenticationError("Identity token has no subject")
    role = str(claims.get("role", "USER")).upper()
    return AuthContext(user_id=user_id, role=role, source="USER_JWT", email=claims.get("email"))


def credential_fingerprint(secret: str) -> str:
    """Non-reversible fingerprint used only for status reporting."""
    return hashlib.sha256(secret.encode()).hexdigest()[:12]


class CredentialCipher:
    """Fernet authenticated encryption for exchange API secrets at rest."""

    def __init__(self, key: str):
        if not key:
            raise NotConfiguredError("EXCHANGE_CREDENTIALS_ENCRYPTION_KEY is not configured")
        try:
            self._fernet = Fernet(key.encode())
        except Exception as exc:
            raise NotConfiguredError("Invalid EXCHANGE_CREDENTIALS_ENCRYPTION_KEY") from exc

    def encrypt(self, plaintext: str) -> str:
        return self._fernet.encrypt(plaintext.encode()).decode()

    def decrypt(self, ciphertext: str) -> str:
        try:
            return self._fernet.decrypt(ciphertext.encode()).decode()
        except InvalidToken as exc:
            raise AuthenticationError("Stored exchange credential could not be decrypted") from exc


def generate_encryption_key() -> str:
    return Fernet.generate_key().decode()


def utcnow() -> datetime:
    return datetime.now(timezone.utc)
