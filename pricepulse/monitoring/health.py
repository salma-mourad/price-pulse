"""Générateur de rapport de santé (« Health Report »).

Vérifie que chaque brique fonctionne : sources (temps de réponse, nombre d'annonces,
complétude des champs critiques), fraîcheur des données, modèle, base PostgreSQL.
Le rapport est renvoyé par l'API (GET /health/report) et peut être enregistré en
JSON et en Markdown (python health_report.py).
"""
from __future__ import annotations

import json
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Optional

from pricepulse import config
from pricepulse.domain.exceptions import MarketUnreachableError
from pricepulse.providers.base import MarketProvider

PROBE_QUERIES = ("wireless earbuds", "yoga mat", "air fryer")
CRITICAL_COMPLETENESS = 0.5


class HealthReportGenerator:
    def __init__(self, providers: list[MarketProvider], db_url: Optional[str] = None, model_loaded: bool = False):
        self.providers = providers
        self.db_url = db_url
        self.model_loaded = model_loaded

    def _probe_provider(self, provider: MarketProvider) -> dict[str, Any]:
        raw_all, prices, latencies, rejected = [], [], [], 0
        try:
            for query in PROBE_QUERIES:
                start = time.perf_counter()
                raw = provider.fetch_listings(query, limit=40)
                latencies.append((time.perf_counter() - start) * 1000)
                clean, rej = provider.clean_data(raw)
                raw_all.extend(raw)
                rejected += len(rej)
                prices.extend(p.price for p in clean)
        except MarketUnreachableError as exc:
            return {"provider": provider.name, "status": "down", "error": exc.reason, "simulated": provider.simulated}
        completeness = provider.schema_completeness(raw_all)
        result: dict[str, Any] = {
            "provider": provider.name, "status": "up", "mode": provider.mode, "simulated": provider.simulated,
            "latency_ms_avg": round(sum(latencies) / len(latencies), 1),
            "listings_raw": len(raw_all), "listings_valid": len(prices),
            "rejection_rate": round(rejected / len(raw_all), 4) if raw_all else None,
            "field_completeness": completeness,
        }
        # Contrôle de format : les champs indispensables doivent être présents. Une baisse forte signale
        # en général un changement de mise en page de la marketplace (le scraper « casse » sans erreur).
        missing = [f for f in provider.critical_fields if completeness.get(f, 0) < CRITICAL_COMPLETENESS]
        result["schema_ok"] = not missing
        if missing:
            result["status"] = "degraded"
            result["error"] = f"champs critiques peu remplis : {missing}"
        if not prices:
            result["status"] = "degraded"
        return result

    def _database(self) -> dict[str, Any]:
        if not self.db_url:
            return {"status": "not_configured"}
        try:
            from pricepulse.pipeline.db import Database

            with Database(self.db_url) as db:
                last = db.query("SELECT batch_id, status, finished_at, rows_loaded FROM etl.pipeline_runs "
                                "ORDER BY run_id DESC LIMIT 1")
                count = db.query("SELECT COUNT(*) FROM core.price_history")[0][0]
            run = dict(zip(["batch_id", "status", "finished_at", "rows_loaded"], last[0])) if last else None
            return {"status": "up", "price_history_rows": int(count), "last_run": run}
        except Exception as exc:  # base absente, serveur arrêté, schéma non créé...
            return {"status": "down", "error": str(exc).splitlines()[0][:200]}

    @staticmethod
    def _data_freshness() -> dict[str, Any]:
        path = config.PROCESSED_LISTINGS
        if not path.exists():
            return {"status": "missing", "detail": "lancer run_pipeline.py"}
        age_h = (time.time() - path.stat().st_mtime) / 3600
        metrics = json.loads(config.MODEL_METRICS_PATH.read_text()) if config.MODEL_METRICS_PATH.exists() else None
        return {"status": "ok", "processed_file_age_hours": round(age_h, 1), "model_metrics": metrics}

    def generate(self) -> dict[str, Any]:
        providers = [self._probe_provider(p) for p in self.providers]
        database = self._database()
        statuses = [p["status"] for p in providers]
        if all(s == "down" for s in statuses):
            overall = "down"
        elif any(s != "up" for s in statuses) or not self.model_loaded or database.get("status") == "down":
            overall = "degraded"
        else:
            overall = "healthy"
        return {
            "generated_at": datetime.now(timezone.utc).isoformat(),
            "status": overall,
            "providers": providers,
            "model": {"loaded": self.model_loaded},
            "data": self._data_freshness(),
            "database": database,
        }

    @staticmethod
    def save(report: dict[str, Any], out_dir: Optional[Path] = None) -> tuple[Path, Path]:
        out_dir = out_dir or config.OUTPUT_DIR / "health"
        out_dir.mkdir(parents=True, exist_ok=True)
        stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S")
        json_path = out_dir / f"health_{stamp}.json"
        json_path.write_text(json.dumps(report, indent=2, ensure_ascii=False, default=str), encoding="utf-8")
        lines = [f"# Rapport de santé PricePulse — {report['generated_at']}", "", f"**Statut global : {report['status']}**", "",
                 "| Source | Statut | Mode | Latence moy. (ms) | Annonces valides | Taux de rejet | Format |",
                 "|---|---|---|---|---|---|---|"]
        for p in report["providers"]:
            drift = "ok" if p.get("schema_ok") else ("–" if p["status"] == "down" else "changement")
            lines.append(f"| {p['provider']}{' (simulé)' if p.get('simulated') else ''} | {p['status']} | {p.get('mode', '–')} | "
                         f"{p.get('latency_ms_avg', '–')} | {p.get('listings_valid', '–')} | {p.get('rejection_rate', '–')} | {drift} |")
            if p.get("error"):
                lines.append(f"|  ↳ erreur : {p['error']} | | | | | | |")
        lines += ["", f"- Modèle chargé : {report['model']['loaded']}", f"- Données : {report['data'].get('status')}",
                  f"- Base de données : {report['database'].get('status')}"]
        md_path = out_dir / f"health_{stamp}.md"
        md_path.write_text("\n".join(lines) + "\n", encoding="utf-8")
        return json_path, md_path
