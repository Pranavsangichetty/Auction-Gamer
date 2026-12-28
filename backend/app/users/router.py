"""User profile endpoints under /api/v1/users."""

from fastapi import APIRouter

from app.auth.dependencies import CurrentPrincipal
from app.auth.schemas import UserOut

router = APIRouter(prefix="/users", tags=["users"])


@router.get("/me", response_model=UserOut)
def read_me(principal: CurrentPrincipal) -> UserOut:
    return UserOut.model_validate(principal.user)
