from types import SimpleNamespace
from unittest.mock import MagicMock
from uuid import uuid4

from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.modules.accounts_wallet.api import router as router_module
from app.modules.accounts_wallet.api.router import admin_router
from app.shared.database import get_db
from app.shared.security.dependencies import get_current_user

TARGET_USER_ID = uuid4()
ENDPOINT = f"/api/v1/admin/users/{TARGET_USER_ID}/verification/upgrade"


def create_app():
    application = FastAPI()
    application.include_router(admin_router)
    application.dependency_overrides[get_db] = lambda: MagicMock()
    return application


def test_verification_upgrade_requires_authentication():
    application = create_app()

    response = TestClient(application).post(
        ENDPOINT,
        json={"reason": "Documents approved"},
    )

    assert response.status_code == 401


def test_non_admin_cannot_upgrade_user():
    application = create_app()

    application.dependency_overrides[get_current_user] = (
        lambda: SimpleNamespace(
            id=str(uuid4()),
            role="SUPPORT",
        )
    )

    response = TestClient(application).post(
        ENDPOINT,
        json={"reason": "Documents approved"},
    )

    assert response.status_code == 403


def test_admin_can_upgrade_user(monkeypatch):
    application = create_app()
    admin_id = str(uuid4())

    application.dependency_overrides[get_current_user] = (
        lambda: SimpleNamespace(
            id=admin_id,
            role="ADMIN",
        )
    )

    service = MagicMock()
    service.upgrade_to_verified.return_value = SimpleNamespace(
        id=str(TARGET_USER_ID),
        verification_level="verified",
    )

    monkeypatch.setattr(
        router_module,
        "get_verification_service",
        lambda db: service,
    )

    response = TestClient(application).post(
        ENDPOINT,
        json={"reason": "Documents approved"},
    )

    assert response.status_code == 200
    assert response.json() == {
        "user_id": str(TARGET_USER_ID),
        "verification_level": "verified",
    }

    service.upgrade_to_verified.assert_called_once()

    call_data = service.upgrade_to_verified.call_args.kwargs

    assert call_data["user_id"] == TARGET_USER_ID
    assert call_data["actor"].actor_id == admin_id
    assert call_data["actor"].actor_role == "ADMIN"
    assert call_data["reason"] == "Documents approved"