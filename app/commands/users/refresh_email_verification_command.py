import logging
from datetime import datetime

from fastapi import HTTPException
from sqlalchemy.orm import Session

from app.commands.users.update_user_command import UpdateUserCommand
from app.config import get_settings
from app.middleware.auth.user_handler import UserHandler
from app.models.user import User
from app.repositories.user_repository import UserRepository
from app.schemas.user import UserUpdate


class RefreshEmailVerificationCommand:
    """Ask the identity provider again about a user saved with an unverified email.

    The flag is set when the user is created, so a person who confirms their email
    later would stay unverified without this.
    """

    def __init__(self, db: Session):
        self.db = db
        self.logger = logging.getLogger(__name__)

    def execute(self, user: User, token: str, payload: dict) -> User:
        """Return the user, now verified if the provider says so.

        Args:
            user: The signed-in user
            token: The token they signed in with
            payload: The token's validated claims
        """
        if user.verified or user.service_account:
            return user
        # Only the provider's own tokens work on its userinfo endpoint: an API key
        # or a token issued by Identies says nothing about the email.
        if payload.get("iss") != get_settings().oidc_issuer:
            return user

        try:
            userinfo = UserHandler().fetch_user_info_from_oidc(token)
        except HTTPException as error:
            # The user is signed in either way; they stay unverified for now.
            self.logger.warning("Email verification not refreshed: %s", error.detail)
            return user

        # The provider's answer is about its current address, which may not be the
        # one saved here.
        email = userinfo.get("email")
        same_email = (
            isinstance(email, str) and email.lower() == (user.email or "").lower()
        )
        if userinfo.get("email_verified") is not True or not same_email:
            return user

        stored = UserRepository(self.db).get_user(user.id)
        if stored is None:
            return user
        return UpdateUserCommand(self.db).execute(
            stored.id, UserUpdate(verified=True, verified_at=datetime.now())
        )
