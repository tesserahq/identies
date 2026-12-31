"""A profile photo must be a file in the person's own Vaulta space.

User responses carry a signed link to the photo that works without login. Accepting any
asset ID would therefore let someone set a file they may not read as their photo and get
a working link to it.
"""

from uuid import UUID

import requests
from fastapi import HTTPException, status

from app.config import get_settings

_TIMEOUT_SECONDS = 5
_CREDENTIAL_HEADERS = ("Authorization", "X-API-Key")


def check_own_photo(asset_id: str, user_id: UUID, request_headers) -> str:
    """Return the asset ID to store, or raise 400 (not usable) or 503 (can't check).

    Vaulta is asked as the caller, so it also applies its own access rules. The file must
    be in the caller's personal space (the Vaulta project whose ID is their user ID) and
    be a shareable image, since other people see the photo.
    """
    not_usable = HTTPException(
        status_code=status.HTTP_400_BAD_REQUEST,
        detail="The photo must be a shareable image in your own space",
    )
    # Parsed before it goes in a URL.
    try:
        asset_uuid = UUID(asset_id)
    except ValueError:
        raise not_usable

    unavailable = HTTPException(
        status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
        detail="The photo can't be checked right now. Try again later",
    )
    credentials = {
        name: request_headers[name]
        for name in _CREDENTIAL_HEADERS
        if name in request_headers
    }
    try:
        response = requests.get(
            f"{get_settings().vaulta_api_url.rstrip('/')}/assets/{asset_uuid}",
            headers=credentials,
            timeout=_TIMEOUT_SECONDS,
            allow_redirects=False,
        )
        if response.status_code == status.HTTP_404_NOT_FOUND:
            raise not_usable
        if response.status_code != status.HTTP_200_OK:
            raise unavailable
        asset = response.json()
    except requests.exceptions.RequestException as error:
        raise unavailable from error

    if (
        asset.get("project_id") != str(user_id)
        or asset.get("classification") != "shareable"
        or not str(asset.get("mime_type")).startswith("image/")
    ):
        raise not_usable
    return str(asset_uuid)
