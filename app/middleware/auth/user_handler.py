from app.config import get_settings
from app.middleware.auth.exceptions import (
    AuthUpstreamException,
    UnauthorizedException,
    InviteOnlyAccessException,
)
from app.repositories.user_repository import UserRepository
from app.repositories.access_rule_repository import AccessRuleRepository
from app.commands.users.onboard_user_command import OnboardUserCommand
from app.schemas.user import User, UserOnboard
import requests
from datetime import datetime
from app.db import session_scope


class UserHandler:
    """Handles user resolution from a validated JWT payload."""

    def __init__(self):
        self.config = get_settings()
        if self.config.oidc_domain is None:
            raise ValueError("oidc domain is not set in the configuration.")

    def resolve_user(self, token: str, payload: dict):
        """Resolve the local user from a validated JWT payload.

        - If the user exists locally, return it.
        - If the user does not exist:
          - For service accounts, onboard without calling userinfo.
          - For normal users, fetch userinfo and onboard.
        """
        user_id = payload["sub"]

        user = None
        with session_scope() as db:
            user_service = UserRepository(db)
            user = user_service.get_user_by_id_or_external_id(user_id)
            if user:
                return User.model_validate(user)

        # Check if this is a service account (Auth0 M2M tokens include a custom claim)
        account_type = payload.get(self.config.service_account_account_type_claim)
        is_service_account = (
            isinstance(account_type, str)
            and account_type.lower() == self.config.service_account_account_type_value
        )

        if is_service_account:
            return self.handle_service_account_onboarding(payload)

        userinfo = self.fetch_user_info_from_oidc(token)
        return self.handle_user_onboarding(payload, userinfo)

    def fetch_user_info_from_oidc(self, access_token: str) -> dict:
        """Fetch user information from the oidc userinfo endpoint."""
        userinfo_url = f"https://{self.config.oidc_domain}/userinfo"
        headers = {"Authorization": f"Bearer {access_token}"}
        try:
            response = requests.get(
                userinfo_url, headers=headers, timeout=self.config.oidc_userinfo_timeout
            )
        except requests.exceptions.RequestException as error:
            raise AuthUpstreamException(
                f"Failed to fetch user info from oidc. err: {error}"
            )

        if response.status_code != 200:
            # 4xx means the IDP rejected this token; 5xx means the IDP is broken.
            exception_class = (
                AuthUpstreamException
                if response.status_code >= 500
                else UnauthorizedException
            )
            raise exception_class(
                f"Failed to fetch user info from oidc. "
                f"Status code: {response.status_code}, Response: {response.text}"
            )

        return response.json()

    def handle_user_onboarding(self, payload: dict, userinfo: dict):
        """Onboard the user locally using the userinfo data."""
        email = userinfo.get("email")
        name = userinfo.get("name", "Unkown Unkown").split(" ")
        first_name = name[0]
        last_name = name[1] if len(name) > 1 else ""

        if self.config.invite_only_access:
            with session_scope() as db:
                access_rule_repository = AccessRuleRepository(db)
                if email and isinstance(email, str):
                    access_rule = access_rule_repository.evaluate_email_access(email)
                    if not access_rule:
                        raise InviteOnlyAccessException(
                            email=email, first_name=first_name, last_name=last_name
                        )
                else:
                    raise InviteOnlyAccessException(
                        first_name=first_name, last_name=last_name
                    )

        user_id = payload["sub"]
        avatar_url = userinfo.get("picture")

        # Extract identity information from JWT payload
        provider = None
        if "identies" in payload and payload["identies"]:
            # Get the first identity (users typically have just one)
            identity = payload["identies"][0]
            provider = identity.get("provider")

        # Trust the identity provider's answer: not every provider confirms that
        # the person owns the email address it passes along.
        verified = userinfo.get("email_verified") is True

        # Onboard the user locally
        with session_scope() as db:
            onboard_command = OnboardUserCommand(db)
            user = onboard_command.execute(
                UserOnboard(
                    external_id=user_id,
                    email=email,
                    first_name=first_name,
                    last_name=last_name,
                    avatar_url=avatar_url,
                    provider=provider,
                    verified=verified,
                    verified_at=datetime.now() if verified else None,
                )
            )
            return User.model_validate(user)

    def handle_service_account_onboarding(self, payload: dict):
        """Onboard a service account with generic values."""
        user_id = payload["sub"]

        # Authorized party (the party to which this token was issued)
        azp = payload["azp"]

        email = azp + "@" + self.config.oidc_domain

        # Onboard the service account with generic values
        with session_scope() as db:
            onboard_command = OnboardUserCommand(db)
            user = onboard_command.execute(
                UserOnboard(
                    external_id=user_id,
                    email=email,  # Service accounts don't have emails
                    first_name="System",
                    last_name="Account",
                    avatar_url=None,  # No avatar for service accounts
                    provider=None,
                    verified=True,
                    verified_at=datetime.now(),
                    service_account=True,  # Mark as service account
                )
            )
            return User.model_validate(user)
