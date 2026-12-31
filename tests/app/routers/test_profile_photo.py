"""PUT /me only accepts a photo from the caller's own Vaulta space."""

from unittest.mock import Mock, patch
from uuid import uuid4

import pytest
import requests

PHOTO = str(uuid4())


@pytest.fixture
def vaulta():
    with patch("app.utils.profile_photo.requests.get") as get:
        yield get


def _asset(owner, **changes):
    body = {
        "id": PHOTO,
        "project_id": str(owner),
        "classification": "shareable",
        "mime_type": "image/png",
        **changes,
    }
    return Mock(status_code=200, json=Mock(return_value=body))


def test_a_photo_from_the_callers_space_is_saved(client, setup_user, vaulta):
    vaulta.return_value = _asset(setup_user.id)

    response = client.put("/me", json={"avatar_asset_id": PHOTO})

    assert response.status_code == 200
    assert response.json()["avatar_asset_id"] == PHOTO
    assert vaulta.call_args.args[0].endswith(f"/assets/{PHOTO}")
    assert vaulta.call_args.kwargs["headers"] == {"Authorization": "Bearer mock_token"}


@pytest.mark.parametrize(
    "changes",
    [
        {"project_id": str(uuid4())},
        {"project_id": None},
        {"classification": "private"},
        {"classification": None},
        {"mime_type": "application/pdf"},
    ],
)
def test_any_other_file_is_refused(client, db, setup_user, vaulta, changes):
    vaulta.return_value = _asset(setup_user.id, **changes)

    response = client.put(
        "/me", json={"avatar_asset_id": PHOTO, "first_name": "Changed"}
    )

    assert response.status_code == 400
    db.refresh(setup_user)
    assert setup_user.avatar_asset_id is None
    assert setup_user.first_name != "Changed"


def test_a_file_the_caller_cannot_read_is_refused(client, vaulta):
    vaulta.return_value = Mock(status_code=404)
    assert client.put("/me", json={"avatar_asset_id": PHOTO}).status_code == 400


def test_an_older_vaulta_that_does_not_say_who_owns_it_is_refused(client, vaulta):
    vaulta.return_value = Mock(
        status_code=200, json=Mock(return_value={"mime_type": "image/png"})
    )
    assert client.put("/me", json={"avatar_asset_id": PHOTO}).status_code == 400


def test_an_invalid_id_never_reaches_vaulta(client, vaulta):
    response = client.put("/me", json={"avatar_asset_id": "../clients"})
    assert response.status_code == 400
    vaulta.assert_not_called()


@pytest.mark.parametrize(
    "outcome", [requests.exceptions.ConnectionError(), Mock(status_code=503)]
)
def test_nothing_is_saved_when_vaulta_cannot_answer(
    client, db, setup_user, vaulta, outcome
):
    vaulta.side_effect = [outcome]
    assert client.put("/me", json={"avatar_asset_id": PHOTO}).status_code == 503
    db.refresh(setup_user)
    assert setup_user.avatar_asset_id is None


def test_an_unchanged_or_removed_photo_is_not_checked(client, db, setup_user, vaulta):
    setup_user.avatar_asset_id = "older-photo"
    db.commit()

    same = client.put("/me", json={"avatar_asset_id": "older-photo"})
    removed = client.put("/me", json={"avatar_asset_id": None})

    assert same.status_code == removed.status_code == 200
    assert removed.json()["avatar_asset_id"] is None
    vaulta.assert_not_called()
