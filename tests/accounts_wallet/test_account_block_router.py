from types import SimpleNamespace
from unittest.mock import MagicMock
from uuid import uuid4

from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.modules.accounts_wallet.api import router as router_module
from app.modules.accounts_wallet.api.router import support_router
from app.shared.database import get_db
from app.shared.security.dependencies import get_current_user

TARGET_USER_ID = uuid4()
SUPPORT_ID = str(uuid4())

BLOCK_ENDPOINT = f"/api/v1/support/users/{TARGET_USER_ID}/block"
UNBLOCK_ENDPOINT = f"/api/v1/support/users/{TARGET_USER_ID}/unblock"


def create_app():
    application = FastAPI()
    application.include_router(support_router)
    application.dependency_overrides[get_db] = lambda: MagicMock()
    return application


def authenticate_user(application, role="SUPPORT"):
    application.dependency_overrides[get_current_user] = (
        lambda: SimpleNamespace(
            id=SUPPORT_ID,
            role=role,
        )
    )


def test_block_account_requires_authentication():
    application = create_app()

    response = TestClient(application).post(
        BLOCK_ENDPOINT,
        json={"reason": "Suspicious activity"},
    )

    assert response.status_code == 401


def test_non_support_cannot_block_account():
    application = create_app()
    authenticate_user(application, role="CUSTOMER")

    response = TestClient(application).post(
        BLOCK_ENDPOINT,
        json={"reason": "Suspicious activity"},
    )

    assert response.status_code == 403


def test_support_can_block_account(monkeypatch):
    application = create_app()
    authenticate_user(application)

    service = MagicMock()
    service.block_account.return_value = SimpleNamespace(
        id=TARGET_USER_ID,
        status="BLOCKED",
    )

    monkeypatch.setattr(
        router_module,
        "get_account_block_service",
        lambda db: service,
    )

    response = TestClient(application).post(
        BLOCK_ENDPOINT,
        json={"reason": "Suspicious activity"},
    )

    assert response.status_code == 200
    assert response.json() == {
        "user_id": str(TARGET_USER_ID),
        "status": "BLOCKED",
    }

    service.block_account.assert_called_once()

    call_data = service.block_account.call_args.kwargs

    assert call_data["user_id"] == TARGET_USER_ID
    assert call_data["actor"].actor_id == SUPPORT_ID
    assert call_data["actor"].actor_role == "SUPPORT"
    assert call_data["reason"] == "Suspicious activity"


def test_unblock_account_requires_authentication():
    application = create_app()

    response = TestClient(application).post(
        UNBLOCK_ENDPOINT,
        json={"reason": "Issue resolved"},
    )

    assert response.status_code == 401


def test_non_support_cannot_unblock_account():
    application = create_app()
    authenticate_user(application, role="CUSTOMER")

    response = TestClient(application).post(
        UNBLOCK_ENDPOINT,
        json={"reason": "Issue resolved"},
    )

    assert response.status_code == 403


def test_support_can_unblock_account(monkeypatch):
    application = create_app()
    authenticate_user(application)

    service = MagicMock()
    service.unblock_account.return_value = SimpleNamespace(
        id=TARGET_USER_ID,
        status="ACTIVE",
    )

    monkeypatch.setattr(
        router_module,
        "get_account_block_service",
        lambda db: service,
    )

    response = TestClient(application).post(
        UNBLOCK_ENDPOINT,
        json={"reason": "Issue resolved"},
    )

    assert response.status_code == 200
    assert response.json() == {
        "user_id": str(TARGET_USER_ID),
        "status": "ACTIVE",
    }

    service.unblock_account.assert_called_once()

    call_data = service.unblock_account.call_args.kwargs

    assert call_data["user_id"] == TARGET_USER_ID
    assert call_data["actor"].actor_id == SUPPORT_ID
    assert call_data["actor"].actor_role == "SUPPORT"
    assert call_data["reason"] == "Issue resolved"