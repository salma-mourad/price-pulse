"""Tests de contrat entre modules (le « Contract Testing » des microservices).

Chaque équipe peut faire évoluer son module tant que ces contrats restent vrais :
- toutes les sources produisent des PricePoint conformes au schéma attendu par l'analyseur ;
- le MarketSummary de l'analyseur contient tout ce dont l'agent IA a besoin ;
- la sortie de l'agent respecte le schéma PriceRecommendation consommé par l'API.
"""
import json

from pricepulse.ai.pricing_agent import PricingAgent
from pricepulse.analysis.analyzer import MarketAnalyzer
from pricepulse.domain.models import MarketSummary, PricePoint, PriceRecommendation, ProductQuery
from pricepulse.providers.amazon import AmazonProvider
from pricepulse.providers.ebay import EbayProvider
from pricepulse.providers.walmart import WalmartProvider
from tests.unit.test_amazon_provider import RAW as AMAZON_RAW
from tests.unit.test_ebay_walmart import EBAY, WALMART

# champs de PricePoint lus par l'analyseur, l'agent et l'explicabilité
FIELDS_USED_DOWNSTREAM = {"source", "listing_id", "title", "price", "currency", "condition", "shipping_cost",
                          "bought_last_month", "url", "simulated", "category"}
REQUIRED_SCHEMA_FIELDS = {"source", "listing_id", "title", "price"}


def test_price_point_schema_is_stable():
    schema = PricePoint.model_json_schema()
    assert set(schema["required"]) == REQUIRED_SCHEMA_FIELDS
    assert FIELDS_USED_DOWNSTREAM <= set(schema["properties"])
    assert schema["properties"]["price"]["exclusiveMinimum"] == 0


def test_every_provider_honours_the_contract():
    samples = [(AmazonProvider(), AMAZON_RAW), (EbayProvider(), EBAY), (WalmartProvider(), WALMART)]
    for provider, raw in samples:
        point = provider.to_price_point(raw)
        assert isinstance(point, PricePoint)
        assert point.source == provider.name
        assert len(point.currency) == 3 and point.price > 0 and point.total_price >= point.price
        # aller-retour JSON : ce qui circule entre services se relit à l'identique
        assert PricePoint.model_validate_json(point.model_dump_json()) == point


def test_summary_contains_what_the_agent_needs():
    points = [PricePoint(source="amazon", listing_id=str(i), title="Acme mug", price=10 + i) for i in range(10)]
    summary = MarketAnalyzer().analyze("acme mug", points)
    agent_facts = PricingAgent()._facts(ProductQuery(description="acme mug"), summary,
                                        __import__("pricepulse.ai.personas", fromlist=["x"]).get_persona("optimizer"),
                                        summary.overall, True, 10, 20, 15, None, None)
    assert {"median", "q1", "q3", "p10", "p90", "n_used", "sources"} <= set(agent_facts["market"])
    json.dumps(agent_facts)  # les faits doivent être sérialisables pour être envoyés au LLM
    assert MarketSummary.model_validate_json(summary.model_dump_json()) == summary


def test_recommendation_schema_for_api():
    points = [PricePoint(source="amazon", listing_id=str(i), title="Acme mug", price=10 + i) for i in range(10)]
    rec = PricingAgent().recommend(ProductQuery(description="acme mug"), MarketAnalyzer().analyze("acme mug", points))
    payload = json.loads(rec.model_dump_json())
    assert PriceRecommendation.model_validate(payload) == rec
    assert {"recommended_price", "price_low", "price_high", "justification", "confidence"} <= set(payload)
