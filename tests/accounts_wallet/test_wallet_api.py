
from collections.abc import Generator

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.main import app
from app.shared.database import Base, get_db


@pytest.fixture
def client() -> Generator[TestClient, None, None]:
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )

    Base.metadata.create_all(bind=engine)

    TestingSessionLocal = sessionmaker(
        autocommit=False,
        autoflush=False,
        bind=engine,
    )

    def override_get_db():
        db = TestingSessionLocal()
        try:
            yield db
        finally:
            db.close()

    app.dependency_overrides[get_db] = override_get_db

    try:
        with TestClient(app) as test_client:
            yield test_client
    finally:
        app.dependency_overrides.pop(get_db, None)
        Base.metadata.drop_all(bind=engine)
        engine.dispose()


def test_create_wallet_returns_201(client):
    response = client.post("/wallets")

    assert response.status_code == 201

    data = response.json()

    assert "id" in data
    assert data["available_balance"] == "0.00"
    assert data["held_balance"] == "0.00"


def test_get_wallet_balance_returns_200(client):
    create_response = client.post("/wallets")
    wallet_id = create_response.json()["id"]

    response = client.get(f"/wallets/{wallet_id}/balance")

    assert response.status_code == 200

    data = response.json()

    assert data["wallet_id"] == wallet_id
    assert data["available_balance"] == "0.00"
    assert data["held_balance"] == "0.00"


def test_get_nonexistent_wallet_returns_404(client):
    from uuid import uuid4

    wallet_id = uuid4()

    response = client.get(f"/wallets/{wallet_id}/balance")

    assert response.status_code == 404
