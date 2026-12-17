from app.integrations.billers.factory import BillerFactory


def test_aquaco_reads_base_url_from_environment(monkeypatch):
    monkeypatch.setenv(
        "AQUACO_BASE_URL",
        "http://aquaco:8002",
    )

    adapter = BillerFactory.create("AQUA_CO")

    assert adapter.base_url == "http://aquaco:8002"


def test_topupnet_reads_urls_from_environment(monkeypatch):
    monkeypatch.setenv(
        "TOPUPNET_BASE_URL",
        "http://topupnet:8003",
    )

    monkeypatch.setenv(
        "TOPUPNET_CALLBACK_URL",
        "http://app:8000/api/v1/payments/callbacks/TOPUP_NET",
    )

    adapter = BillerFactory.create("TOPUP_NET")

    assert adapter.base_url == "http://topupnet:8003"
    assert adapter.callback_url == (
        "http://app:8000/api/v1/payments/callbacks/TOPUP_NET"
    )


def test_aquaco_preserves_local_default(monkeypatch):
    monkeypatch.delenv("AQUACO_BASE_URL", raising=False)

    adapter = BillerFactory.create("AQUA_CO")

    assert adapter.base_url == "http://127.0.0.1:8002"


def test_topupnet_preserves_local_defaults(monkeypatch):
    monkeypatch.delenv("TOPUPNET_BASE_URL", raising=False)
    monkeypatch.delenv("TOPUPNET_CALLBACK_URL", raising=False)

    adapter = BillerFactory.create("TOPUP_NET")

    assert adapter.base_url == "http://127.0.0.1:8003"
    assert adapter.callback_url == (
        "http://127.0.0.1:8000/api/v1/payments/callbacks/TOPUP_NET"
    )