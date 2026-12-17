"""Objets de données (DTO) partagés par tous les modules.

`PricePoint` est le contrat central : les scrapers le produisent, l'analyseur et
l'agent IA le consomment. Les tests de contrat (tests/contract) vérifient que ce
format reste compatible entre les modules.
"""
from __future__ import annotations

import math
from datetime import datetime, timezone
from enum import Enum
from typing import Optional

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

CURRENCY_SYMBOLS = {"$": "USD", "US$": "USD", "€": "EUR", "£": "GBP", "USD": "USD", "EUR": "EUR", "GBP": "GBP"}


class Condition(str, Enum):
    NEW = "new"
    USED = "used"
    REFURBISHED = "refurbished"
    UNKNOWN = "unknown"


class SellerPersona(str, Enum):
    """Objectif commercial du vendeur."""

    FAST_SALE = "fast_sale"      # vendre vite
    MAX_PROFIT = "max_profit"    # maximiser la marge
    OPTIMIZER = "optimizer"      # compromis prix / chances de vente


class PricePoint(BaseModel):
    """Une annonce observée sur une marketplace, une fois nettoyée."""

    model_config = ConfigDict(frozen=True)

    source: str = Field(description="Marketplace d'origine (amazon, ebay, walmart)")
    listing_id: str = Field(min_length=1, description="Identifiant de l'annonce (ASIN, itemId...)")
    title: str = Field(min_length=1)
    price: float = Field(gt=0, description="Prix affiché, hors livraison")
    currency: str = "USD"
    condition: Condition = Condition.NEW
    shipping_cost: float = Field(default=0.0, ge=0)
    seller_rating: Optional[float] = Field(default=None, ge=0, le=100, description="Note du vendeur en %")
    product_rating: Optional[float] = Field(default=None, ge=0, le=5, description="Note du produit sur 5")
    reviews_count: int = Field(default=0, ge=0)
    bought_last_month: Optional[int] = Field(default=None, ge=0)
    is_prime: bool = False
    sponsored: bool = False
    category: Optional[str] = None
    url: Optional[str] = None
    image_url: Optional[str] = None
    collected_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
    simulated: bool = Field(default=False, description="True pour des données de test (jamais pour une collecte réelle)")

    @field_validator("title")
    @classmethod
    def _clean_title(cls, value: str) -> str:
        value = " ".join(value.split())
        if not value:
            raise ValueError("titre vide")
        return value

    @field_validator("price", "shipping_cost")
    @classmethod
    def _finite(cls, value: float) -> float:
        if not math.isfinite(value):
            raise ValueError("montant non fini")
        return round(float(value), 2)

    @field_validator("currency", mode="before")
    @classmethod
    def _normalize_currency(cls, value: str) -> str:
        value = (value or "USD").strip()
        normalized = CURRENCY_SYMBOLS.get(value, value.upper())
        if len(normalized) != 3 or not normalized.isalpha():
            raise ValueError(f"devise invalide : {value!r}")
        return normalized

    @property
    def total_price(self) -> float:
        """Prix payé par l'acheteur (article + livraison)."""
        return round(self.price + self.shipping_cost, 2)


class ProductQuery(BaseModel):
    """Demande du vendeur."""

    description: str = Field(min_length=3, max_length=300, description="Description ou titre du produit")
    condition: Condition = Condition.NEW
    persona: SellerPersona = SellerPersona.OPTIMIZER
    unit_cost: Optional[float] = Field(default=None, gt=0, description="Coût d'achat du produit (optionnel)")
    min_margin: Optional[float] = Field(default=None, ge=0, le=5, description="Marge minimale souhaitée, ex. 0.3 = 30 %")
    category: Optional[str] = None
    image_url: Optional[str] = None
    marketplaces: Optional[list[str]] = Field(default=None, description="Sources à interroger (toutes par défaut)")

    @field_validator("description")
    @classmethod
    def _clean_description(cls, value: str) -> str:
        value = " ".join(value.split())
        if len(value) < 3:
            raise ValueError("description trop courte")
        return value

    @model_validator(mode="after")
    def _margin_needs_cost(self) -> "ProductQuery":
        if self.min_margin is not None and self.unit_cost is None:
            raise ValueError("min_margin nécessite unit_cost")
        return self


class PriceStats(BaseModel):
    count: int
    mean: float
    median: float
    mode: Optional[float] = None
    std: float
    min: float
    max: float
    q1: float
    q3: float
    p10: float
    p90: float

    @property
    def iqr(self) -> float:
        return self.q3 - self.q1

    @property
    def cv(self) -> float:
        """Coefficient de variation (dispersion relative)."""
        return self.std / self.mean if self.mean else 0.0


class Comparable(BaseModel):
    source: str
    title: str
    price: float
    total_price: float
    condition: Condition
    url: Optional[str] = None
    simulated: bool = False


class MarketSummary(BaseModel):
    """Résumé du marché transmis à l'agent IA (il ne voit jamais les données brutes)."""

    query: str
    currency: str
    target_condition: Condition
    n_raw: int
    n_relevant: int
    n_used: int
    outliers_removed: int
    overall: PriceStats
    by_condition: dict[str, PriceStats] = Field(default_factory=dict)
    by_source: dict[str, PriceStats] = Field(default_factory=dict)
    condition_factor: float = Field(default=1.0, description="Rapport prix(état demandé) / prix(neuf)")
    condition_stats_reliable: bool = False
    demand_index: Optional[float] = Field(default=None, description="Médiane des achats du mois dernier (Amazon)")
    comparables: list[Comparable] = Field(default_factory=list)


class Confidence(str, Enum):
    HIGH = "élevée"
    MEDIUM = "moyenne"
    LOW = "faible"


class PriceRecommendation(BaseModel):
    recommended_price: float
    price_low: float
    price_high: float
    currency: str
    persona: SellerPersona
    justification: str
    key_factors: list[str] = Field(default_factory=list)
    confidence_score: float = Field(ge=0, le=1)
    confidence: Confidence
    feasible: bool = True
    warnings: list[str] = Field(default_factory=list)
    llm_backend: str = "rules"
    llm_used: bool = False


class ExplanationFactor(BaseModel):
    name: str
    effect: str = Field(description="Effet lisible, ex. « −12 % » ou « +3,50 USD »")
    detail: str


class WordContribution(BaseModel):
    term: str
    effect_pct: float


class Explanation(BaseModel):
    factors: list[ExplanationFactor] = Field(default_factory=list)
    model_estimate: Optional[float] = None
    model_terms_up: list[WordContribution] = Field(default_factory=list)
    model_terms_down: list[WordContribution] = Field(default_factory=list)
    position_in_market: Optional[float] = Field(default=None, description="Rang centile du prix recommandé (0-100)")


class SourceStatus(BaseModel):
    provider: str
    ok: bool
    listings: int = 0
    latency_ms: float = 0
    error: Optional[str] = None
    simulated: bool = False


class PriceReport(BaseModel):
    query: ProductQuery
    recommendation: PriceRecommendation
    market: MarketSummary
    explanation: Explanation
    sources: list[SourceStatus]
    timings_ms: dict[str, float] = Field(default_factory=dict)
    generated_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
