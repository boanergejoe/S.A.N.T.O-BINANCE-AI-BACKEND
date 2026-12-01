"""Identity verification endpoints for Base44 integration debugging."""
from __future__ import annotations

from fastapi import APIRouter

from app.api.router import ok
from app.dependencies import AuthDep, CurrentUser
from app.database.schemas import UserOut

router = APIRouter(prefix="/auth", tags=["authentication"])


@router.get("/me", response_model=UserOut)
async def me(user: CurrentUser) -> UserOut:
    return UserOut.model_validate(user)


@router.post("/verify")
async def verify(auth: AuthDep, user: CurrentUser) -> dict:
    return ok({"authenticated": True, "identity_source": auth.source,
               "role": auth.role, "user": UserOut.model_validate(user).model_dump(mode="json")})
