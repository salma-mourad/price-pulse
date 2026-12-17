import pytest

from pricepulse.pipeline.categorize import CATEGORIES, OTHER, categorize


@pytest.mark.parametrize("title, category", [
    ("Sony WH-1000XM5 Wireless Headphones", "Electronics - Audio"),
    ("iPhone 15 case clear", "Electronics - Mobile & Accessories"),
    ("Gaming chair ergonomic", "Electronics - Gaming"),
    ("Ninja air fryer 5 qt", "Home & Kitchen - Appliances"),
    ("Orthopedic dog bed", "Pet Supplies"),
    ("Something unclassifiable", OTHER),
])
def test_categorize(title, category):
    assert categorize(title) == category


def test_25_categories():
    assert len(CATEGORIES) == 25 and CATEGORIES[-1] == OTHER
