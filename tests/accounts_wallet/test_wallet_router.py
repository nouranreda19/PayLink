from datetime import UTC, datetime
from decimal import Decimal
from types import SimpleNamespace
from unittest.mock import MagicMock
from uuid import UUID, uuid4

from fastapi.testclient import TestClient

from app.main import app
from app.modules.accounts_wallet.api.router import get_wallet_adapter
from app.shared.ports.wallet_port import WalletBalances, WalletNotFoundError
from app.shared.security.dependencies import get_current_user

client = TestClient(app)

WALLET_ID = "12345678-1234-5678-1234-567812345678"


def test_get_wallet_balance_returns_balances(monkeypatch):
    wallet_adapter = MagicMock()
    wallet_adapter.get_balances.return_value = WalletBalances(
        available=Decimal("1250.00"),
        held=Decimal("250.00"),
    )

    monkeypatch.setitem(
        app.dependency_overrides,
        get_wallet_adapter,
        lambda: wallet_adapter,
    )

    monkeypatch.setitem(
    app.dependency_overrides,
    get_current_user,
    lambda: SimpleNamespace(
        role="CUSTOMER",
        wallet=SimpleNamespace(id=WALLET_ID),
        ),
    )

    response = client.get(
        f"/api/v1/wallet/{WALLET_ID}/balance"
    )

    assert response.status_code == 200

    data = response.json()

    assert data["wallet_id"] == WALLET_ID
    assert Decimal(data["available_balance"]) == Decimal("1250.00")
    assert Decimal(data["held_balance"]) == Decimal("250.00")

    wallet_adapter.get_balances.assert_called_once()


def test_get_wallet_balance_returns_404_when_wallet_not_found(monkeypatch):
    wallet_adapter = MagicMock()
    wallet_adapter.get_balances.side_effect = WalletNotFoundError(
        "Wallet not found."
    )

    monkeypatch.setitem(
        app.dependency_overrides,
        get_wallet_adapter,
        lambda: wallet_adapter,
    )

    monkeypatch.setitem(
    app.dependency_overrides,
    get_current_user,
    lambda: SimpleNamespace(
        role="CUSTOMER",
        wallet=SimpleNamespace(id=WALLET_ID),
    ),
)

    response = client.get(
        f"/api/v1/wallet/{WALLET_ID}/balance"
    )

    assert response.status_code == 404
    assert response.json() == {"detail": "Wallet not found."}


def test_get_wallet_balance_rejects_invalid_uuid(monkeypatch):
    wallet_adapter = MagicMock()

    monkeypatch.setitem(
        app.dependency_overrides,
        get_wallet_adapter,
        lambda: wallet_adapter,
    )

    monkeypatch.setitem(
    app.dependency_overrides,
    get_current_user,
    lambda: SimpleNamespace(
        role="CUSTOMER",
        wallet=SimpleNamespace(id=WALLET_ID),
    ),
)

    response = client.get(
        "/api/v1/wallet/invalid-uuid/balance"
    )

    assert response.status_code == 422
    wallet_adapter.get_balances.assert_not_called()


def test_get_wallet_transaction_history_returns_only_authenticated_users_entries(
    monkeypatch,
):
    wallet_adapter = MagicMock()

    entry_id = uuid4()
    payment_id = uuid4()

    created_at = datetime(
        2026,
        12,
        10,
        12,
        30,
        tzinfo=UTC,
    )

    wallet_adapter.get_transaction_history.return_value = [
        SimpleNamespace(
            id=str(entry_id),
            entry_type="HOLD",
            available_delta=Decimal("-352.50"),
            held_delta=Decimal("352.50"),
            reason="Payment hold",
            created_at=created_at,
            payment_id=str(payment_id),
        )
    ]

    user = SimpleNamespace(
        wallet=SimpleNamespace(id=WALLET_ID)
    )

    monkeypatch.setitem(
        app.dependency_overrides,
        get_wallet_adapter,
        lambda: wallet_adapter,
    )

    monkeypatch.setitem(
        app.dependency_overrides,
        get_current_user,
        lambda: user,
    )

    response = client.get(
        "/api/v1/wallet/transactions?limit=20&offset=0"
    )

    assert response.status_code == 200

    data = response.json()

    assert data["wallet_id"] == WALLET_ID
    assert data["limit"] == 20
    assert data["offset"] == 0
    assert len(data["transactions"]) == 1

    transaction = data["transactions"][0]

    assert transaction["entry_id"] == str(entry_id)
    assert transaction["entry_type"] == "HOLD"

    assert Decimal(
        transaction["available_delta"]
    ) == Decimal("-352.50")

    assert Decimal(
        transaction["held_delta"]
    ) == Decimal("352.50")

    assert transaction["payment_id"] == str(payment_id)

    wallet_adapter.get_transaction_history.assert_called_once()

    assert (
        wallet_adapter.get_transaction_history.call_args.args[0]
        == UUID(WALLET_ID)
    )


def test_get_wallet_transaction_history_returns_404_when_user_has_no_wallet(
    monkeypatch,
):
    wallet_adapter = MagicMock()
    user = SimpleNamespace(wallet=None)

    monkeypatch.setitem(
        app.dependency_overrides,
        get_wallet_adapter,
        lambda: wallet_adapter,
    )

    monkeypatch.setitem(
        app.dependency_overrides,
        get_current_user,
        lambda: user,
    )

    response = client.get(
        "/api/v1/wallet/transactions"
    )

    assert response.status_code == 404

    assert response.json() == {
        "detail": "Wallet not found."
    }

    wallet_adapter.get_transaction_history.assert_not_called()


def test_get_wallet_transaction_history_validates_pagination(
    monkeypatch,
):
    wallet_adapter = MagicMock()

    user = SimpleNamespace(
        wallet=SimpleNamespace(id=WALLET_ID)
    )

    monkeypatch.setitem(
        app.dependency_overrides,
        get_wallet_adapter,
        lambda: wallet_adapter,
    )

    monkeypatch.setitem(
        app.dependency_overrides,
        get_current_user,
        lambda: user,
    )

    response = client.get(
        "/api/v1/wallet/transactions?limit=101"
    )

    assert response.status_code == 422

    wallet_adapter.get_transaction_history.assert_not_called()

def test_customer_cannot_access_another_users_wallet(monkeypatch):
    wallet_adapter = MagicMock()

    monkeypatch.setitem(
        app.dependency_overrides,
        get_wallet_adapter,
        lambda: wallet_adapter,
    )

    monkeypatch.setitem(
        app.dependency_overrides,
        get_current_user,
        lambda: SimpleNamespace(
            role="CUSTOMER",
            wallet=SimpleNamespace(id=WALLET_ID),
        ),
    )

    another_wallet_id = "aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa"

    response = client.get(
        f"/api/v1/wallet/{another_wallet_id}/balance"
    )

    assert response.status_code == 403
    assert response.json() == {
        "detail": "You can only view your own wallet."
    }

    wallet_adapter.get_balances.assert_not_called()