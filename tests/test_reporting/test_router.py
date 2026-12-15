
from datetime import date
from decimal import Decimal
from types import SimpleNamespace
from unittest.mock import Mock

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.modules.reporting.router import router
from app.shared.database import get_db
from app.shared.security.dependencies import get_current_user

URL = "/api/v1/reports/daily-totals"


@pytest.fixture
def app():
    application = FastAPI()
    application.include_router(router)

    application.dependency_overrides[get_db] = lambda: Mock()

    return application


@pytest.fixture
def mock_service(monkeypatch):
    service = Mock()

    service.get_daily_totals.return_value = {
        "date": date(2026, 12, 15),
        "payment_count": 2,
        "payment_amount": Decimal("300.00"),
        "fees_earned": Decimal("5.00"),
        "commissions_paid": Decimal("1.00"),
        "total_failures": 1,
        "failures_by_biller": [
            {
                "biller_id": "biller-1",
                "biller_code": "AQUA_CO",
                "biller_name": "AquaCo",
                "failure_count": 1,
            }
        ],
    }

    monkeypatch.setattr(
        "app.modules.reporting.router.DailyTotalsService",
        lambda repository: service,
    )

    return service


def set_role(app, role):
    app.dependency_overrides[get_current_user] = (
        lambda: SimpleNamespace(
            role=role,
            status="ACTIVE",
        )
    )


def test_admin_can_view_daily_totals(app, mock_service):
    set_role(app, "ADMIN")

    client = TestClient(app)

    response = client.get(
        URL,
        params={"report_date": "2026-12-15"},
    )

    assert response.status_code == 200

    data = response.json()

    assert data["date"] == "2026-12-15"
    assert data["payment_count"] == 2
    assert Decimal(data["payment_amount"]) == Decimal("300.00")
    assert Decimal(data["fees_earned"]) == Decimal("5.00")
    assert Decimal(data["commissions_paid"]) == Decimal("1.00")
    assert data["total_failures"] == 1

    assert data["failures_by_biller"][0]["biller_name"] == "AquaCo"
    assert data["failures_by_biller"][0]["failure_count"] == 1

    mock_service.get_daily_totals.assert_called_once_with(
        date(2026, 12, 15)
    )


@pytest.mark.parametrize(
    "role",
    ["CUSTOMER", "AGENT", "SUPPORT"],
)
def test_non_admin_cannot_view_daily_totals(
    app,
    mock_service,
    role,
):
    set_role(app, role)

    client = TestClient(app)

    response = client.get(
        URL,
        params={"report_date": "2026-12-15"},
    )

    assert response.status_code == 403
    mock_service.get_daily_totals.assert_not_called()


def test_unauthenticated_user_cannot_view_daily_totals(
    app,
    mock_service,
):
    client = TestClient(app)

    response = client.get(
        URL,
        params={"report_date": "2026-12-15"},
    )

    assert response.status_code == 401
    mock_service.get_daily_totals.assert_not_called()


def test_invalid_date_returns_validation_error(
    app,
    mock_service,
):
    set_role(app, "ADMIN")

    client = TestClient(app)

    response = client.get(
        URL,
        params={"report_date": "invalid-date"},
    )

    assert response.status_code == 422
    mock_service.get_daily_totals.assert_not_called()


def test_missing_date_returns_validation_error(
    app,
    mock_service,
):
    set_role(app, "ADMIN")

    client = TestClient(app)

    response = client.get(URL)

    assert response.status_code == 422
    mock_service.get_daily_totals.assert_not_called()
