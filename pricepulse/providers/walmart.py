"""Source Walmart.

Walmart n'a pas d'API de recherche publique sans compte partenaire : les résultats de
recherche sont récupérés avec Crawlbase (scraper « walmart-serp »), comme pour Amazon.

- « live » : https://www.walmart.com/search?q=... via Crawlbase ;
- « snapshot » (par défaut) : recherche dans les annonces collectées (data/raw/walmart_*.json.gz).

Le format exact renvoyé par le scraper peut évoluer : la conversion accepte plusieurs
noms de champs (product_id / usItemId / id, title / name, price en texte ou en nombre...)
et `python collect.py --check` affiche les champs reçus pour vérifier.
"""
from __future__ import annotations

import re
from pathlib import Path
from typing import Any, Optional
from urllib.parse import quote_plus

from pricepulse import config
from pricepulse.domain.exceptions import InvalidListingError, MarketUnreachableError
from pricepulse.domain.models import Condition, PricePoint
from pricepulse.pipeline.categorize import categorize
from pricepulse.providers.base import MarketProvider
from pricepulse.providers.crawlbase import CrawlbaseClient
from pricepulse.providers.parsing import has_free_shipping, parse_datetime, parse_int, parse_money, parse_rating

WALMART_BASE = "https://www.walmart.com"
MIN_EXPECTED_RESULTS = 10
_ITEM_ID_IN_URL = re.compile(r"/ip/(?:[^/?#]+/)?(\d{5,})")


def first(raw: dict[str, Any], *keys: str) -> Any:
    for key in keys:
        value = raw.get(key)
        if value not in (None, "", [], {}):
            return value
    return None


PRICE_KEYS = ("currentPrice", "current_price", "price", "salePrice", "amount", "value", "priceString", "priceInfo")


def _money_in(value: Any, depth: int = 0) -> Optional[float]:
    """Cherche un montant dans une valeur simple ou imbriquée : « $19.97 », 19.97,
    {"currentPrice": "$19.97"}, {"currentPrice": {"price": 19.97}}..."""
    if depth > 3 or value is None:
        return None
    if isinstance(value, dict):
        for key in PRICE_KEYS:
            if key in value:
                found = _money_in(value[key], depth + 1)
                if found is not None:
                    return found
        return None
    if isinstance(value, (list, tuple)):
        return _money_in(value[0], depth + 1) if value else None
    return parse_money(value)


def walmart_price(raw: dict[str, Any]) -> Optional[float]:
    return _money_in({k: raw[k] for k in ("price", "currentPrice", "salePrice", "priceInfo") if k in raw})


class WalmartProvider(MarketProvider):
    name = "walmart"
    expected_fields = ("title", "price", "link", "ratings", "reviewsCount", "shippingMessage")
    critical_fields = ("title", "price")
    title_field = "title"

    def __init__(self, mode: str = config.WALMART_MODE, snapshot_files: Optional[list[Path]] = None,
                 crawlbase: Optional[CrawlbaseClient] = None):
        super().__init__(mode, snapshot_files)
        self.crawlbase = crawlbase or CrawlbaseClient(self.name, config.CRAWLBASE_JS_TOKEN or config.CRAWLBASE_TOKEN)

    def raw_listing_id(self, raw: dict[str, Any]) -> Optional[str]:
        value = first(raw, "product_id", "usItemId", "itemId", "id")
        if value:
            return str(value)
        match = _ITEM_ID_IN_URL.search(str(first(raw, "url", "link", "canonicalUrl") or ""))
        return match.group(1) if match else None

    def fetch_listings(self, product_name: str, limit: int = 60) -> list[dict[str, Any]]:
        if self.mode != "live":
            return self.search_snapshot(product_name, limit)
        url = f"{WALMART_BASE}/search?q={quote_plus(product_name)}"
        products, errors = None, []
        # La page simple de Walmart ne contient que quelques annonces (constaté en décembre 2026) : on demande
        # d'abord la page rendue par un navigateur, puis la page simple en secours.
        for javascript in (True, False):
            try:
                body = self.crawlbase.scrape(url, "walmart-serp", javascript=javascript)
            except MarketUnreachableError as exc:  # on garde ce que la page simple a déjà donné
                errors.append(f"{'javascript' if javascript else 'page simple'} : {exc.reason}")
                continue
            found = first(body, "products", "items", "results")
            if found is None and products is None:
                raise MarketUnreachableError(self.name, f"format walmart-serp inattendu (clés : {sorted(body)[:10]})")
            if found is not None and (products is None or len(found) > len(products)):
                products = found
            if products and len(products) >= MIN_EXPECTED_RESULTS:
                break
        if not products:
            if errors:
                raise MarketUnreachableError(self.name, " ; ".join(errors))
            products = []
        # même nom de champ de titre que la recherche hors ligne
        return [dict(p, title=first(p, "title", "name")) for p in products][:limit]

    def to_price_point(self, raw: dict[str, Any]) -> PricePoint:
        item_id = self.raw_listing_id(raw)
        title = first(raw, "title", "name")
        if not item_id or not title:
            raise InvalidListingError("identifiant ou titre absent")
        price = walmart_price(raw)
        if price is None:
            raise InvalidListingError("prix absent ou invalide")
        shipping = parse_money(first(raw, "shippingPrice", "shipping_price")) or 0.0
        if has_free_shipping(first(raw, "fulfillmentBadge", "shipping", "shippingMessage")):
            shipping = 0.0
        url = first(raw, "url", "link", "canonicalUrl") or f"{WALMART_BASE}/ip/{item_id}"
        # Walmart vend aussi de l'occasion et du reconditionné (« Pre-Owned », « Restored ») : indiqué dans
        # le titre ou par conditionGroupCode dans le lien
        condition_text = f"{first(raw, 'condition') or ''} {title}".lower()
        if "refurb" in condition_text or "restored" in condition_text:
            condition = Condition.REFURBISHED
        elif "pre-owned" in condition_text or "used" in condition_text.split() or "conditiongroupcode=3" in str(url).lower():
            condition = Condition.USED
        else:
            condition = Condition.NEW
        return PricePoint(
            source=self.name,
            listing_id=item_id,
            title=title,
            price=price,
            currency="USD",
            condition=condition,
            shipping_cost=shipping,
            product_rating=parse_rating(first(raw, "rating", "ratings", "averageRating", "customerReview")),
            reviews_count=parse_int(first(raw, "reviews_count", "reviewsCount", "numberOfReviews", "customerReviewCount")),
            sponsored=bool(first(raw, "sponsored", "isSponsored")),
            category=categorize(title),
            url=f"{WALMART_BASE}{url}" if str(url).startswith("/") else url,
            image_url=first(raw, "image_url", "image", "thumbnail"),
            collected_at=parse_datetime(raw.get("collected_at")),
        )
