"""PriceController : l'orchestrateur (patron Médiateur).

Les modules ne se connaissent pas entre eux : les scrapers ne connaissent pas
l'analyseur, l'analyseur ne connaît pas l'agent IA. Seul le contrôleur les relie :

    requête vendeur
      -> sources (en parallèle, une source en panne n'arrête pas les autres)
      -> filtrage sémantique (on ne garde que le bon produit)
      -> analyse statistique (IQR, médiane, décote d'état)
      -> modèle de régression (second avis)
      -> agent IA (prix + justification, avec garde-fous)
      -> explicabilité
      -> rapport final
"""
from __future__ import annotations

import logging
import time
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from typing import Optional

from pricepulse import config
from pricepulse.ai.llm import LLMClient, create_llm
from pricepulse.ai.pricing_agent import PricingAgent
from pricepulse.ai.semantic_filter import SemanticFilter
from pricepulse.analysis.analyzer import MarketAnalyzer
from pricepulse.domain.exceptions import InsufficientDataError, MarketUnreachableError, ModelNotTrainedError
from pricepulse.domain.models import Condition, PricePoint, PriceReport, ProductQuery, SourceStatus
from pricepulse.explainability.explainer import PriceExplainer
from pricepulse.ml.price_model import PriceModel
from pricepulse.pipeline.categorize import OTHER, categorize
from pricepulse.providers.base import FetchResult, MarketProvider
from pricepulse.providers.factory import ProviderFactory

logger = logging.getLogger(__name__)


class PriceController:
    def __init__(
        self,
        providers: list[MarketProvider],
        analyzer: Optional[MarketAnalyzer] = None,
        semantic_filter: Optional[SemanticFilter] = None,
        agent: Optional[PricingAgent] = None,
        explainer: Optional[PriceExplainer] = None,
        price_model: Optional[PriceModel] = None,
        llm: Optional[LLMClient] = None,
        max_listings: int = config.MAX_LISTINGS_PER_PROVIDER,
    ):
        if not providers:
            raise ValueError("au moins une source est nécessaire")
        self.providers = {p.get_provider_name(): p for p in providers}
        self.llm = llm or (agent.llm if agent else None) or create_llm("rules")
        self.analyzer = analyzer or MarketAnalyzer()
        self.semantic_filter = semantic_filter or SemanticFilter(self.llm)
        self.agent = agent or PricingAgent(self.llm)
        self.explainer = explainer or PriceExplainer()
        self.price_model = price_model
        self.max_listings = max_listings

    @classmethod
    def from_config(cls) -> "PriceController":
        llm = create_llm(config.LLM_BACKEND)
        try:
            model = PriceModel.load()
        except ModelNotTrainedError:
            logger.warning("modèle de prix absent : recommandations sans second avis du modèle")
            model = None
        return cls(ProviderFactory.from_config(), price_model=model, llm=llm, agent=PricingAgent(llm))

    # ------------------------------------------------------------------ étapes
    def _collect(self, search_text: str, names: Optional[list[str]]) -> tuple[list[PricePoint], list[SourceStatus], int]:
        selected = [self.providers[n] for n in (names or self.providers) if n in self.providers]
        if not selected:
            raise MarketUnreachableError("controller", f"aucune source demandée n'est active ({names})")

        def run(provider: MarketProvider):
            try:
                return provider, provider.search(search_text, limit=self.max_listings), None
            except MarketUnreachableError as exc:
                return provider, None, exc

        statuses, listings, raw_total = [], [], 0
        with ThreadPoolExecutor(max_workers=len(selected)) as pool:
            for provider, result, error in pool.map(run, selected):
                if error is not None:
                    statuses.append(SourceStatus(provider=provider.name, ok=False, error=error.reason,
                                                 simulated=provider.simulated))
                    continue
                assert isinstance(result, FetchResult)
                raw_total += result.raw_count
                listings.extend(result.listings)
                statuses.append(SourceStatus(provider=provider.name, ok=True, listings=len(result.listings),
                                             latency_ms=result.latency_ms, simulated=result.simulated))
        if not any(s.ok for s in statuses):
            raise MarketUnreachableError("toutes", "; ".join(f"{s.provider} : {s.error}" for s in statuses))
        return listings, statuses, raw_total

    def _category(self, query: ProductQuery, relevant: list[PricePoint]) -> str:
        if query.category:
            return query.category
        guessed = categorize(query.description)
        if guessed != OTHER:
            return guessed
        votes = Counter(p.category for p in relevant if p.category and p.category != OTHER)
        return votes.most_common(1)[0][0] if votes else OTHER

    # ------------------------------------------------------------------ point d'entrée
    def recommend(self, query: ProductQuery) -> PriceReport:
        timings: dict[str, float] = {}
        clock = time.perf_counter()

        def lap(name: str) -> None:
            nonlocal clock
            now = time.perf_counter()
            timings[name] = round((now - clock) * 1000, 1)
            clock = now

        extra_warnings: list[str] = []
        search_text = query.description
        if query.image_url:
            description = self.llm.describe_image(query.image_url) if self.llm.supports_vision else None
            if description:
                search_text = f"{query.description} {description}"
            else:
                extra_warnings.append("Image non analysée : le backend LLM actuel ne lit pas les images.")

        listings, statuses, raw_total = self._collect(search_text, query.marketplaces)
        lap("collecte")

        decisions = self.semantic_filter.filter(query.description, listings, min_keep=self.analyzer._min_listings)
        relevant = [d.point for d in decisions if d.kept]
        accessories = sum(1 for d in decisions if d.accessory)
        if any(d.kept and d.reason.startswith("correspondance partielle") for d in decisions):
            extra_warnings.append("Peu d'annonces du produit exact : la comparaison inclut des produits très proches.")
        lap("filtrage_semantique")
        if len(relevant) < self.analyzer._min_listings:
            raise InsufficientDataError(len(relevant), self.analyzer._min_listings, "filtrage sémantique")

        summary = self.analyzer.analyze(query.description, relevant, query.condition)
        summary = summary.model_copy(update={"n_raw": raw_total})
        market_prices = self.analyzer.kept_prices(relevant, query.condition)
        if len(market_prices) < 5:  # même règle que l'agent : à défaut, prix neufs corrigés de la décote
            factor = summary.condition_factor if query.condition.value != "new" else 1.0
            base = self.analyzer.kept_prices(relevant, Condition.NEW) or self.analyzer.kept_prices(relevant)
            market_prices = [round(p * factor, 2) for p in base]
        lap("analyse")

        estimate, terms_up, terms_down = None, [], []
        if self.price_model is not None:
            category = self._category(query, relevant)
            estimate = self.price_model.predict(query.description, category)
            terms_up, terms_down = self.price_model.explain(query.description, category)
        lap("modele")

        recommendation = self.agent.recommend(query, summary, estimate)
        if accessories:
            extra_warnings.append(f"{accessories} accessoire(s) écarté(s) par le filtrage sémantique.")
        if self.price_model is None:
            extra_warnings.append("Modèle de prix non entraîné : pas de second avis (lancer train_model.py).")
        recommendation = recommendation.model_copy(update={"warnings": recommendation.warnings + extra_warnings})
        lap("agent")

        explanation = self.explainer.explain(query, summary, recommendation, market_prices, estimate, terms_up, terms_down)
        lap("explication")
        timings["total"] = round(sum(timings.values()), 1)
        return PriceReport(query=query, recommendation=recommendation, market=summary, explanation=explanation,
                           sources=statuses, timings_ms=timings)
