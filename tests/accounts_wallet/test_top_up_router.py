from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from unittest.mock import MagicMock
from uuid import UUID

from fastapi.testclient import TestClient

from app.main import app
from app.modules.accounts_wallet.api.router import get_top_up_service
from app.shared.database import get_db
from app.shared.ports.top_up_port import TopUpResult, TopUpStatus
from app.shared.security.jwt import create_access_token

client = TestClient(app)

USER_ID = "12345678-1234-5678-1234-567812345678"
WALLET_ID = "87654321-4321-8765-4321-876543218765"


def create_authenticated_user():
    return SimpleNamespace(
        id=USER_ID,
        role="CUSTOMER",
        status="ACTIVE",
        wallet=SimpleNamespace(id=WALLET_ID),
    )


def authenticate_user(monkeypatch):
    user = create_authenticated_user()

    db = MagicMock()
    db.query.return_value.filter.return_value.first.return_value = user

    token = create_access_token({"sub": USER_ID})

    monkeypatch.setitem(
        app.dependency_overrides,
        get_db,
        lambda: db,
    )

    return user, token, db


def test_top_up_returns_success(monkeypatch):
    user, token, _ = authenticate_user(monkeypatch)

    service = MagicMock()
    service.top_up.return_value = TopUpResult(
        status=TopUpStatus.SUCCESS,
    )

    monkeypatch.setitem(
        app.dependency_overrides,
        get_top_up_service,
        lambda: service,
    )

    response = client.post(
        "/api/v1/wallet/top-up",
        json={
            "amount": "500.00",
            "method": "CARD",
        },
        headers={"Authorization": f"Bearer {token}"},
    )

    assert response.status_code == 200
    assert response.json() == {
        "status": "SUCCESS",
        "reason": None,
    }

    service.top_up.assert_called_once()

    call_kwargs = service.top_up.call_args.kwargs

    assert call_kwargs["wallet_id"] == UUID(WALLET_ID)
    assert call_kwargs["amount"] == 500
    assert call_kwargs["method"].value == "CARD"
    assert call_kwargs["actor"].actor_id == user.id
    assert call_kwargs["actor"].actor_role == user.role


def test_top_up_returns_failed_when_provider_fails(monkeypatch):
    _, token, _ = authenticate_user(monkeypatch)

    service = MagicMock()
    service.top_up.return_value = TopUpResult(
        status=TopUpStatus.FAILED,
        reason="Simulated top-up payment failed.",
    )

    monkeypatch.setitem(
        app.dependency_overrides,
        get_top_up_service,
        lambda: service,
    )

    response = client.post(
        "/api/v1/wallet/top-up",
        json={
            "amount": "500.00",
            "method": "CARD",
        },
        headers={"Authorization": f"Bearer {token}"},
    )

    assert response.status_code == 200
    assert response.json() == {
        "status": "FAILED",
        "reason": "Simulated top-up payment failed.",
    }


def test_top_up_requires_authentication(monkeypatch):
    db = MagicMock()

    monkeypatch.setitem(
        app.dependency_overrides,
        get_db,
        lambda: db,
    )

    response = client.post(
        "/api/v1/wallet/top-up",
        json={
            "amount": "500.00",
            "method": "CARD",
        },
    )

    assert response.status_code == 401
    assert response.json() == {
        "detail": "Authentication required."
    }


def test_top_up_rejects_invalid_amount(monkeypatch):
    _, token, _ = authenticate_user(monkeypatch)

    service = MagicMock()

    monkeypatch.setitem(
        app.dependency_overrides,
        get_top_up_service,
        lambda: service,
    )

    response = client.post(
        "/api/v1/wallet/top-up",
        json={
            "amount": "0",
            "method": "CARD",
        },
        headers={"Authorization": f"Bearer {token}"},
    )

    assert response.status_code == 422
    service.top_up.assert_not_called()


def test_top_up_rejects_invalid_method(monkeypatch):
    _, token, _ = authenticate_user(monkeypatch)

    service = MagicMock()

    monkeypatch.setitem(
        app.dependency_overrides,
        get_top_up_service,
        lambda: service,
    )

    response = client.post(
        "/api/v1/wallet/top-up",
        json={
            "amount": "500.00",
            "method": "BITCOIN",
        },
        headers={"Authorization": f"Bearer {token}"},
    )

    assert response.status_code == 422
    service.top_up.assert_not_called()


def test_top_up_returns_404_when_user_has_no_wallet(monkeypatch):
    user, token, _ = authenticate_user(monkeypatch)
    user.wallet = None

    service = MagicMock()

    monkeypatch.setitem(
        app.dependency_overrides,
        get_top_up_service,
        lambda: service,
    )

    response = client.post(
        "/api/v1/wallet/top-up",
        json={
            "amount": "500.00",
            "method": "CARD",
        },
        headers={"Authorization": f"Bearer {token}"},
    )

    assert response.status_code == 404
    assert response.json() == {"detail": "Wallet not found."}
    service.top_up.assert_not_called()


def test_top_up_rejects_invalid_token(monkeypatch):
    db = MagicMock()

    monkeypatch.setitem(
        app.dependency_overrides,
        get_db,
        lambda: db,
    )

    response = client.post(
        "/api/v1/wallet/top-up",
        json={
            "amount": "500.00",
            "method": "CARD",
        },
        headers={
            "Authorization": "Bearer invalid.token.value",
        },
    )

    assert response.status_code == 401
    assert response.json() == {
        "detail": "Invalid or expired token."
    }


def test_top_up_rejects_inactive_account_token(monkeypatch):
    user, token, _db = authenticate_user(monkeypatch)
    user.status = "INACTIVE"

    service = MagicMock()

    monkeypatch.setitem(
        app.dependency_overrides,
        get_top_up_service,
        lambda: service,
    )

    response = client.post(
        "/api/v1/wallet/top-up",
        json={
            "amount": "500.00",
            "method": "CARD",
        },
        headers={"Authorization": f"Bearer {token}"},
    )

    assert response.status_code == 403
    assert response.json() == {
        "detail": "Account is not active."
    }

    service.top_up.assert_not_called()


def test_top_up_rejects_unauthorized_role(monkeypatch):
    user, token, _ = authenticate_user(monkeypatch)
    user.role = "SUPPORT"

    service = MagicMock()

    monkeypatch.setitem(
        app.dependency_overrides,
        get_top_up_service,
        lambda: service,
    )

    response = client.post(
        "/api/v1/wallet/top-up",
        json={
            "amount": "500.00",
            "method": "CARD",
        },
        headers={"Authorization": f"Bearer {token}"},
    )

    assert response.status_code == 403
    assert response.json() == {
        "detail": "You do not have permission to perform this action."
    }

    service.top_up.assert_not_called()


def test_top_up_rejects_support_blocked_account(monkeypatch):
    user, token, _ = authenticate_user(monkeypatch)
    user.status = "BLOCKED"
    user.blocked_until = None

    service = MagicMock()

    monkeypatch.setitem(
        app.dependency_overrides,
        get_top_up_service,
        lambda: service,
    )

    response = client.post(
        "/api/v1/wallet/top-up",
        json={
            "amount": "500.00",
            "method": "CARD",
        },
        headers={"Authorization": f"Bearer {token}"},
    )

    assert response.status_code == 403
    assert response.json() == {
        "detail": "Top-up is not allowed for accounts blocked by Support."
    }

    service.top_up.assert_not_called()


def test_top_up_is_allowed_for_velocity_blocked_account(monkeypatch):
    user, token, _ = authenticate_user(monkeypatch)
    user.status = "BLOCKED"
    user.blocked_until = datetime.now(UTC) + timedelta(minutes=30)

    service = MagicMock()
    service.top_up.return_value = TopUpResult(
        status=TopUpStatus.SUCCESS,
    )

    monkeypatch.setitem(
        app.dependency_overrides,
        get_top_up_service,
        lambda: service,
    )

    response = client.post(
        "/api/v1/wallet/top-up",
        json={
            "amount": "500.00",
            "method": "CARD",
        },
        headers={"Authorization": f"Bearer {token}"},
    )

    assert response.status_code == 200
    assert response.json() == {
        "status": "SUCCESS",
        "reason": None,
    }

    service.top_up.assert_called_once()