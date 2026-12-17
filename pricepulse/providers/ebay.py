"""Source eBay.

- « snapshot » (par défaut) : recherche dans les annonces eBay collectées (data/raw/ebay_*.json.gz).
- « live » : deux outils possibles (EBAY_LIVE_TOOL dans .env) :
    * « crawlbase » (par défaut) : page de résultats eBay récupérée par Crawlbase (scraper
      « ebay-serp »), avec le même jeton que pour Amazon et Walmart ;
    * « api » : API officielle eBay Browse (`item_summary/search`), avec un jeton d'application
      obtenu à partir des clés du compte développeur (EBAY_CLIENT_ID / EBAY_CLIENT_SECRET,
      flux OAuth « client credentials », renouvelé tout seul toutes les 2 heures).

Seules les annonces « Achat immédiat » sont demandées : le prix d'une enchère en cours
n'est pas un prix de vente. L'identité des vendeurs n'est pas conservée.
"""
from __future__ import annotations

import base64
import threading
import time
from pathlib import Path
from typing import Any, Optional

import requests

from pricepulse import config
from pricepulse.domain.exceptions import InvalidListingError, MarketUnreachableError
from pricepulse.domain.models import Condition, PricePoint
from pricepulse.pipeline.categorize import categorize
import re
from urllib.parse import quote_plus

from pricepulse.providers.base import MarketProvider
from pricepulse.providers.crawlbase import CrawlbaseClient
from pricepulse.providers.ebay_html import parse_search_page
from pricepulse.providers.http import ResilientHttpClient
from pricepulse.providers.parsing import parse_datetime, parse_money

EBAY_SEARCH_URL = "https://api.ebay.com/buy/browse/v1/item_summary/search"
EBAY_TOKEN_URL = "https://api.ebay.com/identity/v1/oauth2/token"
EBAY_SCOPE = "https://api.ebay.com/oauth/api_scope"

# Codes d'état officiels d'eBay (https://developer.ebay.com/api-docs/static/rest-condition-values.html)
CONDITION_IDS = {
    "1000": Condition.NEW, "1500": Condition.NEW, "1750": Condition.NEW,
    "2000": Condition.REFURBISHED, "2010": Condition.REFURBISHED, "2020": Condition.REFURBISHED,
    "2030": Condition.REFURBISHED, "2500": Condition.REFURBISHED,
    "2750": Condition.USED, "2990": Condition.USED, "3000": Condition.USED, "3010": Condition.USED,
    "4000": Condition.USED, "5000": Condition.USED, "6000": Condition.USED,
}
FOR_PARTS_ID = "7000"
_MONEY_IN_TEXT = re.compile(r"\$\s?(\d[\d,]*(?:\.\d+)?)")
_ITEM_IN_URL = re.compile(r"/itm/(?:[^/?#]+/)?(\d{9,})")


def shipping_from_text(text: Any) -> float:
    """« Free shipping » -> 0 ; « +$5.99 shipping » -> 5.99 ; absent ou illisible -> 0."""
    text = str(text or "").lower()
    if not text or "free" in text:
        return 0.0
    match = _MONEY_IN_TEXT.search(text)
    return float(match.group(1).replace(",", "")) if match else 0.0


def condition_from(raw: dict[str, Any]) -> Condition:
    code = str(raw.get("conditionId") or "")
    if code in CONDITION_IDS:
        return CONDITION_IDS[code]
    text = str(raw.get("condition") or "").lower()
    if "refurb" in text:
        return Condition.REFURBISHED
    if text.startswith(("new", "brand new", "open box")):
        return Condition.NEW
    if any(word in text for word in ("used", "pre-owned", "like new", "very good", "good", "acceptable")):
        return Condition.USED
    return Condition.UNKNOWN


class EbayAuth:
    """Jeton d'application eBay (OAuth client credentials), mis en cache jusqu'à son expiration."""

    def __init__(self, client_id: str = "", client_secret: str = "", session: Optional[requests.Session] = None,
                 clock=time.time):
        self.client_id = client_id or config.EBAY_CLIENT_ID
        self.client_secret = client_secret or config.EBAY_CLIENT_SECRET
        self.session = session or requests.Session()
        self._clock = clock
        self._token: Optional[str] = None
        self._expires_at = 0.0
        self._lock = threading.Lock()

    def token(self) -> str:
        if not (self.client_id and self.client_secret):
            raise MarketUnreachableError("ebay", "clés eBay absentes (EBAY_CLIENT_ID et EBAY_CLIENT_SECRET dans .env)")
        with self._lock:
            if self._token and self._clock() < self._expires_at - 60:
                return self._token
            basic = base64.b64encode(f"{self.client_id}:{self.client_secret}".encode()).decode()
            try:
                response = self.session.post(
                    EBAY_TOKEN_URL, timeout=config.HTTP_TIMEOUT,
                    headers={"Authorization": f"Basic {basic}", "Content-Type": "application/x-www-form-urlencoded"},
                    data={"grant_type": "client_credentials", "scope": EBAY_SCOPE},
                )
            except requests.RequestException as exc:
                raise MarketUnreachableError("ebay", f"service d'authentification injoignable ({exc.__class__.__name__})")
            if response.status_code != 200:
                raise MarketUnreachableError("ebay", f"clés eBay refusées (HTTP {response.status_code}) : vérifier "
                                                     "EBAY_CLIENT_ID / EBAY_CLIENT_SECRET (clés « Production »)")
            data = response.json()
            self._token = data["access_token"]
            self._expires_at = self._clock() + float(data.get("expires_in", 7200))
            return self._token


class EbayProvider(MarketProvider):
    name = "ebay"
    expected_fields = ("title", "price", "subTitles", "shippingMessage", "url")
    critical_fields = ("title", "price", "url")
    title_field = "title"
    id_field = "itemId"

    def __init__(
        self,
        mode: str = config.EBAY_MODE,
        tool: str = config.EBAY_LIVE_TOOL,
        auth: Optional[EbayAuth] = None,
        marketplace_id: str = config.EBAY_MARKETPLACE,
        snapshot_files: Optional[list[Path]] = None,
        http_client: Optional[ResilientHttpClient] = None,
        crawlbase: Optional[CrawlbaseClient] = None,
    ):
        super().__init__(mode, snapshot_files)
        self.tool = tool
        self.auth = auth or EbayAuth()
        self.marketplace_id = marketplace_id
        self.http = http_client or ResilientHttpClient(self.name)
        self.crawlbase = crawlbase or CrawlbaseClient(self.name)

    @property
    def collection_tool(self) -> str:
        return "browseapi" if self.tool == "api" else "crawlbase"

    def raw_listing_id(self, raw: dict[str, Any]) -> Optional[str]:
        value = raw.get("itemId") or raw.get("item_id")
        if value:
            return str(value)
        match = _ITEM_IN_URL.search(str(raw.get("url") or raw.get("itemWebUrl") or ""))
        return match.group(1) if match else None

    def fetch_listings(self, product_name: str, limit: int = 60) -> list[dict[str, Any]]:
        if self.mode != "live":
            return self.search_snapshot(product_name, limit)
        if self.tool != "api":
            return self._fetch_crawlbase(product_name, limit)
        payload = self.http.get_json(
            EBAY_SEARCH_URL,
            params={"q": product_name, "limit": min(limit, 200), "filter": "buyingOptions:{FIXED_PRICE}"},
            headers={"Authorization": f"Bearer {self.auth.token()}", "X-EBAY-C-MARKETPLACE-ID": self.marketplace_id},
        )
        if "itemSummaries" not in payload and int(payload.get("total", 0) or 0) != 0:
            raise MarketUnreachableError(self.name, "format eBay inattendu (clé itemSummaries absente)")
        items = payload.get("itemSummaries", [])[:limit]
        for item in items:  # on ne conserve pas l'identité des vendeurs (données personnelles)
            if isinstance(item.get("seller"), dict):
                item["seller"] = {k: v for k, v in item["seller"].items() if k != "username"}
        return items

    def _fetch_crawlbase(self, product_name: str, limit: int) -> list[dict[str, Any]]:
        # LH_BIN=1 : annonces « Achat immédiat » uniquement (pas d'enchères).
        # Le scraper ebay-serp ne lit plus la page simple d'eBay (liste vide, décembre 2026) et la page rendue
        # par un navigateur met souvent plus de 90 secondes : on lit d'abord nous-mêmes la page simple.
        url = f"https://www.ebay.com/sch/i.html?_nkw={quote_plus(product_name)}&LH_BIN=1"
        errors: list[str] = []
        # 1. page simple (rapide et peu coûteuse), lue avec notre propre lecteur HTML
        products: list = []
        try:
            products = parse_search_page(self.crawlbase.fetch_html(url), limit)
        except MarketUnreachableError as exc:
            errors.append(f"HTML simple : {exc.reason}")
        # 2. sinon, page rendue par un navigateur et lue par le scraper ebay-serp (lent : une seule tentative)
        if not products:
            try:
                body = self.crawlbase.scrape(url, "ebay-serp", javascript=True, retries=1)
                products = body.get("products") or []
            except MarketUnreachableError as exc:
                errors.append(f"javascript : {exc.reason}")
        if not products and errors:
            raise MarketUnreachableError(self.name, " ; ".join(errors))
        items = []
        for product in products[:limit]:
            item = {k: v for k, v in product.items() if k != "seller"}  # pas d'identité de vendeur
            if not item.get("title") or "shop on ebay" in str(item.get("title")).lower():
                continue  # bloc publicitaire présent en tête des résultats eBay
            items.append(item)
        return items

    def to_price_point(self, raw: dict[str, Any]) -> PricePoint:
        if "itemId" not in raw:  # format du scraper Crawlbase ebay-serp
            return self._from_serp(raw)
        item_id = raw.get("itemId")
        title = raw.get("title")
        if not item_id or not title:
            raise InvalidListingError("itemId ou titre absent")
        if str(raw.get("conditionId") or "") == FOR_PARTS_ID or "for parts" in str(raw.get("condition") or "").lower():
            raise InvalidListingError("article vendu pour pièces : non comparable")
        price_info = raw.get("price") or {}
        price = parse_money(price_info.get("value"))
        if price is None:
            raise InvalidListingError("prix absent ou invalide")
        shipping = 0.0
        options = raw.get("shippingOptions") or []
        if options:
            cost = (options[0].get("shippingCost") or {}).get("value")
            shipping = parse_money(cost) or 0.0
        seller = raw.get("seller") or {}
        feedback = seller.get("feedbackPercentage")
        return PricePoint(
            source=self.name,
            listing_id=str(item_id),
            title=title,
            price=price,
            currency=price_info.get("currency") or "USD",
            condition=condition_from(raw),
            shipping_cost=shipping,
            seller_rating=float(feedback) if feedback not in (None, "") else None,
            category=categorize(title),
            url=raw.get("itemWebUrl"),
            image_url=(raw.get("image") or {}).get("imageUrl"),
            collected_at=parse_datetime(raw.get("collected_at") or raw.get("itemCreationDate")),
        )

    def _from_serp(self, raw: dict[str, Any]) -> PricePoint:
        """Format du scraper Crawlbase ebay-serp (et de notre lecture HTML de secours)."""
        item_id = self.raw_listing_id(raw)
        title = " ".join(_OPENS_NEW_TAB.sub("", str(raw.get("title") or "")).split())
        if not item_id or not title:
            raise InvalidListingError("identifiant ou titre absent")
        condition_text = serp_condition(raw)
        if "for parts" in condition_text.lower() or "parts only" in condition_text.lower():
            raise InvalidListingError("article vendu pour pièces : non comparable")
        price = serp_price(raw)
        return PricePoint(
            source=self.name,
            listing_id=item_id,
            title=title,
            price=price,
            currency="USD",
            condition=condition_from({"condition": condition_text}),
            shipping_cost=shipping_from_text(raw.get("shippingMessage") or raw.get("shipping")),
            category=categorize(title),
            url=str(raw.get("url") or f"https://www.ebay.com/itm/{item_id}").split("?")[0],
            image_url=raw.get("image_url") or raw.get("image"),
            collected_at=parse_datetime(raw.get("collected_at")),
        )


_OPENS_NEW_TAB = re.compile(r"opens in a new window or tab", re.IGNORECASE)
_CONDITION_HINTS = ("new", "brand new", "pre-owned", "used", "refurbished", "open box", "for parts", "parts only",
                    "like new", "very good", "good", "excellent", "acceptable", "certified")


def serp_condition(raw: dict[str, Any]) -> str:
    """État de l'annonce : champ « condition », sinon la ligne de « subTitles » qui décrit un état."""
    if raw.get("condition"):
        return str(raw["condition"])
    for line in raw.get("subTitles") or []:
        text = str(line).strip()
        if text.lower().startswith(_CONDITION_HINTS) or "refurbished" in text.lower():
            return text
    return ""


def serp_price(raw: dict[str, Any]) -> float:
    """« $129.99 » ou {"current": {"from": "$44.95", "to": "$44.95"}} ; une fourchette from != to est rejetée."""
    value = raw.get("price")
    if isinstance(value, dict):
        current = value.get("current") or {}
        low, high = (current.get("from"), current.get("to")) if isinstance(current, dict) else (current, current)
        low_price, high_price = parse_money(low), parse_money(high or low)
        if low_price is not None and high_price is not None and abs(high_price - low_price) > 0.01:
            raise InvalidListingError("prix en fourchette (annonce à variantes)")
        value = low_price if low_price is not None else parse_money(value.get("trendingPrice"))
    else:
        if " to " in str(value or "").lower():
            raise InvalidListingError("prix en fourchette (annonce à variantes)")
        value = parse_money(value)
    if value is None:
        raise InvalidListingError("prix absent ou invalide")
    return value
