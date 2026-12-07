from fastapi.testclient import TestClient

from app.main import app

client = TestClient(app)


def test_home():
    response = client.get("/")

    assert response.status_code == 200
    assert response.json() == {"message": "Welcome to PayLink"}


def test_payments_routes_mounted():
    paths = set(app.openapi()["paths"].keys())
    assert "/api/v1/payments/inquire" in paths
    assert "/api/v1/payments/pay" in paths
    assert "/api/v1/payments/callbacks/{biller_code}" in paths
    assert "/api/v1/payments/tasks/run-due" in paths
    assert "/api/v1/payments/{reference}" in paths
