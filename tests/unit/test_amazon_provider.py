import gzip
import json

import pytest

from pricepulse.domain.exceptions import InvalidListingError, MarketUnreachableError
from pricepulse.providers.amazon import AmazonProvider

RAW = {"name": "Roku Streaming Stick HD", "price": "$15.99", "rawPrice": 15.99, "currency": "$",
       "customerReview": "4.7 out of 5 stars", "customerReviewCount": "12902", "asin": "B0DXXYS4BJ",
       "boughtInfo": "10K+ bought in past month", "isPrime": True, "source_domain": "amazon.com",
       "collected_at": "2026-02-02T18:59:19"}


def test_valid_listing():
    point = AmazonProvider().to_price_point(RAW)
    assert (point.price, point.currency, point.product_rating, point.reviews_count) == (15.99, "USD", 4.7, 12902)
    assert point.bought_last_month == 10000 and point.is_prime and not point.simulated
    assert point.category == "Electronics - TV & Video"


@pytest.mark.parametrize("change, reason", [
    ({"price": "3.4 Fl Oz (Pack of 1)", "rawPrice": 3.4}, "mal formaté"),
    ({"price": "$0.00", "rawPrice": 0}, "prix nul"),
    ({"price": "", "rawPrice": None}, "prix absent"),
    ({"asin": ""}, "ASIN"),
    ({"price": "$15.99", "rawPrice": 19.99}, "incohérent"),
])
def test_invalid_listings_are_rejected(change, reason):
    with pytest.raises(InvalidListingError, match=reason):
        AmazonProvider().to_price_point({**RAW, **change})


def test_clean_data_separates_rejects_and_duplicates():
    provider = AmazonProvider()
    clean, rejected = provider.clean_data([RAW, RAW, {**RAW, "asin": "B2", "price": "Kit", "rawPrice": None}])
    assert len(clean) == 1
    assert sorted(r["reason"].split(" :")[0] for r in rejected) == ["doublon", "prix mal formaté"]


def test_snapshot_search(tmp_path):
    products = [{**RAW, "asin": f"A{i}", "name": f"Acme yoga mat {i}"} for i in range(5)]
    products.append({**RAW, "asin": "Z", "name": "Garden hose"})
    path = tmp_path / "amazon_test.json.gz"
    with gzip.open(path, "wt") as handle:
        json.dump({"products": products}, handle)
    result = AmazonProvider(mode="snapshot", snapshot_files=[path]).search("yoga mat")
    assert len(result.listings) == 5
    assert all("yoga" in p.title.lower() for p in result.listings)


def test_live_without_token_is_unreachable():
    with pytest.raises(MarketUnreachableError, match="jeton"):
        AmazonProvider(mode="live", token="").fetch_listings("mug")


def test_missing_snapshot_is_unreachable(tmp_path):
    provider = AmazonProvider(mode="snapshot", snapshot_files=[tmp_path / "absent.json"])
    with pytest.raises(MarketUnreachableError):
        provider.search("mug")


def test_live_page_without_prices_is_requested_again():
    class Pages:
        def __init__(self):
            self.calls = 0

        def scrape(self, url, scraper, javascript=False, retries=None):
            self.calls += 1
            priced = self.calls == 2
            return {"products": [{**RAW, "asin": f"A{i}", "price": "$15.99" if priced else ""} for i in range(4)]}

    pages = Pages()
    items = AmazonProvider(mode="live", crawlbase=pages).fetch_listings("roku")
    assert pages.calls == 2 and all(p["price"] for p in items)
