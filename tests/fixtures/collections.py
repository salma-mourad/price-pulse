"""Petites collectes au format réel de chaque source (Crawlbase amazon-serp, API eBay Browse,
Crawlbase walmart-serp), utilisées par les tests du pipeline multi-sources."""
from pathlib import Path

from pricepulse.providers.snapshot import save_snapshot

AT = "2026-12-16T10:00:00+00:00"


def amazon_items(term: str, n: int = 6, base: float = 100.0, k: int = 0) -> list[dict]:
    return [{"name": f"{term} model {i}", "price": f"${base + i:.2f}", "rawPrice": base + i, "currency": "$",
             "customerReview": "4.5 out of 5 stars", "customerReviewCount": "1,200", "asin": f"B0TEST{k}{i:03d}",
             "boughtInfo": "1K+ bought in past month", "isPrime": False, "source_domain": "amazon.com",
             "url": f"https://www.amazon.com/dp/A{i}", "search_term": term, "collected_at": AT} for i in range(n)]


def ebay_items(term: str, n: int = 8, base: float = 100.0, k: int = 0) -> list[dict]:
    conditions = [("1000", "New"), ("3000", "Used"), ("3000", "Pre-Owned"), ("2500", "Seller refurbished"),
                  ("7000", "For parts or not working")]
    items = []
    for i in range(n):
        code, label = conditions[i % len(conditions)]
        factor = {"1000": 1.0, "3000": 0.6, "2500": 0.8, "7000": 0.2}[code]
        items.append({
            "itemId": f"v1|{k}{1000 + i}|0", "title": f"{term} {label}", "price": {"value": f"{base * factor + i:.2f}",
                                                                              "currency": "USD"},
            "conditionId": code, "condition": label, "seller": {"feedbackPercentage": "99.1", "feedbackScore": 500},
            "shippingOptions": [{"shippingCostType": "FIXED", "shippingCost": {"value": "5.00", "currency": "USD"}}],
            "itemWebUrl": f"https://www.ebay.com/itm/{1000 + i}", "search_term": term, "collected_at": AT,
        })
    return items


def walmart_items(term: str, n: int = 5, base: float = 100.0, k: int = 0) -> list[dict]:
    return [{"product_id": f"{5000000 + 100 * k + i}", "title": f"{term} pack {i}", "price": f"${base - 2 + i:.2f}",
             "rating": 4.4, "reviews_count": 87, "sponsored": i == 0, "search_term": term, "collected_at": AT}
            for i in range(n)]


def write_collections(raw_dir: Path, terms=("Ninja air fryer", "Yoga mat")) -> list[Path]:
    amazon, ebay, walmart = [], [], []
    for k, term in enumerate(terms):
        amazon += amazon_items(term, base=100 + 20 * k, k=k)
        ebay += ebay_items(term, base=100 + 20 * k, k=k)
        walmart += walmart_items(term, base=100 + 20 * k, k=k)
    return [save_snapshot("amazon", "crawlbase", amazon, AT, raw_dir),
            save_snapshot("ebay", "browseapi", ebay, AT, raw_dir),
            save_snapshot("walmart", "crawlbase", walmart, AT, raw_dir)]
