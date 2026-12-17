"""Étape 3 : contrôles qualité sur les annonces transformées.

Un contrôle « error » en échec arrête le pipeline (rien n'est chargé).
Un contrôle « warn » est seulement signalé dans le rapport.
Ces contrôles reprennent et automatisent l'audit qualité manuel fait pendant le
projet (fichier lisible, prix valides, notes entre 0 et 5, doublons, catégorisation).
"""
from __future__ import annotations

from dataclasses import asdict, dataclass
from typing import Optional

import pandas as pd

from pricepulse.pipeline.categorize import OTHER


@dataclass
class CheckResult:
    name: str
    level: str  # "error" ou "warn"
    passed: bool
    value: float
    threshold: str
    detail: str


@dataclass
class QualityReport:
    checks: list[CheckResult]

    @property
    def blocking_failures(self) -> list[CheckResult]:
        return [c for c in self.checks if c.level == "error" and not c.passed]

    @property
    def warnings(self) -> list[CheckResult]:
        return [c for c in self.checks if c.level == "warn" and not c.passed]

    @property
    def passed(self) -> bool:
        return not self.blocking_failures

    def to_dict(self) -> dict:
        return {
            "status": "PASSED" if self.passed and not self.warnings else ("PASSED_WITH_WARNINGS" if self.passed else "FAILED"),
            "checks": [asdict(c) for c in self.checks],
        }


def run_quality_checks(listings: pd.DataFrame, raw_count: int, rejected_count: int,
                       raw_by_source: Optional[dict[str, int]] = None) -> QualityReport:
    checks: list[CheckResult] = []
    n = len(listings)

    def add(name, level, passed, value, threshold, detail):
        checks.append(CheckResult(name, level, bool(passed), float(value), threshold, detail))

    add("error_dataset_non_vide", "error", n > 0, n, "> 0", f"{n} annonces valides")
    if n == 0:
        return QualityReport(checks)

    conditions = set(listings["condition"].dropna().unique()) if "condition" in listings else {"new"}
    unknown_conditions = sorted(conditions - {"new", "used", "refurbished", "unknown"})
    add("error_etats_connus", "error", not unknown_conditions, len(unknown_conditions), "= 0",
        f"états hors liste : {unknown_conditions}")

    duplicates = int(listings.duplicated(["source", "listing_id", "collected_at"]).sum())
    add("error_pas_de_doublon", "error", duplicates == 0, duplicates, "= 0", "clé (source, listing_id, collected_at)")

    bad_prices = int((~(listings["price"] > 0)).sum())
    add("error_prix_positifs", "error", bad_prices == 0, bad_prices, "= 0", "prix strictement positifs")

    ratings = listings["product_rating"].dropna()
    bad_ratings = int(((ratings < 0) | (ratings > 5)).sum())
    add("error_notes_entre_0_et_5", "error", bad_ratings == 0, bad_ratings, "= 0", "note produit dans [0, 5]")

    absurd_reviews = int((listings["reviews_count"] > 50_000_000).sum())
    add("error_nombre_avis_plausible", "error", absurd_reviews == 0, absurd_reviews, "= 0",
        "nombre d'avis inférieur à 50 millions (sinon champ mal lu)")

    missing_keys = int(listings[["listing_id", "title", "price", "currency"]].isna().any(axis=1).sum())
    add("error_champs_obligatoires", "error", missing_keys == 0, missing_keys, "= 0", "identifiant, titre, prix, devise")

    currencies = sorted(listings["currency"].dropna().unique())
    add("error_devise_unique", "error", len(currencies) == 1, len(currencies), "= 1", f"devises : {currencies}")

    rejection_rate = rejected_count / raw_count if raw_count else 0
    add("warn_taux_de_rejet", "warn", rejection_rate <= 0.10, round(rejection_rate * 100, 2), "<= 10 %",
        f"{rejected_count} annonces brutes rejetées sur {raw_count}")

    other_share = float((listings["category"] == OTHER).mean())
    add("warn_part_non_categorisee", "warn", other_share <= 0.20, round(other_share * 100, 2), "<= 20 %",
        "annonces dans la catégorie « Other »")

    rated = listings[listings["source"] != "ebay"]  # eBay ne note pas les produits, seulement les vendeurs
    missing_rating = float(rated["product_rating"].isna().mean()) if len(rated) else 0.0
    add("warn_notes_manquantes", "warn", missing_rating <= 0.10, round(missing_rating * 100, 2), "<= 10 %",
        "annonces Amazon / Walmart sans note produit")

    # par source : une source qui ne renvoie plus rien, ou presque rien d'utilisable, signale une collecte cassée
    valid_by_source = listings["source"].value_counts().to_dict()
    for source, raw_n in sorted((raw_by_source or {}).items()):
        valid_n = int(valid_by_source.get(source, 0))
        rate = 1 - valid_n / raw_n if raw_n else 1.0
        add(f"warn_taux_de_rejet_{source}", "warn", rate <= 0.30, round(rate * 100, 2), "<= 30 %",
            f"{source} : {valid_n} annonces valides sur {raw_n}")

    extreme = int((listings["price"] > 10_000).sum())
    add("warn_prix_extremes", "warn", extreme <= n * 0.001, extreme, "<= 0,1 %", "prix supérieurs à 10 000")

    return QualityReport(checks)
