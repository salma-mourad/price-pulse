"""Étape 2 : validation et mise en forme des annonces de toutes les sources.

Chaque annonce est convertie par le provider de sa source (`to_price_point`) : la même
règle de nettoyage sert au pipeline et à l'API, il n'y a pas deux versions de la vérité.
"""
from __future__ import annotations

from collections import Counter
from dataclasses import dataclass
from typing import Any

import pandas as pd

from pricepulse.ai.semantic_filter import SemanticFilter
from pricepulse.domain.models import Condition
from pricepulse.providers.amazon import AmazonProvider
from pricepulse.providers.base import MarketProvider
from pricepulse.providers.factory import ProviderFactory

LISTING_COLUMNS = [
    "source", "listing_id", "title", "category", "condition", "price", "shipping_cost", "total_price", "currency",
    "product_rating", "reviews_count", "seller_rating", "bought_last_month", "is_prime", "sponsored", "free_shipping",
    "search_term", "relevant", "url", "image_url", "collected_at", "source_file",
]
REJECTED_COLUMNS = ["source", "listing_id", "title", "price_text", "reason", "source_file", "collected_at"]


@dataclass
class TransformResult:
    listings: pd.DataFrame
    rejected: pd.DataFrame
    rejection_reasons: dict[str, int]
    raw_count: int
    raw_by_source: dict[str, int]


def _reason_family(reason: str) -> str:
    return reason.split(" : ")[0] if reason.startswith("prix mal formaté") else reason


def _price_text(raw: dict[str, Any]) -> Any:
    price = raw.get("price")
    return price.get("value") if isinstance(price, dict) else price


def transform_listings(records: list[dict[str, Any]]) -> TransformResult:
    providers: dict[str, MarketProvider] = {}
    matcher = SemanticFilter()
    rows, rejected = [], []
    seen: set[tuple[str, str, str]] = set()
    raw_by_source: Counter = Counter()
    for raw in records:
        source = raw.get("_source", "amazon")
        raw_by_source[source] += 1
        provider = providers.get(source) or providers.setdefault(source, ProviderFactory.create(source, mode="snapshot"))
        title = raw.get(provider.title_field) or raw.get("title") or raw.get("name") or ""
        base = {"source": source, "listing_id": provider.raw_listing_id(raw), "title": str(title)[:120],
                "price_text": _price_text(raw), "source_file": raw.get("_source_file"),
                "collected_at": raw.get("collected_at")}
        try:
            point = provider.to_price_point(raw)
        except Exception as exc:  # motif conservé pour le rapport qualité
            rejected.append(dict(base, reason=_reason_family(str(exc).split("\n")[0])))
            continue
        key = (source, point.listing_id, point.collected_at.isoformat())
        if key in seen:
            rejected.append(dict(base, reason="doublon"))
            continue
        seen.add(key)
        free = AmazonProvider.free_shipping(raw) if source == "amazon" else point.shipping_cost == 0
        # Enrichissement : l'annonce correspond-elle vraiment au produit recherché ? (pas un accessoire,
        # pas un autre modèle). Les comparaisons entre marketplaces ne gardent que les annonces pertinentes.
        term = raw.get("search_term")
        relevant = None
        if term:
            score, accessory = matcher.score(term, point.title)
            relevant = bool(score >= matcher.threshold and not accessory)
        rows.append({
            "source": source, "listing_id": point.listing_id, "title": point.title, "category": point.category,
            "condition": point.condition.value, "price": point.price, "shipping_cost": point.shipping_cost,
            "total_price": point.total_price, "currency": point.currency, "product_rating": point.product_rating,
            "reviews_count": point.reviews_count, "seller_rating": point.seller_rating,
            "bought_last_month": point.bought_last_month, "is_prime": point.is_prime, "sponsored": point.sponsored,
            "free_shipping": free, "search_term": term, "relevant": relevant, "url": point.url, "image_url": point.image_url,
            "collected_at": point.collected_at, "source_file": raw.get("_source_file"),
        })
    listings = pd.DataFrame(rows, columns=LISTING_COLUMNS)
    if not listings.empty:
        listings["collected_at"] = pd.to_datetime(listings["collected_at"], utc=True)
        listings["bought_last_month"] = listings["bought_last_month"].astype("Int64")
    rejected_df = pd.DataFrame(rejected, columns=REJECTED_COLUMNS)
    if not rejected_df.empty:
        rejected_df["collected_at"] = pd.to_datetime(rejected_df["collected_at"], utc=True, errors="coerce",
                                                     format="ISO8601")
    reasons = dict(Counter(rejected_df["reason"])) if not rejected_df.empty else {}
    return TransformResult(listings, rejected_df, reasons, len(records), dict(raw_by_source))


# nom historique, conservé pour les notebooks et les tests
transform_amazon = transform_listings
NEW = Condition.NEW.value
