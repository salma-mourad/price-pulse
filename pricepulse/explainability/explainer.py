"""Module D : explicabilité du prix recommandé.

Objectif : que le vendeur comprenne d'où vient le prix et puisse lui faire confiance.
Chaque facteur indique son effet chiffré :
- le prix de référence du marché (médiane) et sa dispersion ;
- l'effet de l'objectif vendeur (écart à la médiane) ;
- la décote liée à l'état du produit ;
- les écarts entre marketplaces ;
- les valeurs aberrantes écartées ;
- l'avis du modèle de régression et les mots du titre qui font monter ou baisser son estimation ;
- la contrainte de coût, si elle s'applique ;
- la position du prix dans le marché (rang centile).
"""
from __future__ import annotations

import bisect
from typing import Optional

from pricepulse.ai.pricing_agent import CONDITION_LABELS, PricingAgent
from pricepulse.domain.models import (
    Condition,
    Explanation,
    ExplanationFactor,
    MarketSummary,
    PriceRecommendation,
    ProductQuery,
    WordContribution,
)


def _pct(value: float) -> str:
    sign = "+" if value > 0 else "−" if value < 0 else "±"
    return f"{sign}{abs(value):.0f} %"


class PriceExplainer:
    def explain(
        self,
        query: ProductQuery,
        summary: MarketSummary,
        recommendation: PriceRecommendation,
        market_prices: list[float],
        model_estimate: Optional[float] = None,
        terms_up: Optional[list[WordContribution]] = None,
        terms_down: Optional[list[WordContribution]] = None,
    ) -> Explanation:
        cur = summary.currency
        ref, measured = PricingAgent.reference_stats(summary)
        price = recommendation.recommended_price
        factors = [
            ExplanationFactor(
                name="Prix de référence du marché",
                effect=f"{ref.median:.2f} {cur}",
                detail=f"Médiane du prix total (article + livraison) de {ref.count} annonces "
                       f"« {CONDITION_LABELS[query.condition]} » ; 50 % des annonces entre {ref.q1:.2f} et {ref.q3:.2f} {cur}.",
            ),
            ExplanationFactor(
                name="Objectif du vendeur",
                effect=_pct((price / ref.median - 1) * 100),
                detail=f"Profil « {query.persona.value} » : écart du prix recommandé par rapport à la médiane.",
            ),
        ]
        if query.condition != Condition.NEW:
            factors.append(ExplanationFactor(
                name="État du produit",
                effect=_pct((summary.condition_factor - 1) * 100),
                detail=("Décote mesurée entre les annonces neuves et celles dans cet état."
                        if summary.condition_stats_reliable else
                        "Décote par défaut : pas assez d'annonces dans cet état pour la mesurer."),
            ))
        if len(summary.by_source) > 1:
            medians = ", ".join(f"{name} {stats.median:.2f}" for name, stats in summary.by_source.items())
            factors.append(ExplanationFactor(name="Comparaison des marketplaces", effect=f"{len(summary.by_source)} sources",
                                             detail=f"Prix médians par source ({cur}) : {medians}."))
        factors.append(ExplanationFactor(
            name="Valeurs aberrantes écartées", effect=str(summary.outliers_removed),
            detail="Annonces hors de [Q1 − 1,5 × IQR ; Q3 + 1,5 × IQR] dans leur état, retirées avant les calculs.",
        ))
        if model_estimate:
            factors.append(ExplanationFactor(
                name="Estimation du modèle de régression",
                effect=f"{model_estimate:.2f} {cur} ({_pct((model_estimate / ref.median - 1) * 100)} vs médiane)",
                detail="Prix prédit à partir de la description et de la catégorie seules. Un grand écart avec le marché "
                       "fait baisser le score de confiance.",
            ))
        if query.unit_cost:
            floor = query.unit_cost * (1 + (query.min_margin or 0))
            margin = (price / query.unit_cost - 1) * 100
            factors.append(ExplanationFactor(
                name="Contrainte de coût", effect=f"marge {margin:.0f} %",
                detail=f"Prix plancher demandé : {floor:.2f} {cur} (coût {query.unit_cost:.2f} + marge minimale).",
            ))
        if summary.demand_index is not None:
            factors.append(ExplanationFactor(
                name="Demande observée", effect=f"{summary.demand_index:.0f} achats/mois",
                detail="Médiane des achats affichés par Amazon le mois dernier pour les produits comparables.",
            ))
        position = None
        if market_prices:
            position = round(100 * bisect.bisect_right(sorted(market_prices), price) / len(market_prices), 1)
            factors.append(ExplanationFactor(
                name="Position dans le marché", effect=f"{position:.0f}e centile",
                detail=f"{position:.0f} % des annonces retenues ont un prix total inférieur ou égal au prix recommandé.",
            ))
        return Explanation(factors=factors, model_estimate=model_estimate, model_terms_up=terms_up or [],
                           model_terms_down=terms_down or [], position_in_market=position)
