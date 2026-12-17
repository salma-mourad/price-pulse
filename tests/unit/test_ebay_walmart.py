import pytest

from pricepulse.domain.exceptions import InvalidListingError, MarketUnreachableError
from pricepulse.domain.models import Condition
from pricepulse.providers.crawlbase import CrawlbaseClient
from pricepulse.providers.ebay import EbayAuth, EbayProvider
from pricepulse.providers.walmart import WalmartProvider

# format renvoyé par l'API eBay Browse (item_summary/search)
EBAY = {"itemId": "v1|1|0", "title": "Pre-owned Acme blender", "price": {"value": "40.00", "currency": "USD"},
        "conditionId": "3000", "condition": "Used", "seller": {"feedbackPercentage": "98.5", "feedbackScore": 120},
        "shippingOptions": [{"shippingCostType": "FIXED", "shippingCost": {"value": "5.99", "currency": "USD"}}],
        "itemWebUrl": "https://www.ebay.com/itm/1"}
# format du scraper Crawlbase walmart-serp
WALMART = {"product_id": "5101854842", "title": "Acme blender", "price": "$30.00", "rating": 4.2, "reviews_count": 10,
           "sponsored": False}


def test_ebay_listing():
    point = EbayProvider().to_price_point(EBAY)
    assert point.condition == Condition.USED
    assert point.total_price == 45.99
    assert point.seller_rating == 98.5 and not point.simulated


@pytest.mark.parametrize("code, label, expected", [
    ("1000", "New", Condition.NEW), ("1500", "New other (see details)", Condition.NEW),
    ("2500", "Seller refurbished", Condition.REFURBISHED), ("2750", "Like New", Condition.USED),
    ("", "Excellent - Refurbished", Condition.REFURBISHED), ("", "Pre-Owned", Condition.USED),
    ("", "Mystery", Condition.UNKNOWN),
])
def test_ebay_conditions(code, label, expected):
    assert EbayProvider().to_price_point({**EBAY, "conditionId": code, "condition": label}).condition == expected


@pytest.mark.parametrize("change", [{"conditionId": "7000"}, {"conditionId": "", "condition": "For parts or not working"}])
def test_ebay_for_parts_is_not_comparable(change):
    with pytest.raises(InvalidListingError, match="pièces"):
        EbayProvider().to_price_point({**EBAY, **change})


class FakeTokenResponse:
    def __init__(self, status=200, token="tok-1", expires=7200):
        self.status_code, self._data = status, {"access_token": token, "expires_in": expires}

    def json(self):
        return self._data


class FakeTokenSession:
    def __init__(self, responses):
        self.responses, self.calls = list(responses), []

    def post(self, url, **kwargs):
        self.calls.append(kwargs)
        return self.responses.pop(0)


def test_ebay_token_is_cached_and_renewed():
    now = [0.0]
    session = FakeTokenSession([FakeTokenResponse(token="t1"), FakeTokenResponse(token="t2")])
    auth = EbayAuth("id", "secret", session=session, clock=lambda: now[0])
    assert auth.token() == "t1" and auth.token() == "t1" and len(session.calls) == 1
    assert session.calls[0]["data"]["grant_type"] == "client_credentials"
    now[0] = 7200  # le jeton a expiré
    assert auth.token() == "t2"


def test_ebay_missing_or_wrong_keys():
    with pytest.raises(MarketUnreachableError, match="clés eBay absentes"):
        EbayAuth("", "").token()
    with pytest.raises(MarketUnreachableError, match="refusées"):
        EbayAuth("id", "bad", session=FakeTokenSession([FakeTokenResponse(status=401)])).token()


class FakeHttp:
    def __init__(self, payload):
        self.payload, self.calls = payload, []

    def get_json(self, url, params=None, headers=None, timeout=None, max_retries=None):
        self.calls.append({"url": url, "params": params, "headers": headers})
        return self.payload


class FixedAuth:
    def token(self):
        return "tok"


def test_ebay_live_search_keeps_fixed_price_and_drops_seller_name():
    http = FakeHttp({"total": 1, "itemSummaries": [{**EBAY, "seller": {"username": "jdoe", "feedbackPercentage": "99"}}]})
    items = EbayProvider(mode="live", tool="api", auth=FixedAuth(), http_client=http).fetch_listings("blender", limit=10)
    assert http.calls[0]["params"]["filter"] == "buyingOptions:{FIXED_PRICE}"
    assert http.calls[0]["headers"]["Authorization"] == "Bearer tok"
    assert "username" not in items[0]["seller"]


def test_walmart_listing():
    point = WalmartProvider().to_price_point(WALMART)
    assert point.price == 30 and point.listing_id == "5101854842"
    assert point.url == "https://www.walmart.com/ip/5101854842" and not point.simulated


@pytest.mark.parametrize("variant", [
    {"usItemId": "123", "name": "Acme blender", "priceInfo": {"currentPrice": {"price": 30}}},
    {"name": "Acme blender", "url": "https://www.walmart.com/ip/acme-blender/123456789", "price": 30.0},
    {"id": "123", "title": "Acme blender", "price": {"price": "$30.00"}},
])
def test_walmart_accepts_format_variants(variant):
    assert WalmartProvider().to_price_point(variant).price == 30


def test_walmart_free_shipping_badge():
    point = WalmartProvider().to_price_point({**WALMART, "shippingPrice": 5.99, "fulfillmentBadge": "Free shipping"})
    assert point.shipping_cost == 0


class FakeCrawlbase(CrawlbaseClient):
    def __init__(self, body):
        super().__init__("walmart", token="x")
        self.body, self.urls = body, []

    def scrape(self, url, scraper, javascript=False, retries=None):
        self.urls.append((url, scraper, javascript))
        return self.body

    def fetch_html(self, url, javascript=False):  # jamais de réseau dans les tests
        self.urls.append((url, "html", javascript))
        raise MarketUnreachableError(self.provider, "page HTML indisponible (test)")


def test_walmart_live_uses_crawlbase():
    crawlbase = FakeCrawlbase({"query": "acme blender", "products": [WALMART]})
    items = WalmartProvider(mode="live", crawlbase=crawlbase).fetch_listings("acme blender")
    # page rendue par un navigateur d'abord ; trop peu d'annonces : la page simple est essayée en secours
    assert crawlbase.urls == [("https://www.walmart.com/search?q=acme+blender", "walmart-serp", True),
                              ("https://www.walmart.com/search?q=acme+blender", "walmart-serp", False)]
    assert items[0]["title"] == "Acme blender"


def test_walmart_unexpected_format():
    with pytest.raises(MarketUnreachableError, match="format walmart-serp inattendu"):
        WalmartProvider(mode="live", crawlbase=FakeCrawlbase({"error": "x"})).fetch_listings("acme")


def test_crawlbase_needs_token():
    with pytest.raises(MarketUnreachableError, match="jeton Crawlbase absent"):
        CrawlbaseClient("walmart", token="").scrape("https://www.walmart.com/search?q=x", "walmart-serp")


@pytest.mark.parametrize("payload, expected", [
    ({"pc_status": 200, "body": {"products": []}}, {"products": []}),
    ({"pc_status": 200, "body": '{"products": [1]}'}, {"products": [1]}),
])
def test_crawlbase_body_formats(payload, expected):
    client = CrawlbaseClient("walmart", token="x", http_client=FakeHttp(payload))
    assert client.scrape("https://x", "walmart-serp") == expected


def test_crawlbase_error_status():
    client = CrawlbaseClient("amazon", token="x", http_client=FakeHttp({"pc_status": 520, "body": {}}))
    with pytest.raises(MarketUnreachableError, match="520"):
        client.scrape("https://x", "amazon-serp")


def test_snapshot_mode_without_collection(tmp_path):
    with pytest.raises(MarketUnreachableError, match="collect.py"):
        EbayProvider(snapshot_files=[tmp_path / "ebay_absent.json.gz"]).search("blender")


# format du scraper Crawlbase ebay-serp
EBAY_SERP = {"item_id": "156078647276", "title": "Apple iPhone X 64GB Unlocked", "price": "$129.99",
             "shipping": "+$5.99 shipping", "condition": "Pre-Owned", "url": "https://www.ebay.com/itm/156078647276"}


def test_ebay_serp_listing():
    point = EbayProvider().to_price_point(EBAY_SERP)
    assert (point.listing_id, point.price, point.shipping_cost, point.condition) == ("156078647276", 129.99, 5.99,
                                                                                      Condition.USED)


@pytest.mark.parametrize("change, reason", [({"price": "$20.00 to $35.00"}, "fourchette"),
                                            ({"condition": "For parts or not working"}, "pièces"),
                                            ({"price": None}, "prix")])
def test_ebay_serp_rejects(change, reason):
    with pytest.raises(InvalidListingError, match=reason):
        EbayProvider().to_price_point({**EBAY_SERP, **change})


def test_ebay_serp_id_from_url_and_free_shipping():
    raw = {k: v for k, v in EBAY_SERP.items() if k != "item_id"}
    point = EbayProvider().to_price_point({**raw, "shipping": "Free shipping",
                                           "url": "https://www.ebay.com/itm/apple-iphone/156078647276?hash=x"})
    assert point.listing_id == "156078647276" and point.shipping_cost == 0


def test_ebay_live_with_crawlbase_buy_it_now_without_seller():
    class JsOnly(FakeCrawlbase):  # la page simple ne donne rien : le scraper JavaScript prend le relais
        def fetch_html(self, url, javascript=False):
            self.urls.append((url, "html", javascript))
            return "<html><body>rien</body></html>"

    crawlbase = JsOnly({"products": [{**EBAY_SERP, "seller": "someone"}, {"title": "Shop on eBay", "price": "$20"}]})
    items = EbayProvider(mode="live", tool="crawlbase", crawlbase=crawlbase).fetch_listings("iphone x")
    assert "LH_BIN=1" in crawlbase.urls[0][0] and crawlbase.urls[0][1:] == ("html", False)
    assert crawlbase.urls[1][1:] == ("ebay-serp", True)
    assert len(items) == 1 and "seller" not in items[0]


def test_unexpected_format_is_rejected_not_crashing():
    clean, rejected = WalmartProvider().clean_data([{**WALMART, "price": {"currentPrice": object()}}, WALMART])
    assert len(clean) == 1 and len(rejected) == 1


def test_ebay_simple_html_page_is_tried_first():
    class HtmlWorks(FakeCrawlbase):
        def fetch_html(self, url, javascript=False):
            self.urls.append((url, "html", javascript))
            return NEW_LAYOUT

    crawlbase = HtmlWorks({})
    items = EbayProvider(mode="live", tool="crawlbase", crawlbase=crawlbase).fetch_listings("airpods")
    assert len(items) == 1 and [u[1] for u in crawlbase.urls] == ["html"]  # pas de page JavaScript (coûteuse)


def test_walmart_serp_real_format():
    raw = {"position": 1, "title": "Pre-Owned Apple AirPods Pro 2 In-Ear Headphones",
           "link": "https://www.walmart.com/ip/AirPods-Pro-2nd-generation/5689919121?conditionGroupCode=3",
           "price": {"currentPrice": "$271.99", "rawPrice": "271.99", "originalPrice": "", "currency": "$"},
           "reviewsCount": "356", "ratings": "4 out of 5 stars", "shippingMessage": "Free shipping, arrives Fri"}
    point = WalmartProvider().to_price_point(raw)
    assert (point.listing_id, point.price, point.condition, point.product_rating, point.reviews_count) == \
        ("5689919121", 271.99, Condition.USED, 4.0, 356)


def test_amazon_renewed_is_refurbished():
    from pricepulse.providers.amazon import AmazonProvider
    from tests.unit.test_amazon_provider import RAW
    assert AmazonProvider().to_price_point({**RAW, "name": "Apple AirPods Pro (Renewed)"}).condition == Condition.REFURBISHED


def test_walmart_keeps_simple_page_when_javascript_fails():
    class JsFails(FakeCrawlbase):
        def scrape(self, url, scraper, javascript=False, retries=None):
            if javascript:
                raise MarketUnreachableError("walmart", "HTTP 520")
            return {"products": [WALMART]}


    assert len(WalmartProvider(mode="live", crawlbase=JsFails({})).fetch_listings("acme")) == 1


def test_ebay_reports_both_failures():
    class AllFail(FakeCrawlbase):
        def scrape(self, url, scraper, javascript=False, retries=None):
            raise MarketUnreachableError("ebay", "HTTP 520")

    with pytest.raises(MarketUnreachableError, match="HTML simple.*javascript"):
        EbayProvider(mode="live", tool="crawlbase", crawlbase=AllFail({})).fetch_listings("x")


OLD_LAYOUT = """<ul><li class="s-item"><div class="s-item__wrapper">
<a href="https://www.ebay.com/itm/123456789012?hash=x"><div class="s-item__title"><span>New Listing</span>Apple AirPods Pro 2</div></a>
<span class="SECONDARY_INFO">Pre-Owned</span><span class="s-item__price">$129.99</span>
<span class="s-item__shipping">+$5.99 shipping</span></div></li>
<li class="s-item"><a href="https://ebay.com/itm/123456"><div class="s-item__title">Shop on eBay</div></a>
<span class="s-item__price">$20.00</span></li></ul>"""
NEW_LAYOUT = """<ul><li class="s-card"><a href="https://www.ebay.com/itm/apple-airpods/987654321098?x=1">
<div class="s-card__title"><span>Apple AirPods Pro 2 USB-C</span></div></a>
<div class="s-card__subtitle"><span>Brand New · Apple</span></div><span class="s-card__price">$189.00</span>
<div class="s-card__attribute-row"><span>Free delivery</span></div></li></ul>"""


@pytest.mark.parametrize("html, expected", [
    (OLD_LAYOUT, ("123456789012", "Apple AirPods Pro 2", 129.99, Condition.USED, 5.99)),
    (NEW_LAYOUT, ("987654321098", "Apple AirPods Pro 2 USB-C", 189.0, Condition.NEW, 0.0)),
])
def test_ebay_html_layouts(html, expected):
    from pricepulse.providers.ebay_html import parse_search_page
    items = parse_search_page(html)
    assert len(items) == 1
    point = EbayProvider().to_price_point(items[0])
    assert (point.listing_id, point.title, point.price, point.condition, point.shipping_cost) == expected


EBAY_SERP_JS = {"title": "\n  Apple AirPods Pro 2 Brand NewOpens in a new window or tab\n ", "subTitles": ["Brand New"],
                "price": {"current": {"from": "$44.95", "to": "$44.95"}, "trendingPrice": "$44.95"},
                "shippingMessage": "+$10.20 delivery", "url": "https://www.ebay.com/itm/128246617699?_skw=x"}


@pytest.mark.parametrize("subtitles, expected", [(["Brand New"], Condition.NEW), (["Pre-Owned"], Condition.USED),
                                                 (["CASE ONLY. NO EARBUDS", "Very Good - Refurbished"], Condition.REFURBISHED),
                                                 (["Open Box"], Condition.NEW)])
def test_ebay_serp_javascript_format(subtitles, expected):
    point = EbayProvider().to_price_point({**EBAY_SERP_JS, "subTitles": subtitles})
    assert (point.listing_id, point.title, point.price, point.shipping_cost, point.condition) == \
        ("128246617699", "Apple AirPods Pro 2 Brand New", 44.95, 10.2, expected)


def test_ebay_serp_variant_range_rejected():
    with pytest.raises(InvalidListingError, match="fourchette"):
        EbayProvider().to_price_point({**EBAY_SERP_JS, "price": {"current": {"from": "$34.99", "to": "$68.99"}}})


SU_LAYOUT = """<div class="s-clipped"><li class="su-item-card s-item-card" data-listingid="2500219655424533">
<a href="https://ebay.com/itm/123456?x=1">x</a><a class="su-link su-item-card__title"><span>Shop on eBay</span></a>
<span class="su-item-card__price">$20.00</span></li></div>
<li class="su-item-card s-item-card" data-listingid="389373091712">
<a href="https://www.ebay.com/itm/389373091712?itmmeta=1"><img src="https://i.ebayimg.com/a.jpg"></a>
<a class="su-link su-item-card__title" href="https://www.ebay.com/itm/389373091712?itmmeta=1">
<span class="su-styled-text default clamped">Apple Airpods Pro 2 Wireless Earbuds - USB-C MTJV3LL/A</span></a>
<div class="su-item-card__subtitle"><span class="su-styled-text secondary small clamped">Good - Refurbished</span></div>
<div class="su-item-card__price-container"><span class="su-styled-text primary bold medium su-item-card__price">$99.99</span></div>
<div class="su-card-container__attributes__primary"><span class="su-styled-text primary default">Buy It Now</span>
<span class="su-styled-text primary default">+$6.99 delivery</span></div>
<div class="su-card-container__attributes__secondary"><span class="su-styled-text default">seller 100% positive</span></div></li>"""


def test_ebay_html_layout_december_2026():
    from pricepulse.providers.ebay_html import parse_search_page
    items = parse_search_page(SU_LAYOUT)
    assert len(items) == 1 and "seller" not in items[0]
    point = EbayProvider().to_price_point(items[0])
    assert (point.listing_id, point.price, point.shipping_cost, point.condition) == ("389373091712", 99.99, 6.99,
                                                                                      Condition.REFURBISHED)
