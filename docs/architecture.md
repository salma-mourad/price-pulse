# Architecture de PricePulse

## Énoncé du projet

> Développer une application orientée objet où un vendeur saisit la description (ou la photo) d'un produit.
> Le système recherche les prix actuels du marché (eBay, Amazon, etc.), analyse les tendances de prix et
> utilise un agent IA pour recommander un prix de vente optimal selon un objectif commercial
> (« vente rapide » ou « profit maximal »). L'application est découpée en services indépendants,
> reliés par un point d'entrée unique.

## Correspondance entre l'énoncé et le code

| Élément demandé | Implémentation |
|---|---|
| Classe abstraite `MarketProvider` (`fetch_listings`, `clean_data`) | `pricepulse/providers/base.py` |
| `EbayProvider`, `AmazonProvider`, `WalmartProvider` (polymorphisme) | `providers/ebay.py`, `amazon.py`, `walmart.py` |
| Factory de sources à chargement dynamique | `providers/factory.py` |
| Rotation de proxys et de User-Agent, `MarketUnreachableError` | `providers/http.py`, `domain/exceptions.py` |
| DTO `PricePoint` (prix, état, livraison, note vendeur) typé | `domain/models.py` (Pydantic) |
| `MarketAnalyzer` : moyenne, médiane, mode, valeurs aberrantes (IQR), par état | `analysis/analyzer.py` |
| `PricingAgent` composé d'un LLM, « Seller Persona », réponse JSON cohérente | `ai/pricing_agent.py`, `ai/llm.py`, `ai/personas.py` |
| Filtrage sémantique (le titre correspond-il au produit ?) | `ai/semantic_filter.py` |
| Explicabilité (facteurs qui déterminent le prix) | `explainability/explainer.py`, `ml/price_model.py` |
| `PriceController` (patron Médiateur) | `orchestrator/controller.py` |
| Endpoints FastAPI, validation Pydantic, tâches asynchrones | `api/app.py`, `api/jobs.py` |
| Docker, variables d'environnement, rapport de santé | `Dockerfile`, `docker-compose.yml`, `.env.example`, `monitoring/health.py` |
| Tests unitaires, tests de contrat, détection de dérive, red teaming LLM, tests de charge | `tests/`, `monitoring/drift.py`, `load_tests/locustfile.py` |
| Gestion des interfaces partagées, inversion des dépendances, ADR | ce document et `docs/adr/` |

Ajouts par rapport à l'énoncé : pipeline de données vers PostgreSQL (incrémental, historisé, contrôles
qualité bloquants), modèle de régression du prix, analyses SQL et notebooks.

## Déroulé d'une requête

1. `POST /recommend-price` valide la requête (`ProductQuery`).
2. Le contrôleur interroge les sources **en parallèle** (une erreur d'une source devient un statut `ok: false`).
3. Chaque source convertit ses annonces brutes en `PricePoint` ; les annonces invalides sont écartées.
4. Le filtrage sémantique garde le bon produit (référence exacte si la requête en contient une, pas
   d'accessoires) ; s'il reste moins de 5 annonces, le seuil est assoupli puis, à défaut, la requête est refusée.
5. `MarketAnalyzer` produit un `MarketSummary` (l'agent ne voit jamais les données brutes).
6. Le modèle de régression donne une estimation indépendante et les mots du titre qui l'expliquent.
7. `PricingAgent` calcule la fourchette autorisée, interroge le LLM, valide sa réponse.
8. `PriceExplainer` construit l'explication ; le contrôleur assemble le `PriceReport` avec les temps de chaque étape.

## Principes

- **Inversion des dépendances** : le contrôleur et l'agent dépendent d'abstractions (`MarketProvider`,
  `LLMClient`), jamais d'une marketplace ou d'un fournisseur de LLM précis. On remplace une source ou un LLM
  sans toucher au reste.
- **Contrats explicites** : les échanges entre modules passent par des modèles Pydantic sérialisables
  (`PricePoint`, `MarketSummary`, `PriceRecommendation`), vérifiés par `tests/contract`.
- **Une seule règle de nettoyage** : le pipeline et l'API utilisent la même méthode `to_price_point`.
- **Échouer proprement** : chaque type d'échec a son exception et son code HTTP ; le système refuse de
  répondre plutôt que d'inventer un prix.
