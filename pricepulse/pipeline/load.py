"""Étape 4 : chargement incrémental et historisé dans PostgreSQL.

- Watermark : pour chaque source, on mémorise la date de collecte la plus récente déjà
  chargée (etl.watermarks). À l'exécution suivante, seules les annonces plus récentes sont
  chargées : relancer le pipeline sur les mêmes fichiers ne duplique rien.
- Historisation : core.price_history garde une ligne par produit et par date de
  collecte ; core.products garde la fiche produit (première et dernière observation).
- Atomicité : tout le chargement et les contrôles SQL sont dans une seule transaction.
  Si un contrôle bloquant échoue, rien n'est enregistré.
"""
from __future__ import annotations

import math
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any, Optional

import pandas as pd

from pricepulse import config
from pricepulse.pipeline.db import Database
from pricepulse.pipeline.extract import ExtractResult
from pricepulse.pipeline.transform import TransformResult
from pricepulse.providers.factory import ProviderFactory


class QualityGateError(RuntimeError):
    """Un contrôle qualité bloquant a échoué : le lot est annulé."""


@dataclass
class LoadResult:
    batch_id: str
    rows_loaded: int
    products_upserted: int
    raw_rows: int
    rejected_rows: int
    watermark_from: Optional[datetime]
    watermark_to: Optional[datetime]
    sql_checks: dict[str, int] = field(default_factory=dict)
    loaded_by_source: dict[str, int] = field(default_factory=dict)


def _none(value: Any) -> Any:
    if value is None or value is pd.NA or value is pd.NaT:
        return None
    if isinstance(value, float) and math.isnan(value):
        return None
    if isinstance(value, pd.Timestamp):
        return value.to_pydatetime()
    if hasattr(value, "item") and not isinstance(value, (str, bytes)):
        return value.item()
    return value


def _to_utc(value: Any) -> Optional[datetime]:
    if value is None:
        return None
    if isinstance(value, str):
        value = datetime.fromisoformat(value)
    return value if value.tzinfo else value.replace(tzinfo=timezone.utc)


def apply_schema(db: Database) -> None:
    folder = "postgres" if db.dialect == "postgres" else "sqlite"
    db.run_script((config.SQL_DIR / folder / "schema.sql").read_text(encoding="utf-8"))


def apply_views(db: Database) -> None:
    if db.dialect == "postgres":
        db.run_script((config.SQL_DIR / "postgres" / "views.sql").read_text(encoding="utf-8"))


def run_sql_checks(db: Database) -> dict[str, int]:
    results = {}
    for path in sorted((config.SQL_DIR / "quality").glob("*.sql")):
        results[path.stem] = int(db.query(path.read_text(encoding="utf-8"))[0][0])
    return results


def start_run(db: Database, extract: ExtractResult) -> None:
    with db.transaction():
        apply_schema(db)
        db.execute(
            "INSERT INTO etl.pipeline_runs (batch_id, started_at, status, files, rows_extracted) VALUES (%s, %s, %s, %s, %s)",
            (extract.batch_id, datetime.now(timezone.utc), "running", ", ".join(extract.files), len(extract.records)),
        )


def finish_run(db: Database, batch_id: str, status: str, message: str, result: Optional[LoadResult] = None,
               rows_valid: Optional[int] = None, rows_rejected: Optional[int] = None) -> None:
    with db.transaction():
        db.execute(
            """UPDATE etl.pipeline_runs
               SET finished_at = %s, status = %s, message = %s, rows_valid = %s, rows_rejected = %s,
                   rows_loaded = %s, watermark_from = %s, watermark_to = %s
               WHERE batch_id = %s""",
            (
                datetime.now(timezone.utc), status, message[:2000], rows_valid, rows_rejected,
                result.rows_loaded if result else None,
                result.watermark_from if result else None,
                result.watermark_to if result else None,
                batch_id,
            ),
        )


def load_batch(db: Database, extract: ExtractResult, transform: TransformResult, full_refresh: bool = False) -> LoadResult:
    """Charge le lot dans une seule transaction ; chaque source a son propre watermark."""
    batch_id = extract.batch_id
    providers = {}
    with db.transaction():
        if full_refresh:
            for table in ("core.price_history", "core.products", "raw.listings", "core.rejected_listings", "etl.watermarks"):
                db.execute(f"DELETE FROM {table}")

        sources = sorted(set(transform.raw_by_source) | set(transform.listings["source"].unique()))
        watermarks: dict[str, Optional[datetime]] = {}
        for source in sources:
            row = db.query("SELECT last_collected_at FROM etl.watermarks WHERE source = %s", (source,))
            watermarks[source] = _to_utc(row[0][0]) if row else None

        def is_new(source: str, collected) -> bool:
            mark = watermarks.get(source)
            return mark is None or (collected is not None and collected > mark)

        listings = transform.listings
        new = listings[[is_new(s, c) for s, c in zip(listings["source"], listings["collected_at"])]] \
            if not listings.empty else listings
        rejected = transform.rejected
        if not rejected.empty:
            rejected = rejected[[is_new(s, None if pd.isna(c) else c) or watermarks.get(s) is None
                                 for s, c in zip(rejected["source"], rejected["collected_at"])]]

        # 1. copie brute des annonces du lot
        raw_rows = []
        for record in extract.records:
            source = record.get("_source", "amazon")
            collected = _to_utc(record.get("collected_at")) if record.get("collected_at") else None
            if watermarks.get(source) is not None and not is_new(source, collected):
                continue
            if source not in providers:
                providers[source] = ProviderFactory.create(source, mode="snapshot")
            payload = {k: v for k, v in record.items() if not k.startswith("_")}
            raw_rows.append((batch_id, source, providers[source].raw_listing_id(record), record.get("_source_file"),
                             collected, db.json_param(payload)))
        db.executemany(
            "INSERT INTO raw.listings (batch_id, source, listing_id, source_file, collected_at, payload) "
            "VALUES (%s, %s, %s, %s, %s, %s)",
            raw_rows,
        )

        # 2. fiches produit (mise à jour du titre, de la catégorie et des dates d'observation)
        products = (
            new.sort_values("collected_at")
            .groupby(["source", "listing_id"], as_index=False)
            .agg(title=("title", "last"), category=("category", "last"), url=("url", "last"),
                 image_url=("image_url", "last"), first_seen=("collected_at", "min"), last_seen=("collected_at", "max"))
        )
        db.executemany(
            """INSERT INTO core.products AS p (source, listing_id, title, category, url, image_url, first_seen, last_seen)
               VALUES (%s, %s, %s, %s, %s, %s, %s, %s)
               ON CONFLICT (source, listing_id) DO UPDATE SET
                   title = EXCLUDED.title,
                   category = EXCLUDED.category,
                   url = EXCLUDED.url,
                   image_url = EXCLUDED.image_url,
                   first_seen = CASE WHEN EXCLUDED.first_seen < p.first_seen
                                     THEN EXCLUDED.first_seen ELSE p.first_seen END,
                   last_seen = CASE WHEN EXCLUDED.last_seen > p.last_seen
                                    THEN EXCLUDED.last_seen ELSE p.last_seen END""",
            [tuple(_none(v) for v in r) for r in products[
                ["source", "listing_id", "title", "category", "url", "image_url", "first_seen", "last_seen"]
            ].itertuples(index=False)],
        )

        # 3. historique des prix
        history_columns = ["source", "listing_id", "collected_at", "condition", "price", "shipping_cost", "currency",
                           "product_rating", "reviews_count", "seller_rating", "bought_last_month", "is_prime",
                           "sponsored", "free_shipping", "search_term", "relevant"]
        db.executemany(
            f"""INSERT INTO core.price_history ({", ".join(history_columns)}, batch_id)
                VALUES ({", ".join(["%s"] * (len(history_columns) + 1))})
                ON CONFLICT (source, listing_id, collected_at) DO NOTHING""",
            [tuple(_none(v) for v in r) + (batch_id,) for r in new[history_columns].itertuples(index=False)],
        )

        # 4. annonces rejetées (traçabilité du nettoyage)
        db.executemany(
            "INSERT INTO core.rejected_listings (batch_id, source, listing_id, title, price_text, reason, source_file) "
            "VALUES (%s, %s, %s, %s, %s, %s, %s)",
            [(batch_id, r.source, _none(r.listing_id), _none(r.title),
              None if _none(r.price_text) is None else str(r.price_text), r.reason, _none(r.source_file))
             for r in rejected.itertuples(index=False)],
        )

        # 5. contrôles : aucune perte ni duplication, puis contrôles SQL
        loaded = int(db.query("SELECT COUNT(*) FROM core.price_history WHERE batch_id = %s", (batch_id,))[0][0])
        if loaded != len(new):
            raise QualityGateError(f"{len(new)} lignes attendues, {loaded} chargées pour le lot {batch_id}")
        checks = run_sql_checks(db)
        failed = {name: value for name, value in checks.items() if name.startswith("error_") and value > 0}
        if failed:
            raise QualityGateError(f"contrôles SQL bloquants en échec : {failed}")

        # 6. watermarks (un par source) et vues
        new_watermarks = {}
        for source, group in new.groupby("source"):
            mark = group["collected_at"].max().to_pydatetime()
            new_watermarks[source] = mark
            if db.dialect == "postgres":
                db.execute(
                    """INSERT INTO etl.watermarks (source, last_collected_at, updated_at) VALUES (%s, %s, now())
                       ON CONFLICT (source) DO UPDATE SET last_collected_at = EXCLUDED.last_collected_at, updated_at = now()""",
                    (source, mark),
                )
            else:
                db.execute("INSERT OR REPLACE INTO etl.watermarks (source, last_collected_at) VALUES (%s, %s)",
                           (source, mark))
        apply_views(db)

    loaded_by_source = new["source"].value_counts().to_dict() if not new.empty else {}
    previous = [m for m in watermarks.values() if m is not None]
    return LoadResult(batch_id, loaded, len(products), len(raw_rows), len(rejected),
                      min(previous) if previous else None, max(new_watermarks.values()) if new_watermarks else None,
                      checks, {k: int(v) for k, v in loaded_by_source.items()})
