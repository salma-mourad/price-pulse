"""Module B : moteur d'analyse statistique du marché.

`MarketAnalyzer` encapsule toute la partie statistique (moyenne, médiane, mode,
quartiles, filtrage des valeurs aberrantes par la méthode IQR). Le reste du système
appelle seulement `analyze()` et reçoit un `MarketSummary` : il n'a pas besoin de
savoir comment les calculs sont faits.

Tous les calculs se font sur le prix total payé par l'acheteur (prix + livraison),
car c'est ce que l'acheteur compare d'une annonce à l'autre.
"""
from __future__ import annotations

import statistics
from collections import Counter, defaultdict
from typing import Iterable, Optional

import numpy as np

from pricepulse import config
from pricepulse.domain.exceptions import InsufficientDataError
from pricepulse.domain.models import Comparable, Condition, MarketSummary, PricePoint, PriceStats

# Décote par défaut quand il n'y a pas assez d'annonces dans l'état demandé pour la mesurer
DEFAULT_CONDITION_FACTORS = {Condition.NEW: 1.0, Condition.REFURBISHED: 0.80, Condition.USED: 0.65, Condition.UNKNOWN: 0.90}
MIN_GROUP_SIZE = 5


class MarketAnalyzer:
    def __init__(self, min_listings: int = config.MIN_LISTINGS, iqr_k: float = 1.5):
        self._min_listings = min_listings
        self._iqr_k = iqr_k

    # ------------------------------------------------------------------ API publique
    def analyze(self, query: str, listings: list[PricePoint], target_condition: Condition = Condition.NEW) -> MarketSummary:
        if len(listings) < self._min_listings:
            raise InsufficientDataError(len(listings), self._min_listings, "annonces pertinentes")

        listings, currency = self._single_currency(listings)
        kept, removed = self._remove_outliers(listings)
        if len(kept) < self._min_listings:
            raise InsufficientDataError(len(kept), self._min_listings, "après filtrage des valeurs aberrantes")

        by_condition = self._group_stats(kept, key=lambda p: p.condition.value)
        by_source = self._group_stats(kept, key=lambda p: p.source)
        factor, reliable = self._condition_factor(by_condition, target_condition)
        demand = [p.bought_last_month for p in kept if p.bought_last_month is not None]

        return MarketSummary(
            query=query,
            currency=currency,
            target_condition=target_condition,
            n_raw=len(listings),
            n_relevant=len(listings),
            n_used=len(kept),
            outliers_removed=removed,
            overall=self._stats([p.total_price for p in kept]),
            by_condition=by_condition,
            by_source=by_source,
            condition_factor=factor,
            condition_stats_reliable=reliable,
            demand_index=float(np.median(demand)) if demand else None,
            comparables=self._comparables(kept, target_condition),
        )

    def kept_prices(self, listings: list[PricePoint], condition: Optional[Condition] = None) -> list[float]:
        """Prix totaux retenus après filtrage (pour situer un prix dans le marché)."""
        listings, _ = self._single_currency(listings)
        kept, _ = self._remove_outliers(listings)
        return sorted(p.total_price for p in kept if condition is None or p.condition == condition)

    # ------------------------------------------------------------------ calculs internes
    @staticmethod
    def _single_currency(listings: list[PricePoint]) -> tuple[list[PricePoint], str]:
        currency = Counter(p.currency for p in listings).most_common(1)[0][0]
        return [p for p in listings if p.currency == currency], currency

    def _iqr_bounds(self, values: Iterable[float]) -> tuple[float, float]:
        array = np.asarray(list(values), dtype=float)
        q1, q3 = np.percentile(array, [25, 75])
        iqr = q3 - q1
        return q1 - self._iqr_k * iqr, q3 + self._iqr_k * iqr

    def _remove_outliers(self, listings: list[PricePoint]) -> tuple[list[PricePoint], int]:
        """IQR appliqué séparément à chaque état : un prix d'occasion n'est pas aberrant parce qu'il est bas."""
        groups: dict[Condition, list[PricePoint]] = defaultdict(list)
        for point in listings:
            groups[point.condition].append(point)
        kept: list[PricePoint] = []
        global_median = float(np.median([p.total_price for p in listings]))
        for points in groups.values():
            if len(points) < 4:  # trop peu de valeurs pour des quartiles : garde-fou large autour de la médiane globale
                kept.extend(p for p in points if global_median / 5 <= p.total_price <= global_median * 5)
                continue
            low, high = self._iqr_bounds(p.total_price for p in points)
            kept.extend(p for p in points if low <= p.total_price <= high)
        return kept, len(listings) - len(kept)

    @staticmethod
    def _mode(values: list[float]) -> Optional[float]:
        """Prix le plus fréquent, arrondi à l'unité (les prix exacts sont rarement identiques)."""
        if not values:
            return None
        rounded = [round(v) for v in values]
        modes = statistics.multimode(rounded)
        if len(modes) == len(set(rounded)):  # aucune valeur ne se répète
            return None
        return float(min(modes))

    def _stats(self, values: list[float]) -> PriceStats:
        array = np.asarray(values, dtype=float)
        p10, q1, median, q3, p90 = np.percentile(array, [10, 25, 50, 75, 90])
        return PriceStats(
            count=int(array.size), mean=round(float(array.mean()), 2), median=round(float(median), 2),
            mode=self._mode(values), std=round(float(array.std(ddof=1)) if array.size > 1 else 0.0, 2),
            min=round(float(array.min()), 2), max=round(float(array.max()), 2),
            q1=round(float(q1), 2), q3=round(float(q3), 2), p10=round(float(p10), 2), p90=round(float(p90), 2),
        )

    def _group_stats(self, listings: list[PricePoint], key) -> dict[str, PriceStats]:
        groups: dict[str, list[float]] = defaultdict(list)
        for point in listings:
            groups[key(point)].append(point.total_price)
        return {name: self._stats(values) for name, values in sorted(groups.items()) if len(values) >= 2}

    @staticmethod
    def _condition_factor(by_condition: dict[str, PriceStats], target: Condition) -> tuple[float, bool]:
        new = by_condition.get(Condition.NEW.value)
        wanted = by_condition.get(target.value)
        if target == Condition.NEW:
            return 1.0, bool(new and new.count >= MIN_GROUP_SIZE)
        if new and wanted and new.count >= MIN_GROUP_SIZE and wanted.count >= MIN_GROUP_SIZE and new.median > 0:
            return round(min(1.2, max(0.2, wanted.median / new.median)), 3), True
        return DEFAULT_CONDITION_FACTORS[target], False

    @staticmethod
    def _comparables(listings: list[PricePoint], target: Condition, k: int = 8) -> list[Comparable]:
        same = [p for p in listings if p.condition == target] or listings
        median = float(np.median([p.total_price for p in same]))
        closest = sorted(same, key=lambda p: abs(p.total_price - median))[:k]
        return [
            Comparable(source=p.source, title=p.title[:140], price=p.price, total_price=p.total_price,
                       condition=p.condition, url=p.url, simulated=p.simulated)
            for p in sorted(closest, key=lambda p: p.total_price)
        ]
