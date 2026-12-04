from fastapi import APIRouter

from app.auth import CurrentUser
from app.schemas import MeOut

router = APIRouter(prefix="/me", tags=["auth"])


@router.get("")
def me(user: CurrentUser) -> MeOut:
    """The signed-in caller, from their verified token. 401 without one."""
    return MeOut(sub=user.sub, role=user.role)
