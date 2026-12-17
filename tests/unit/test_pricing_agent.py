import pytest

from pricepulse.ai.llm import LLMClient
from pricepulse.ai.pricing_agent import PricingAgent, charm_price
from pricepulse.analysis.analyzer import MarketAnalyzer
from pricepulse.domain.models import Condition, ProductQuery, SellerPersona
from tests.conftest import make_point


@pytest.fixture
def summary():
    points = [make_point(80 + 2 * i, i=i) for i in range(21)]  # 80 ... 120
    return MarketAnalyzer().analyze("acme", points)


class FixedLLM(LLMClient):
    name = "fixed"

    def __init__(self, answer):
        self.answer = answer

    def complete_json(self, system, user):
        if isinstance(self.answer, Exception):
            raise self.answer
        return self.answer


def recommend(summary, llm=None, **query):
    return PricingAgent(llm).recommend(ProductQuery(description="acme widget", **query), summary)


def test_personas_are_ordered(summary):
    prices = {p: recommend(summary, persona=p).recommended_price for p in SellerPersona}
    assert prices[SellerPersona.FAST_SALE] < prices[SellerPersona.OPTIMIZER] < prices[SellerPersona.MAX_PROFIT]


def test_price_within_band(summary):
    for persona in SellerPersona:
        rec = recommend(summary, persona=persona)
        assert rec.price_low <= rec.recommended_price <= rec.price_high
        assert str(rec.recommended_price).replace(".", ",") in rec.justification.replace(".", ",")


def test_cost_floor_is_respected(summary):
    rec = recommend(summary, persona="fast_sale", unit_cost=80, min_margin=0.25)
    assert rec.recommended_price >= 100 and rec.feasible


def test_valid_llm_answer_is_used(summary):
    rec = recommend(summary, FixedLLM({"recommended_price": 101.5, "justification": "ok", "key_factors": ["a"]}))
    assert rec.recommended_price == 101.5 and rec.llm_used and rec.justification == "ok"


def test_out_of_range_llm_price_is_ignored(summary):
    rec = recommend(summary, FixedLLM({"recommended_price": 9999, "justification": "trust me"}))
    assert rec.recommended_price <= rec.price_high and not rec.llm_used
    assert any("hors de la fourchette" in w for w in rec.warnings)


def test_used_condition_lowers_price():
    points = [make_point(100 + i, i=i) for i in range(10)]
    summary = MarketAnalyzer().analyze("acme", points, Condition.USED)
    new = recommend(MarketAnalyzer().analyze("acme", points), persona="optimizer").recommended_price
    used = PricingAgent().recommend(ProductQuery(description="acme", condition="used"), summary).recommended_price
    assert used < new * 0.75


def test_charm_price():
    assert charm_price(24.37, 20, 30) == 23.99
    assert charm_price(24.70, 20, 30) == 24.99
    assert charm_price(20.30, 20.25, 30) == 20.3  # 19.99 sortirait de la fourchette
