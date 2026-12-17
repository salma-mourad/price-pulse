"""Pipeline et recommandation sur des collectes au format réel des trois sources."""
import pandas as pd
import pytest

import collect
from pricepulse.domain.models import ProductQuery
from pricepulse.orchestrator.controller import PriceController
from pricepulse.pipeline.db import Database
from pricepulse.pipeline.exports import build_reference_profiles, marketplace_comparison
from pricepulse.pipeline.extract import extract_raw
from pricepulse.pipeline.load import load_batch, start_run
from pricepulse.pipeline.quality import run_quality_checks
from pricepulse.pipeline.transform import transform_listings
from pricepulse.providers import AmazonProvider, EbayProvider, WalmartProvider
from pricepulse.providers.snapshot import SnapshotIndex
from tests.fixtures.collections import ebay_items, write_collections


@pytest.fixture
def raw_dir(tmp_path):
    SnapshotIndex.clear()
    write_collections(tmp_path)
    yield tmp_path
    SnapshotIndex.clear()


def test_three_sources_are_transformed(raw_dir):
    extract = extract_raw(raw_dir)
    assert extract.counts_by_source == {"amazon": 12, "ebay": 16, "walmart": 10}
    result = transform_listings(extract.records)
    by_source = result.listings.groupby("source").size().to_dict()
    assert by_source == {"amazon": 12, "ebay": 14, "walmart": 10}  # 2 annonces eBay « pour pièces » rejetées
    assert set(result.listings["condition"]) == {"new", "used", "refurbished"}
    assert run_quality_checks(result.listings, result.raw_count, len(result.rejected), result.raw_by_source).passed


def test_load_keeps_one_watermark_per_source(raw_dir):
    extract = extract_raw(raw_dir)
    result = transform_listings(extract.records)
    db = Database("sqlite://").connect()
    start_run(db, extract)
    loaded = load_batch(db, extract, result)
    assert loaded.loaded_by_source == {"amazon": 12, "ebay": 14, "walmart": 10}
    assert {row[0] for row in db.query("SELECT source FROM etl.watermarks")} == {"amazon", "ebay", "walmart"}
    used = db.query("SELECT COUNT(*) FROM core.price_history WHERE source = 'ebay' AND condition = 'used'")[0][0]
    assert used == 8
    # relancer sur les mêmes fichiers ne charge rien
    again = extract_raw(raw_dir)
    start_run(db, again)
    assert load_batch(db, again, transform_listings(again.records)).rows_loaded == 0
    db.close()


def test_marketplace_comparison_and_profiles(raw_dir):
    extract = extract_raw(raw_dir)
    listings = transform_listings(extract.records).listings
    table = marketplace_comparison(listings)
    assert set(table["source"]) == {"amazon", "ebay", "walmart"}
    profiles = build_reference_profiles(extract.records, listings)
    assert set(profiles) == {"amazon", "ebay", "walmart"} and profiles["ebay"]["terms_signature"] != "catalogue"


def test_recommendation_uses_the_three_marketplaces(raw_dir):
    files = {p.name.split("_")[0]: p for p in raw_dir.iterdir()}
    controller = PriceController([AmazonProvider(snapshot_files=[files["amazon"]]),
                                  EbayProvider(snapshot_files=[files["ebay"]]),
                                  WalmartProvider(snapshot_files=[files["walmart"]])])
    report = controller.recommend(ProductQuery(description="Ninja air fryer"))
    assert {s.provider for s in report.sources if s.ok and s.listings} == {"amazon", "ebay", "walmart"}
    assert not any("simulée" in w for w in report.recommendation.warnings)


def test_collect_saves_one_file_per_source(tmp_path, monkeypatch):
    class LiveEbay(EbayProvider):
        def fetch_listings(self, product_name, limit=60):
            return ebay_items(product_name, n=4)

    monkeypatch.setattr(collect.config, "RAW_DIR", tmp_path)
    monkeypatch.setattr(collect, "make_provider", lambda name: LiveEbay(mode="live"))
    result = collect.collect_source("ebay", ["Yoga mat"], check=False)
    assert result["annonces"] == 4 and result["fichier"].endswith(".json.gz")
    records = extract_raw(tmp_path).records
    assert all(r["_source"] == "ebay" and r["search_term"] == "Yoga mat" for r in records)
