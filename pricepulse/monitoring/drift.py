"""Détection de dérive des données (« data drift »).

Si une marketplace change la mise en page de ses résultats, le scraper continue de
tourner mais ramène des champs vides ou des prix faux. On compare donc chaque nouvelle
collecte au profil de référence enregistré par le pipeline :
- complétude de chaque champ attendu (baisse de plus de 15 points = alerte) ;
- taux de rejet au nettoyage (hausse de plus de 10 points = alerte) ;
- distribution des prix : indice PSI (Population Stability Index) sur log(prix)
  (< 0,1 stable ; 0,1 à 0,25 à surveiller ; > 0,25 dérive).
"""
from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Optional

import numpy as np

from pricepulse import config

COMPLETENESS_DROP = 0.15
REJECTION_INCREASE = 0.10
PSI_WARN, PSI_ALERT = 0.10, 0.25


@dataclass
class DriftReport:
    status: str
    psi: Optional[float]
    completeness_delta: dict[str, float]
    rejection_rate: Optional[float]
    alerts: list[str] = field(default_factory=list)

    def to_dict(self) -> dict:
        return self.__dict__.copy()


def population_stability_index(expected: list[float], actual: list[float]) -> float:
    expected_arr = np.clip(np.asarray(expected, dtype=float), 1e-4, None)
    actual_arr = np.clip(np.asarray(actual, dtype=float), 1e-4, None)
    return float(np.sum((actual_arr - expected_arr) * np.log(actual_arr / expected_arr)))


class DriftDetector:
    def __init__(self, reference: Optional[dict[str, Any]] = None, path: Path = config.REFERENCE_PROFILE,
                 source: str = "amazon"):
        if reference is None:
            if not path.exists():
                raise FileNotFoundError(f"profil de référence absent ({path}) : lancer run_pipeline.py")
            profiles = json.loads(path.read_text(encoding="utf-8"))
            if source not in profiles:
                raise KeyError(f"pas de profil de référence pour la source {source!r}")
            reference = profiles[source]
        self.reference = reference

    def _edges(self) -> np.ndarray:
        return np.array([float(e) for e in self.reference["log_price_bin_edges"]])

    def compare(self, prices: list[float], completeness: Optional[dict[str, float]] = None,
                rejection_rate: Optional[float] = None, min_prices: int = 30) -> DriftReport:
        alerts: list[str] = []
        psi = None
        if len(prices) >= min_prices:
            counts, _ = np.histogram(np.log1p(np.asarray(prices, dtype=float)), bins=self._edges())
            psi = round(population_stability_index(self.reference["log_price_bin_shares"], counts / counts.sum()), 4)
            if psi > PSI_ALERT:
                alerts.append(f"distribution des prix modifiée (PSI = {psi})")
        deltas: dict[str, float] = {}
        for name, value in (completeness or {}).items():
            ref = self.reference["field_completeness"].get(name)
            if ref is None:
                continue
            deltas[name] = round(value - ref, 4)
            if ref - value > COMPLETENESS_DROP:
                alerts.append(f"champ « {name} » rempli à {value:.0%} contre {ref:.0%} dans la référence")
        if rejection_rate is not None and rejection_rate - self.reference["rejection_rate"] > REJECTION_INCREASE:
            alerts.append(f"taux de rejet {rejection_rate:.0%} contre {self.reference['rejection_rate']:.0%}")
        if alerts:
            status = "drift"
        elif psi is not None and psi > PSI_WARN:
            status = "watch"
        else:
            status = "stable"
        return DriftReport(status, psi, deltas, rejection_rate, alerts)
