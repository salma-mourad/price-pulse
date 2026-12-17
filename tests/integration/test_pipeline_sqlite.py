"""Chargement incrémental et atomicité, testés sur SQLite (même code que pour PostgreSQL)."""
import pytest

from pricepulse.pipeline import load as load_module
from pricepulse.pipeline.db import Database
from pricepulse.pipeline.extract import ExtractResult
from pricepulse.pipeline.load import QualityGateError, load_batch, start_run
from pricepulse.pipeline.transform import transform_amazon
from tests.unit.test_amazon_provider import RAW


def batch(batch_id, day):
    records = [{**RAW, "asin": f"A{i}", "name": f"Acme yoga mat {i}", "collected_at": f"2026-02-0{day}T10:00:00",
                "_source_file": f"amazon_{day}.json"} for i in range(10)]
    records.append({**RAW, "asin": "BAD", "price": "3.4 Fl Oz (Pack of 1)", "rawPrice": 3.4,
                    "collected_at": f"2026-02-0{day}T10:00:00"})
    return ExtractResult(batch_id, [f"amazon_{day}.json"], records)


@pytest.fixture
def db():
    database = Database("sqlite://").connect()
    yield database
    database.close()


def count(db, table):
    return db.query(f"SELECT COUNT(*) FROM {table}")[0][0]


def test_incremental_load_and_history(db):
    first = batch("b1", 1)
    start_run(db, first)
    result = load_batch(db, first, transform_amazon(first.records))
    assert result.rows_loaded == 10 and count(db, "core.rejected_listings") == 1

    again = batch("b2", 1)  # mêmes fichiers relus : rien de nouveau
    start_run(db, again)
    assert load_batch(db, again, transform_amazon(again.records)).rows_loaded == 0

    later = batch("b3", 2)  # nouvelle collecte : les mêmes produits ont un nouveau prix historisé
    start_run(db, later)
    assert load_batch(db, later, transform_amazon(later.records)).rows_loaded == 10
    assert count(db, "core.products") == 10 and count(db, "core.price_history") == 20
    first_seen, last_seen = db.query("SELECT first_seen, last_seen FROM core.products WHERE listing_id = 'A0'")[0]
    assert first_seen.startswith("2026-02-01") and last_seen.startswith("2026-02-02")


def test_failed_quality_gate_rolls_back(db, monkeypatch):
    extract = batch("b1", 1)
    start_run(db, extract)
    monkeypatch.setattr(load_module, "run_sql_checks", lambda database: {"error_test": 3})
    with pytest.raises(QualityGateError):
        load_batch(db, extract, transform_amazon(extract.records))
    assert count(db, "core.price_history") == 0 and count(db, "raw.listings") == 0


def test_full_refresh(db):
    extract = batch("b1", 1)
    start_run(db, extract)
    load_batch(db, extract, transform_amazon(extract.records))
    extract2 = batch("b2", 1)
    start_run(db, extract2)
    assert load_batch(db, extract2, transform_amazon(extract2.records), full_refresh=True).rows_loaded == 10
