"""Orchestration du pipeline : extraction -> transformation -> qualité -> chargement -> exports."""
from __future__ import annotations

import json
import logging
import time
from dataclasses import dataclass, field
from typing import Optional

from pricepulse import config
from pricepulse.pipeline.db import Database
from pricepulse.pipeline.exports import build_reference_profiles, export_sql_analyses, export_tableau, save_json
from pricepulse.pipeline.extract import extract_raw
from pricepulse.pipeline.load import LoadResult, finish_run, load_batch, start_run
from pricepulse.pipeline.quality import run_quality_checks
from pricepulse.pipeline.transform import transform_listings
from pricepulse.monitoring.drift import DriftDetector

logger = logging.getLogger("pricepulse.pipeline")


class PipelineFailed(RuntimeError):
    pass


@dataclass
class PipelineSummary:
    batch_id: str
    raw_count: int
    valid: int
    rejected: int
    rejection_reasons: dict[str, int]
    quality_status: str
    load: Optional[LoadResult] = None
    raw_by_source: dict[str, int] = field(default_factory=dict)
    valid_by_source: dict[str, int] = field(default_factory=dict)
    durations: dict[str, float] = field(default_factory=dict)
    drift_status: dict[str, str] = field(default_factory=dict)


def run_pipeline(db_url: Optional[str] = config.DB_URL, full_refresh: bool = False, with_db: bool = True) -> PipelineSummary:
    durations: dict[str, float] = {}

    def step(name):
        durations[name] = round(time.perf_counter() - step.t0, 2)
        step.t0 = time.perf_counter()

    step.t0 = time.perf_counter()
    extract = extract_raw()
    step("extraction")
    transform = transform_listings(extract.records)
    step("transformation")
    report = run_quality_checks(transform.listings, transform.raw_count, len(transform.rejected), transform.raw_by_source)
    save_json(report.to_dict(), config.OUTPUT_DIR / "quality_report.json")
    step("qualite")
    summary = PipelineSummary(extract.batch_id, transform.raw_count, len(transform.listings), len(transform.rejected),
                              transform.rejection_reasons, report.to_dict()["status"], durations=durations,
                              raw_by_source=transform.raw_by_source,
                              valid_by_source={k: int(v) for k, v in transform.listings["source"].value_counts().items()})
    if not report.passed:
        raise PipelineFailed(f"contrôles bloquants en échec : {[c.name for c in report.blocking_failures]}")

    config.PROCESSED_DIR.mkdir(parents=True, exist_ok=True)
    transform.listings.to_csv(config.PROCESSED_LISTINGS, index=False, compression="gzip")
    transform.rejected.to_csv(config.REJECTED_LISTINGS, index=False)

    if with_db:
        db = Database(db_url).connect()
        try:
            start_run(db, extract)
            try:
                summary.load = load_batch(db, extract, transform, full_refresh=full_refresh)
            except Exception as exc:
                finish_run(db, extract.batch_id, "failed", str(exc), rows_valid=len(transform.listings),
                           rows_rejected=len(transform.rejected))
                raise
            finish_run(db, extract.batch_id, "success", "ok", summary.load, len(transform.listings), len(transform.rejected))
            if db.dialect == "postgres":
                export_sql_analyses(db)
        finally:
            db.close()
        step("chargement")

    export_tableau(transform.listings, transform.rejected)
    profiles = build_reference_profiles(extract.records, transform.listings)
    previous = json.loads(config.REFERENCE_PROFILE.read_text()) if config.REFERENCE_PROFILE.exists() else {}
    if "source" in previous:  # ancien format (une seule source)
        previous = {}
    drift_reports = {}
    for source, profile in profiles.items():
        reference = previous.get(source)
        if reference is None:
            summary.drift_status[source] = "référence créée"
        elif reference.get("source_file") == profile["source_file"]:
            summary.drift_status[source] = "pas de nouvelle collecte"
        elif reference.get("terms_signature") != profile["terms_signature"]:
            summary.drift_status[source] = "nouvelle référence (liste de produits différente)"
        else:  # nouvelle collecte de même périmètre : on la compare à la précédente
            src = transform.listings[(transform.listings["source"] == source)
                                     & (transform.listings["source_file"] == profile["source_file"])]
            drift = DriftDetector(reference).compare(src["price"].tolist(), profile["field_completeness"],
                                                     profile["rejection_rate"])
            drift_reports[source] = drift.to_dict()
            summary.drift_status[source] = drift.status
    if drift_reports:
        save_json(drift_reports, config.OUTPUT_DIR / "drift_report.json")
    save_json(profiles, config.REFERENCE_PROFILE)
    step("exports")
    return summary
