
from datetime import timedelta
from unittest.mock import MagicMock

import jwt
import pytest
from fastapi import HTTPException
from fastapi.security import HTTPAuthorizationCredentials

from app.shared.security.dependencies import get_current_user
from app.shared.security.jwt import (
    JWT_ALGORITHM,
    create_access_token,
    decode_access_token,
)


def test_create_access_token_and_decode_successfully():
    token = create_access_token({"sub": "user-123"})

    payload = decode_access_token(token)

    assert payload["sub"] == "user-123"
    assert "iat" in payload
    assert "exp" in payload


def test_decode_rejects_expired_token():
    token = create_access_token(
        {"sub": "user-123"},
        expires_delta=timedelta(seconds=-1),
    )

    with pytest.raises(jwt.ExpiredSignatureError):
        decode_access_token(token)


def test_decode_rejects_invalid_signature():
    token = jwt.encode(
        {"sub": "user-123"},
        "wrong-secret-key-that-is-at-least-32-bytes",
        algorithm=JWT_ALGORITHM,
    )

    with pytest.raises(jwt.InvalidSignatureError):
        decode_access_token(token)


def test_get_current_user_rejects_token_without_subject():
    token = create_access_token({"role": "CUSTOMER"})

    credentials = HTTPAuthorizationCredentials(
        scheme="Bearer",
        credentials=token,
    )

    with pytest.raises(HTTPException) as exc_info:
        get_current_user(
            credentials=credentials,
            db=MagicMock(),
        )

    assert exc_info.value.status_code == 401
    assert exc_info.value.detail == "Invalid token payload."
