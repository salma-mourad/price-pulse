"""Tests de l'API REST (nécessitent fastapi et httpx : pip install -r requirements.txt)."""
import time

import pytest

pytest.importorskip("fastapi")
pytest.importorskip("httpx")

from fastapi.testclient import TestClient  # noqa: E402

from pricepulse.api import app as api_module  # noqa: E402
from pricepulse.orchestrator.controller import PriceController  # noqa: E402
from tests.conftest import InMemoryProvider, market_listings  # noqa: E402

BODY = {"description": "Acme wireless headphones X100", "persona": "fast_sale"}


@pytest.fixture
def client():
    api_module.state.controller = PriceController([
        InMemoryProvider("amazon", market_listings("amazon", seed=1)),
        InMemoryProvider("ebay", market_listings("ebay", seed=2)),
    ])
    with TestClient(api_module.app) as test_client:
        yield test_client
    api_module.state.controller = None


def test_health(client):
    assert client.get("/health").json()["status"] == "ok"


def test_recommend_price(client):
    response = client.post("/recommend-price", json=BODY)
    assert response.status_code == 200
    data = response.json()
    assert data["recommendation"]["price_low"] <= data["recommendation"]["recommended_price"] <= data["recommendation"]["price_high"]
    assert data["recommendation"]["persona"] == "fast_sale"


def test_request_validation(client):
    assert client.post("/recommend-price", json={"description": ""}).status_code == 422
    assert client.post("/recommend-price", json={**BODY, "persona": "greedy"}).status_code == 422


def test_insufficient_data_returns_422(client):
    response = client.post("/recommend-price", json={"description": "Unknown spaceship part"})
    assert response.status_code == 422 and response.json()["error"] == "insufficient_data"


def test_unreachable_markets_return_503(client):
    api_module.state.controller = PriceController([InMemoryProvider("amazon", [], fail=True)])
    response = client.post("/recommend-price", json=BODY)
    assert response.status_code == 503 and response.json()["error"] == "market_unreachable"


def test_background_job(client):
    job = client.post("/jobs", json=BODY)
    assert job.status_code == 202
    for _ in range(50):
        state = client.get(job.json()["status_url"]).json()
        if state["status"] in ("done", "failed"):
            break
        time.sleep(0.05)
    assert state["status"] == "done" and state["result"]["recommendation"]["recommended_price"] > 0
    assert client.get("/jobs/unknown").status_code == 404


def test_providers_and_personas(client):
    assert {p["name"] for p in client.get("/providers").json()} == {"amazon", "ebay"}
    assert {p["key"] for p in client.get("/personas").json()} == {"fast_sale", "max_profit", "optimizer"}


def test_health_report(client):
    report = client.get("/health/report").json()
    assert report["status"] in {"healthy", "degraded"} and len(report["providers"]) == 2
