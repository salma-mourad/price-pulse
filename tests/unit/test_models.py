import pytest
from pydantic import ValidationError

from pricepulse.domain.models import Condition, PricePoint, ProductQuery


def test_currency_symbol_is_normalized():
    point = PricePoint(source="amazon", listing_id="A1", title="  Mug   blue ", price=9.999, currency="$")
    assert point.currency == "USD"
    assert point.title == "Mug blue"
    assert point.price == 10.0


@pytest.mark.parametrize("price", [0, -1, float("inf")])
def test_invalid_price_rejected(price):
    with pytest.raises(ValidationError):
        PricePoint(source="amazon", listing_id="A1", title="Mug", price=price)


def test_invalid_currency_rejected():
    with pytest.raises(ValidationError):
        PricePoint(source="amazon", listing_id="A1", title="Mug", price=5, currency="Fl")


def test_total_price_includes_shipping():
    point = PricePoint(source="ebay", listing_id="1", title="Mug", price=10, shipping_cost=4.99, condition=Condition.USED)
    assert point.total_price == 14.99


def test_price_point_is_immutable():
    point = PricePoint(source="amazon", listing_id="A1", title="Mug", price=5)
    with pytest.raises(ValidationError):
        point.price = 1


def test_margin_requires_cost():
    with pytest.raises(ValidationError):
        ProductQuery(description="yoga mat", min_margin=0.3)
    assert ProductQuery(description="yoga mat", unit_cost=10, min_margin=0.3).min_margin == 0.3


@pytest.mark.parametrize("description", ["", "  ", "ab", "x" * 301])
def test_description_bounds(description):
    with pytest.raises(ValidationError):
        ProductQuery(description=description)
