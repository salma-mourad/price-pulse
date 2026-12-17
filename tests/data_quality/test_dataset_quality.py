"""Audit qualité des données réelles, repris de l'audit manuel du projet (Rapport QE) et automatisé.

Ces tests lisent les fichiers produits par `python run_pipeline.py` ; ils sont ignorés
si le pipeline n'a pas encore été lancé.
"""
import gzip
import json

import pandas as pd
import pytest

from pricepulse import config
from pricepulse.pipeline.categorize import OTHER

pytestmark = pytest.mark.data

if not config.PROCESSED_LISTINGS.exists():
    pytest.skip("lancer d'abord python run_pipeline.py", allow_module_level=True)


@pytest.fixture(scope="module")
def listings():
    return pd.read_csv(config.PROCESSED_LISTINGS, low_memory=False)


@pytest.fixture(scope="module")
def rejected():
    return pd.read_csv(config.REJECTED_LISTINGS)


def test_raw_files_are_valid_json():
    files = sorted(config.RAW_DIR.glob("amazon_*.json*"))
    assert files
    for path in files:
        with gzip.open(path, "rt") if path.suffix == ".gz" else open(path) as handle:
            payload = json.load(handle)
        assert payload["products"] and payload["total_count"] == len(payload["products"])


def test_no_duplicates(listings):
    assert not listings.duplicated(["source", "listing_id", "collected_at"]).any()


def test_prices_are_numeric_and_positive(listings):
    # l'audit initial avait trouvé 756 « prix » textuels (ex. « 3.4 Fl Oz ») et 137 prix à 0
    assert pd.api.types.is_numeric_dtype(listings["price"])
    assert (listings["price"] > 0).all()


def test_ratings_between_0_and_5(listings):
    ratings = listings["product_rating"].dropna()
    assert ratings.between(0, 5).all()


def test_text_prices_were_rejected_not_converted(rejected):
    assert (rejected["reason"] == "prix mal formaté").sum() > 0
    assert rejected["price_text"].astype(str).str.contains("Fl Oz").any()


def test_categorization_rate(listings):
    rate = (listings["category"] != OTHER).mean()
    # 65,7 % dans la première version (catalogue Amazon de février)
    assert rate > 0.80, f"taux de catégorisation {rate:.1%} (65,7 % dans la première version)"
    assert listings["category"].nunique() == 25


def test_report_figures_are_consistent(listings):
    # cohérence entre le rapport qualité et les données (équivalent de « test_report_accuracy »)
    report = json.loads((config.OUTPUT_DIR / "quality_report.json").read_text())
    reported = next(c for c in report["checks"] if c["name"] == "error_dataset_non_vide")["value"]
    assert reported == len(listings)


def test_every_raw_file_has_a_known_source():
    from pricepulse.providers.factory import ProviderFactory
    from pricepulse.providers.snapshot import snapshot_files, source_of

    for path in snapshot_files():
        assert source_of(path) in ProviderFactory.available(), path.name


def test_no_simulated_listing(listings):
    # depuis décembre 2026, toutes les sources sont des collectes réelles
    assert set(listings["source"]) <= {"amazon", "ebay", "walmart"}


def test_total_price_includes_shipping(listings):
    assert ((listings["total_price"] - listings["price"] - listings["shipping_cost"]).abs() < 0.011).all()


def test_conditions_are_known(listings):
    assert set(listings["condition"]) <= {"new", "used", "refurbished", "unknown"}
