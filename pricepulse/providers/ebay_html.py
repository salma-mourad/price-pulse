"""Lecture directe de la page de résultats eBay (HTML), quand le scraper `ebay-serp` de Crawlbase
ne reconnaît plus la mise en page d'eBay (il renvoie alors une liste vide).

Trois mises en page sont prises en charge :
- l'ancienne : <li class="s-item"> avec .s-item__title, .s-item__price, .SECONDARY_INFO (état), .s-item__shipping ;
- celle de 2025 : <li class="s-card"> avec .s-card__title, .s-card__price, .s-card__subtitle (état) ;
- celle de décembre 2026 : <li class="su-item-card" data-listingid="..."> avec .su-item-card__title,
  .su-item-card__price, .su-item-card__subtitle (état) et la livraison dans les attributs de la carte.
Chaque annonce est renvoyée au même format que le scraper (item_id, title, price, condition, shipping, url),
pour être convertie par la même méthode `EbayProvider.to_price_point`.
"""
from __future__ import annotations

import re
from typing import Any, Optional

from bs4 import BeautifulSoup

_ITEM_ID = re.compile(r"/itm/(?:[^/?#]+/)?(\d{9,})")
_NOISE = re.compile(r"(new listing|opens in a new window or tab|sponsored)", re.IGNORECASE)
CONDITION_WORDS = ("new", "pre-owned", "used", "refurbished", "open box", "for parts", "parts only")


def _text(node) -> str:
    return " ".join(node.get_text(" ", strip=True).split()) if node else ""


def _first_text(item, selectors: tuple[str, ...]) -> str:
    for selector in selectors:
        node = item.select_one(selector)
        if node and _text(node):
            return _text(node)
    return ""


def _condition(item) -> str:
    text = _first_text(item, (".su-item-card__subtitle", ".s-card__subtitle", ".SECONDARY_INFO", ".s-item__subtitle"))
    if text:
        return text.split("·")[0].strip()
    for span in item.find_all("span"):  # repli : premier petit texte qui ressemble à un état
        value = _text(span).lower()
        if 0 < len(value) < 40 and value.startswith(CONDITION_WORDS):
            return _text(span)
    return ""


def _shipping(item) -> str:
    text = _first_text(item, (".s-item__shipping", ".s-item__logisticsCost", ".s-item__freeXDays"))
    if text:
        return text
    for node in item.select(".su-card-container__attributes__primary span, .s-card__attribute-row, span, div"):
        value = _text(node)
        if len(value) < 60 and ("shipping" in value.lower() or "delivery" in value.lower()):
            return value
    return ""


def parse_search_page(html: str, limit: int = 200) -> list[dict[str, Any]]:
    soup = BeautifulSoup(html, "html.parser")
    items: list[dict[str, Any]] = []
    seen: set[str] = set()
    for item in soup.select("li.su-item-card, li.s-card, li.s-item, div.s-item__wrapper"):
        link = item.select_one('a[href*="/itm/"]')
        url: Optional[str] = link.get("href") if link else None
        match = _ITEM_ID.search(url or "")  # les cartes factices d'eBay (itm/123456) n'ont pas d'identifiant valide
        if not match or match.group(1) in seen:
            continue
        title = _NOISE.sub("", _first_text(item, (".su-item-card__title", ".s-card__title", ".s-item__title",
                                                  "[role=heading]", "h3"))).strip()
        price = _first_text(item, (".su-item-card__price", ".s-card__price", ".s-item__price"))
        if not title or not price or title.lower().startswith("shop on ebay"):
            continue
        image = item.select_one("img")
        seen.add(match.group(1))
        items.append({
            "item_id": match.group(1), "title": title, "price": price, "condition": _condition(item),
            "shipping": _shipping(item), "url": url.split("?")[0],
            "image_url": (image.get("src") or image.get("data-src")) if image else None,
        })
        if len(items) >= limit:
            break
    return items
