import pytest

from pricepulse.analysis.analyzer import MarketAnalyzer
from pricepulse.domain.exceptions import InsufficientDataError
from pricepulse.domain.models import Condition
from tests.conftest import make_point


def test_iqr_removes_outliers():
    points = [make_point(p, i=i) for i, p in enumerate([95, 98, 100, 100, 102, 105, 99, 101, 1000, 1])]
    summary = MarketAnalyzer().analyze("x", points)
    assert summary.outliers_removed == 2
    assert summary.overall.max < 200 and summary.overall.min > 50


def test_statistics_on_total_price():
    points = [make_point(p, i=i, shipping=5) for i, p in enumerate([10, 20, 30, 40, 50])]
    stats = MarketAnalyzer().analyze("x", points).overall
    assert stats.median == 35 and stats.mean == 35 and stats.count == 5


def test_mode_on_rounded_prices():
    points = [make_point(p, i=i) for i, p in enumerate([19.99, 20.01, 20.2, 25, 30, 35])]
    assert MarketAnalyzer().analyze("x", points).overall.mode == 20


def test_used_prices_are_not_outliers_of_new():
    new = [make_point(100 + i, i=i) for i in range(10)]
    used = [make_point(60 + i, Condition.USED, source="ebay", i=i) for i in range(10)]
    summary = MarketAnalyzer().analyze("x", new + used, Condition.USED)
    assert summary.outliers_removed == 0
    assert summary.condition_stats_reliable
    assert summary.condition_factor == pytest.approx(64.5 / 104.5, abs=0.01)


def test_default_condition_factor_when_few_used():
    new = [make_point(100 + i, i=i) for i in range(10)]
    summary = MarketAnalyzer().analyze("x", new + [make_point(50, Condition.USED, source="ebay")], Condition.USED)
    assert summary.condition_factor == 0.65 and not summary.condition_stats_reliable


def test_insufficient_data():
    with pytest.raises(InsufficientDataError):
        MarketAnalyzer(min_listings=5).analyze("x", [make_point(10, i=i) for i in range(3)])


def test_majority_currency_is_kept():
    points = [make_point(10 + i, i=i) for i in range(6)] + [make_point(9, i=99, currency="EUR")]
    summary = MarketAnalyzer().analyze("x", points)
    assert summary.currency == "USD" and summary.n_used == 6


def test_summary_by_source():
    points = [make_point(10 + i, i=i) for i in range(5)] + [make_point(12 + i, source="ebay", i=i) for i in range(5)]
    assert set(MarketAnalyzer().analyze("x", points).by_source) == {"amazon", "ebay"}
