from fastapi import APIRouter, Depends, Request

from app.commands.users.refresh_email_verification_command import (
    RefreshEmailVerificationCommand,
)
from app.db import DbSession
from app.routers.utils.dependencies import get_current_user
from app.schemas.user import UserResponse

router = APIRouter(tags=["UserInfo"])


# NOTE: Do NOT use RBAC dependencies here, as that will create a circular dependency with
# the authorization service Custos. This endpoint must always avoid any RBAC dependency!
@router.get("/userinfo", response_model=UserResponse, operation_id="get_userinfo")
def get_current_user_info(
    request: Request,
    db: DbSession,
    current_user=Depends(get_current_user),
):
    """
    Get information about the currently authenticated user.

    Returns the user profile information for the authenticated user making the request.
    While their email is unverified, each call asks the identity provider again.
    """
    return RefreshEmailVerificationCommand(db).execute(
        current_user,
        token=request.headers.get("Authorization", "").removeprefix("Bearer "),
        payload=getattr(request.state, "jwt_payload", {}),
    )
