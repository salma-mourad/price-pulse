"""Module A : interface commune à toutes les marketplaces.

`MarketProvider` est une classe abstraite : elle fixe le contrat que chaque source
doit respecter (fetch_listings, clean_data). Le reste du système ne connaît que
cette interface ; il peut donc utiliser Amazon, eBay ou Walmart sans savoir comment
chacune récupère ses données (polymorphisme, principe d'inversion des dépendances).
"""
from __future__ import annotations

import logging
import time
from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Optional

from pydantic import ValidationError

from pricepulse.domain.exceptions import InvalidListingError, MarketUnreachableError
from pricepulse.domain.models import PricePoint
from pricepulse.providers.snapshot import SnapshotIndex, snapshot_files

logger = logging.getLogger(__name__)


@dataclass
class FetchResult:
    provider: str
    listings: list[PricePoint]
    raw_count: int
    rejected: list[dict[str, Any]] = field(default_factory=list)
    latency_ms: float = 0.0
    simulated: bool = False


class MarketProvider(ABC):
    """Contrat de toutes les sources de prix."""

    name: str = "abstract"
    #: champs attendus dans une annonce brute : sert à détecter un changement de format (data drift)
    expected_fields: tuple[str, ...] = ()
    #: champs sans lesquels une annonce est inutilisable (contrôle du rapport de santé)
    critical_fields: tuple[str, ...] = ()
    #: champ du titre et de l'identifiant dans le format brut (recherche hors ligne, traçabilité)
    title_field: str = "title"
    id_field: str = "id"
    simulated: bool = False

    def __init__(self, mode: str = "snapshot", snapshot_files: Optional[list[Path]] = None):
        self.mode = mode
        self.snapshot_files = snapshot_files

    def get_provider_name(self) -> str:
        return self.name

    def raw_listing_id(self, raw: dict[str, Any]) -> Optional[str]:
        value = raw.get(self.id_field)
        return str(value) if value not in (None, "") else None

    def search_snapshot(self, product_name: str, limit: int) -> list[dict[str, Any]]:
        """Mode hors ligne : recherche dans les annonces réellement collectées (data/raw/<source>_*.json.gz)."""
        files = tuple(self.snapshot_files or snapshot_files(self.name))
        if not files or not all(f.exists() for f in files):
            raise MarketUnreachableError(self.name, "aucune collecte enregistrée (lancer python collect.py)")
        return SnapshotIndex.get(files, lambda r: r.get(self.title_field)).search(product_name, limit=limit)

    @abstractmethod
    def fetch_listings(self, product_name: str, limit: int = 60) -> list[dict[str, Any]]:
        """Récupère les annonces brutes, dans le format natif de la marketplace."""

    @abstractmethod
    def to_price_point(self, raw: dict[str, Any]) -> PricePoint:
        """Convertit une annonce brute ; lève InvalidListingError si elle est inexploitable."""

    def clean_data(self, raw_listings: list[dict[str, Any]]) -> tuple[list[PricePoint], list[dict[str, Any]]]:
        """Valide chaque annonce et sépare les annonces exploitables des rejets (avec leur motif)."""
        clean: list[PricePoint] = []
        rejected: list[dict[str, Any]] = []
        seen: set[str] = set()
        for raw in raw_listings:
            try:
                point = self.to_price_point(raw)
            except Exception as exc:  # une annonce au format imprévu est rejetée, elle n'arrête jamais la collecte
                rejected.append({"provider": self.name, "reason": _short_reason(exc), "raw": raw})
                continue
            if point.listing_id in seen:
                rejected.append({"provider": self.name, "reason": "doublon", "raw": raw})
                continue
            seen.add(point.listing_id)
            clean.append(point)
        return clean, rejected

    def search(self, product_name: str, limit: int = 60) -> FetchResult:
        """Méthode modèle : récupération puis nettoyage, avec mesure du temps de réponse."""
        start = time.perf_counter()
        try:
            raw = self.fetch_listings(product_name, limit=limit)
        except MarketUnreachableError:
            raise
        except Exception as exc:  # toute erreur imprévue d'une source reste confinée à cette source
            raise MarketUnreachableError(self.name, f"erreur inattendue : {exc}") from exc
        listings, rejected = self.clean_data(raw)
        latency = (time.perf_counter() - start) * 1000
        logger.info("%s : %s annonces brutes, %s valides, %s rejetées", self.name, len(raw), len(listings), len(rejected))
        return FetchResult(self.name, listings, len(raw), rejected, round(latency, 1), self.simulated)

    def schema_completeness(self, raw_listings: list[dict[str, Any]]) -> dict[str, float]:
        """Part des annonces contenant chaque champ attendu (1.0 = toujours présent)."""
        if not raw_listings:
            return {f: 0.0 for f in self.expected_fields}
        return {
            f: round(sum(1 for r in raw_listings if r.get(f) not in (None, "", [])) / len(raw_listings), 4)
            for f in self.expected_fields
        }

    def __repr__(self) -> str:
        return f"{self.__class__.__name__}(mode={self.mode!r})"


def _short_reason(exc: Exception) -> str:
    if isinstance(exc, ValidationError):
        first = exc.errors()[0]
        return f"{'.'.join(str(p) for p in first['loc'])} : {first['msg']}"
    return str(exc)
