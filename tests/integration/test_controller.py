import pytest

from pricepulse.domain.exceptions import InsufficientDataError, MarketUnreachableError
from pricepulse.domain.models import ProductQuery
from pricepulse.orchestrator.controller import PriceController
from tests.conftest import InMemoryProvider, market_listings

QUERY = ProductQuery(description="Acme wireless headphones X100", persona="optimizer")


def test_end_to_end_report(providers):
    report = PriceController(providers).recommend(QUERY)
    rec = report.recommendation
    assert 85 < rec.recommended_price < 110
    assert rec.price_low <= rec.recommended_price <= rec.price_high
    assert report.market.n_raw == 64 and report.market.n_relevant == 60  # accessoires et hors-sujet retirés
    assert any("accessoire" in w for w in rec.warnings)
    assert {s.provider for s in report.sources if s.ok} == {"amazon", "ebay"}
    assert {"collecte", "analyse", "agent", "total"} <= set(report.timings_ms)
    assert any(f.name == "Position dans le marché" for f in report.explanation.factors)


def test_one_source_down_does_not_stop_the_system(providers):
    report = PriceController(providers + [InMemoryProvider("walmart", [], fail=True)]).recommend(QUERY)
    down = [s for s in report.sources if not s.ok]
    assert [s.provider for s in down] == ["walmart"] and "panne" in down[0].error


def test_all_sources_down():
    controller = PriceController([InMemoryProvider("a", [], fail=True), InMemoryProvider("b", [], fail=True)])
    with pytest.raises(MarketUnreachableError):
        controller.recommend(QUERY)


def test_selected_marketplaces_only(providers):
    report = PriceController(providers).recommend(QUERY.model_copy(update={"marketplaces": ["ebay"]}))
    assert [s.provider for s in report.sources] == ["ebay"]


def test_no_relevant_listing():
    controller = PriceController([InMemoryProvider("amazon", market_listings("amazon", title="Garden hose 50 ft"))])
    with pytest.raises(InsufficientDataError):
        controller.recommend(QUERY)


def test_report_is_deterministic(providers):
    controller = PriceController(providers)
    first, second = controller.recommend(QUERY), controller.recommend(QUERY)
    assert first.recommendation == second.recommendation
