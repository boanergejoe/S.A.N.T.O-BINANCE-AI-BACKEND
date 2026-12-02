"""Role-based authorization helpers."""
from __future__ import annotations

from app.core.exceptions import AuthorizationError

ROLE_LEVEL = {"USER": 0, "TRADER": 1, "ANALYST": 1, "OPERATOR": 2, "ADMIN": 3}


def require_role(role: str, *allowed: str) -> None:
    # ``allowed`` lists every acceptable role. Passing when the caller meets
    # the lowest accepted level means OPERATOR satisfies ("OPERATOR", "ADMIN"),
    # while ADMIN-only checks still require level 3.
    required = min((ROLE_LEVEL[r] for r in allowed), default=0)
    if ROLE_LEVEL.get(role, -1) < required:
        raise AuthorizationError("Insufficient role for this operation")
