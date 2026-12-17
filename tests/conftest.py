"""Outils communs aux tests : annonces de test et source en mémoire (aucun réseau, aucun fichier)."""
from __future__ import annotations

from typing import Any

import numpy as np
import pytest

from pricepulse.domain.exceptions import InvalidListingError, MarketUnreachableError
from pricepulse.domain.models import Condition, PricePoint
from pricepulse.providers.base import MarketProvider


def make_point(price: float, condition: Condition = Condition.NEW, source: str = "amazon", i: int = 0,
               title: str = "Acme wireless headphones X100", shipping: float = 0.0, **kwargs) -> PricePoint:
    return PricePoint(source=source, listing_id=f"{source}-{i}", title=title, price=price, condition=condition,
                      shipping_cost=shipping, **kwargs)


class InMemoryProvider(MarketProvider):
    """Source de test : renvoie des annonces fixées à l'avance, ou une panne."""

    def __init__(self, name: str, listings: list[dict[str, Any]], fail: bool = False):
        super().__init__("memory")
        self.name = name
        self._listings = listings
        self._fail = fail

    def fetch_listings(self, product_name: str, limit: int = 60) -> list[dict[str, Any]]:
        if self._fail:
            raise MarketUnreachableError(self.name, "panne simulée")
        return self._listings[:limit]

    def to_price_point(self, raw: dict[str, Any]) -> PricePoint:
        if raw.get("price") is None:
            raise InvalidListingError("prix absent")
        return PricePoint(source=self.name, listing_id=raw["id"], title=raw["title"], price=raw["price"],
                          condition=raw.get("condition", Condition.NEW), shipping_cost=raw.get("shipping", 0.0),
                          bought_last_month=raw.get("bought"))


def market_listings(name: str, n: int = 30, center: float = 100.0, seed: int = 0,
                    title: str = "Acme wireless headphones X100") -> list[dict[str, Any]]:
    rng = np.random.default_rng(seed)
    rows = [{"id": f"{name}-{i}", "title": title, "price": round(float(center * rng.lognormal(0, 0.1)), 2),
             "bought": 100} for i in range(n)]
    rows.append({"id": f"{name}-acc", "title": "Replacement ear pads for Acme wireless headphones X100", "price": 9.99})
    rows.append({"id": f"{name}-other", "title": "Garden hose 50 ft", "price": 25.0})
    return rows


@pytest.fixture
def providers():
    return [InMemoryProvider("amazon", market_listings("amazon", center=100, seed=1)),
            InMemoryProvider("ebay", market_listings("ebay", center=95, seed=2))]


@pytest.fixture(autouse=True)
def no_network(monkeypatch):
    """Aucun test ne doit appeler Internet (ni dépenser de crédits Crawlbase), même si un jeton est dans .env."""
    import requests

    def blocked(*args, **kwargs):
        raise AssertionError("appel réseau interdit pendant les tests")

    monkeypatch.setattr(requests.Session, "request", blocked)
    monkeypatch.setattr(requests.Session, "send", blocked)
