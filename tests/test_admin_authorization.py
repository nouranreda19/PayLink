from unittest.mock import MagicMock
from uuid import uuid4

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.modules.accounts_wallet.models import User
from app.modules.biller_catalog.router import router as catalog_router
from app.modules.fees.router import router as fees_router
from app.shared.config_router import router as config_router
from app.shared.database import get_db
from app.shared.security.dependencies import get_current_user


@pytest.fixture
def app():
    application = FastAPI()

    application.include_router(catalog_router)
    application.include_router(fees_router)
    application.include_router(config_router)

    application.dependency_overrides[get_db] = lambda: MagicMock()

    return application


ADMIN_ENDPOINTS = [
    ("POST", "/api/v1/catalog/billers"),
    ("PATCH", f"/api/v1/catalog/billers/{uuid4()}"),
    ("PATCH", f"/api/v1/catalog/billers/{uuid4()}/disable"),
    ("POST", f"/api/v1/catalog/billers/{uuid4()}/services"),
    ("PATCH", f"/api/v1/catalog/services/{uuid4()}"),
    ("PATCH", f"/api/v1/catalog/services/{uuid4()}/disable"),
    ("PUT", f"/api/v1/fees/billers/{uuid4()}/tiers"),
    ("POST", f"/api/v1/fees/billers/{uuid4()}/promotions"),
    ("PATCH", f"/api/v1/fees/promotions/{uuid4()}/disable"),
    ("GET", "/api/v1/config"),
    ("PATCH", "/api/v1/config/limits"),
    ("PATCH", "/api/v1/config/velocity"),
]


@pytest.mark.parametrize("method,url", ADMIN_ENDPOINTS)
def test_unauthenticated_user_is_rejected(app, method, url):
    with TestClient(app) as client:
        response = client.request(method, url, json={})

    assert response.status_code == 401


@pytest.mark.parametrize("role", ["CUSTOMER", "AGENT", "SUPPORT"])
@pytest.mark.parametrize("method,url", ADMIN_ENDPOINTS)
def test_non_admin_user_is_rejected(app, method, url, role):
    def override_current_user():
        return User(
            id=str(uuid4()),
            role=role,
            status="ACTIVE",
        )

    app.dependency_overrides[get_current_user] = override_current_user

    with TestClient(app) as client:
        response = client.request(method, url, json={})

    assert response.status_code == 403