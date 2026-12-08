from fastapi import APIRouter
from sqlalchemy import select

from ..auth import DB, CurrentUser
from ..config import get_settings
from ..models import SharedZone
from ..schemas import UserOut

router = APIRouter()


@router.get("/api/me", response_model=UserOut)
def read_me(user: CurrentUser, db: DB):
    can_add = user.is_admin or any(user.can_use(z) for z in db.scalars(select(SharedZone)))
    public = get_settings().public_url.rstrip("/")
    return UserOut(
        sub=user.sub,
        name=user.name,
        email=user.email,
        is_admin=user.is_admin,
        can_add_subzones=can_add,
        dyndns_url=f"{public}/nic/update" if public else "",
    )
