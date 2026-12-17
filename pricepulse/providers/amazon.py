"""Source Amazon.

- « snapshot » (par défaut) : recherche dans les annonces réellement collectées
  (data/raw/amazon_*.json.gz : février 2026 puis chaque nouvelle collecte) ;
- « live » : interroge Amazon à travers Crawlbase (scraper « amazon-serp »).

Le format brut est le même dans les deux modes (celui renvoyé par Crawlbase), donc
la même méthode `to_price_point` sert à la collecte, au pipeline et à l'API.
"""
from __future__ import annotations

from pathlib import Path
from typing import Any, Optional
from urllib.parse import quote_plus

from pricepulse import config
from pricepulse.domain.exceptions import InvalidListingError, MarketUnreachableError
from pricepulse.domain.models import Condition, PricePoint
from pricepulse.pipeline.categorize import categorize
from pricepulse.providers.base import MarketProvider
from pricepulse.providers.crawlbase import CrawlbaseClient
from pricepulse.providers.parsing import (
    has_free_shipping,
    parse_bought,
    parse_datetime,
    parse_int,
    parse_money,
    parse_rating,
)
from pricepulse.providers.snapshot import load_raw_snapshots  # noqa: F401  (réexport pour compatibilité)

DOMAIN_CURRENCY = {"amazon.com": "USD", "amazon.fr": "EUR", "amazon.de": "EUR", "amazon.co.uk": "GBP", "amazon.ca": "CAD"}


def _priced(products: list[dict[str, Any]]) -> int:
    return sum(1 for p in products if p.get("price"))


class AmazonProvider(MarketProvider):
    name = "amazon"
    expected_fields = ("name", "price", "asin", "customerReview", "customerReviewCount", "url")
    critical_fields = ("name", "price", "asin")
    title_field = "name"
    id_field = "asin"

    def __init__(
        self,
        mode: str = config.AMAZON_MODE,
        token: Optional[str] = None,
        domain: str = "amazon.com",
        snapshot_files: Optional[list[Path]] = None,
        crawlbase: Optional[CrawlbaseClient] = None,
        pages: int = 1,
    ):
        super().__init__(mode, snapshot_files)
        self.domain = domain
        self.pages = pages
        self.crawlbase = crawlbase or CrawlbaseClient(self.name, token)

    def fetch_listings(self, product_name: str, limit: int = 60) -> list[dict[str, Any]]:
        if self.mode != "live":
            return self.search_snapshot(product_name, limit)
        products: list[dict[str, Any]] = []
        for page in range(1, self.pages + 1):
            url = f"https://www.{self.domain}/s?k={quote_plus(product_name)}&page={page}"
            page_products = None
            # Amazon renvoie parfois une version de la page sans aucun prix (constaté en décembre 2026) :
            # on redemande la page, jusqu'à 2 fois, et on garde la version qui affiche le plus de prix.
            for _ in range(3):
                body = self.crawlbase.scrape(url, "amazon-serp")
                found = body.get("products")
                if found is None:
                    raise MarketUnreachableError(self.name, f"format amazon-serp inattendu (clés : {sorted(body)[:10]})")
                if page_products is None or _priced(found) > _priced(page_products):
                    page_products = found
                if not found or _priced(found) >= 0.5 * len(found):
                    break
            products.extend(dict(p, source_domain=self.domain) for p in page_products)
            if len(products) >= limit or not page_products:
                break
        return products[:limit]

    def to_price_point(self, raw: dict[str, Any]) -> PricePoint:
        asin = (raw.get("asin") or "").strip()
        if not asin:
            raise InvalidListingError("ASIN absent")
        title = raw.get("name") or raw.get("title")
        if not title:
            raise InvalidListingError("titre absent")

        price_text = raw.get("price")
        if price_text in (None, ""):
            raise InvalidListingError("prix absent")
        price = parse_money(price_text)
        if price is None:
            # cas trouvé à l'audit : « 3.4 Fl Oz (Pack of 1) » alors que rawPrice vaut 3.4
            if str(price_text).strip().startswith("$0") or raw.get("rawPrice") == 0:
                raise InvalidListingError("prix nul (offre gratuite ou essai)")
            raise InvalidListingError(f"prix mal formaté : {str(price_text)[:30]!r}")
        raw_price = raw.get("rawPrice")
        if isinstance(raw_price, (int, float)) and raw_price > 0 and abs(raw_price - price) > 0.01:
            raise InvalidListingError("prix incohérent entre price et rawPrice")

        domain = raw.get("source_domain") or self.domain
        return PricePoint(
            source=self.name,
            listing_id=asin,
            title=title,
            price=price,
            currency=DOMAIN_CURRENCY.get(domain, "USD"),
            # « (Renewed) » : produit reconditionné vendu par le programme Amazon Renewed
            condition=Condition.REFURBISHED if "renewed" in title.lower() else Condition.NEW,
            shipping_cost=0.0,
            product_rating=parse_rating(raw.get("customerReview")),
            reviews_count=parse_int(raw.get("customerReviewCount")),
            bought_last_month=parse_bought(raw.get("boughtInfo")),
            is_prime=bool(raw.get("isPrime")),
            sponsored=bool(raw.get("sponsoredAd")),
            category=categorize(title),
            url=raw.get("url"),
            image_url=raw.get("image"),
            collected_at=parse_datetime(raw.get("collected_at")),
        )

    @staticmethod
    def free_shipping(raw: dict[str, Any]) -> bool:
        return has_free_shipping(raw.get("shippingMessage"))
