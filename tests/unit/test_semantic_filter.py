from pricepulse.ai.semantic_filter import SemanticFilter
from tests.conftest import make_point


def kept(query, titles, **kwargs):
    points = [make_point(10, i=i, title=t) for i, t in enumerate(titles)]
    return [d.point.title for d in SemanticFilter().filter(query, points, **kwargs) if d.kept]


def test_accessories_are_removed():
    titles = ["Sony WH-1000XM5 Wireless Headphones", "Headphone Extension Cable for Sony headphones",
              "Replacement Ear Pads Cushions for Sony WH-1000XM5", "Case for Sony WH-1000XM5 headphones"]
    assert kept("Sony WH-1000XM5 headphones", titles) == ["Sony WH-1000XM5 Wireless Headphones"]


def test_bundled_extras_are_not_accessories():
    assert kept("yoga mat", ["Non Slip Yoga Mat with Carrying Strap for Home Workout"])


def test_model_reference_must_match():
    titles = ["Sony WH-1000XM5 Wireless Headphones", "Sony WH-CH720N Wireless Headphones"]
    assert kept("Sony WH-1000XM5 wireless headphones", titles) == ["Sony WH-1000XM5 Wireless Headphones"]


def test_unrelated_products_are_removed():
    assert kept("ninja air fryer", ["Garden hose 50 ft", "Ninja Air Fryer Pro 4-in-1"]) == ["Ninja Air Fryer Pro 4-in-1"]


def test_relaxed_threshold_when_too_few_matches():
    titles = ["Ninja Air Fryer Max XL"] + [f"Cosori air fryer {i} qt" for i in range(5)]
    assert len(kept("ninja air fryer", titles)) == 1
    assert len(kept("ninja air fryer", titles, min_keep=5)) == 6
