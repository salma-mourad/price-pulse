# PricePulse — Recommandation de prix de vente pour les vendeurs en ligne

Un vendeur décrit son produit (par exemple « Ninja air fryer », d'occasion, il veut vendre vite).
PricePulse cherche les annonces comparables sur plusieurs marketplaces, nettoie et analyse leurs prix,
puis un agent IA recommande un prix de vente, adapté à l'objectif du vendeur, avec une explication chiffrée.

Projet du module *Développement de microservices et de systèmes distribués* (Master 2 Ingénierie des
systèmes complexes, 2025-2026), entièrement réimplémenté : architecture orientée objet, pipeline de données,
analyse statistique, modèle de prédiction, agent LLM, API REST et assurance qualité.

| Volet | Contenu |
|---|---|
| **Data Engineering** | collecte réelle multi-sources (Amazon, eBay et Walmart via Crawlbase ; API officielle eBay en option), validation Pydantic, pipeline **incrémental et historisé** vers PostgreSQL (raw → core → analytics), contrôles qualité bloquants, détection de dérive |
| **Data Analysis** | statistiques de prix (médiane, quartiles, mode), filtrage des valeurs aberrantes (IQR), analyses SQL, notebook d'analyse du marché, [tableau de bord Tableau Public](https://public.tableau.com/app/profile/salma.mourad/viz/PricePulse/Tableaudebord1) |
| **Data Science / IA** | régression du prix à partir du titre (TF-IDF + Ridge), agent de prix avec LLM et garde-fous, filtrage sémantique, explicabilité |
| **Qualité / DevOps** | 200+ tests (unitaires, contrats, intégration, red teaming, qualité des données), API FastAPI, Docker Compose, test de charge Locust, rapport de santé |

**Tableau de bord** : [PricePulse sur Tableau Public](https://public.tableau.com/app/profile/salma.mourad/viz/PricePulse/Tableaudebord1) (comparaison des marketplaces, décote de
l'occasion sur eBay, évolution des prix, annonces rejetées).

## Architecture

```
                         POST /recommend-price  (FastAPI)
                                    │
                                    ▼
                     ┌──────────────────────────────┐
                     │  PriceController (Médiateur) │  orchestre, mesure les temps, gère les pannes
                     └──────────────────────────────┘
        ┌──────────────┬──────────────┼──────────────┬──────────────────┐
        ▼              ▼              ▼              ▼                  ▼
  Module A        Filtrage        Module B        Modèle de         Module C            Module D
  Sources         sémantique      MarketAnalyzer  régression        PricingAgent        PriceExplainer
  (en parallèle)  (bon produit,   (IQR, médiane,  (second avis,     (LLM + garde-fous,  (facteurs chiffrés,
  Amazon / eBay   pas            décote d'état)  mots du titre)    profils vendeur)    position marché)
  / Walmart       d'accessoires)
        │
        └── ProviderFactory : MarketProvider (classe abstraite) → AmazonProvider, EbayProvider, WalmartProvider

  Pipeline de données (run_pipeline.py)
  collect.py ──► data/raw/<source>_*.json.gz ──► extraction ──► nettoyage (même code que l'API) ──► contrôles qualité
        ──► PostgreSQL : raw.listings → core.products + core.price_history (historisation) → analytics.v_*
        ──► exports Tableau, profils de référence par source (dérive)
```

### Les quatre modules

**Module A — Sources (héritage, abstraction, polymorphisme).** `MarketProvider` est une classe abstraite
qui impose `fetch_listings()` et `clean_data()`. Chaque marketplace a son format natif et sa propre
conversion vers le DTO commun `PricePoint`. La `ProviderFactory` crée les sources par leur nom ou
dynamiquement (`"paquet.module:Classe"`). En mode *live*, un client HTTP résilient gère la rotation des
User-Agent et des proxys, les nouvelles tentatives (429, 5xx), la détection de captcha, et transforme toute
panne en `MarketUnreachableError` : une source en panne n'arrête pas les autres.

**Module B — Moteur d'analyse (encapsulation).** `MarketAnalyzer.analyze()` est la seule méthode publique :
filtrage IQR **par état** (un prix d'occasion n'est pas aberrant parce qu'il est bas), statistiques sur le
prix total (article + livraison), statistiques par état et par source, décote d'état mesurée.
`InsufficientDataError` est levée quand il reste moins de 5 annonces fiables.

**Module C — Agent IA (composition).** `PricingAgent` possède un client LLM (`rules`, `ollama` ou API
compatible OpenAI). Le code calcule une cible et une **fourchette autorisée** selon le profil vendeur
(`fast_sale`, `max_profit`, `optimizer`) et la marge minimale ; le LLM choisit le prix dans la fourchette
et rédige la justification en JSON. Une réponse hors fourchette, non numérique ou non JSON est écartée :
**le LLM ne peut pas inventer un prix**. Le backend `rules` (par défaut) fonctionne sans clé ni réseau.

**Module D — Explicabilité.** Chaque recommandation est accompagnée de ses facteurs chiffrés : prix de
référence, effet du profil, décote d'état, écarts entre marketplaces, valeurs aberrantes écartées,
estimation du modèle et mots du titre qui la font varier, contrainte de coût, position du prix dans le
marché, et un score de confiance (volume d'annonces, dispersion, accord modèle / marché).

## Données

Toutes les annonces sont réelles, collectées par `collect.py` et enregistrées brutes dans `data/raw/` :

| Source | Outil de collecte | Contenu |
|---|---|---|
| **Amazon** | Crawlbase (`amazon-serp`) | catalogue de 54 587 annonces (2 et 3 février 2026), puis collectes ciblées sur la liste de produits |
| **eBay** | Crawlbase (`ebay-serp`) ou API officielle eBay Browse | annonces « Achat immédiat », avec l'état (neuf, occasion, reconditionné) et la livraison |
| **Walmart** | Crawlbase (`walmart-serp`) | résultats de recherche (prix, note, avis) |

Les collectes ciblées portent sur une même liste de 25 produits courants (`data/search_terms.txt`) cherchés
sur les trois marketplaces le même jour, ce qui permet de comparer les prix d'un site à l'autre et de mesurer
la vraie décote d'occasion sur eBay. Les annonces Amazon de février et celles des collectes suivantes forment
l'historique des prix (`core.price_history`). Par prudence vis-à-vis des conditions d'utilisation
d'eBay, les collectes eBay ne sont pas publiées sur GitHub : `python collect.py --sources ebay` les recrée.

## Résultats

Chiffres obtenus sur les données réelles (collecte Amazon de février 2026 + collecte ciblée Amazon / eBay / Walmart
du 16 décembre 2026 sur 25 produits). Tous sont recalculés par `run_pipeline.py`, `train_model.py` et les notebooks ;
les principaux sont aussi visibles sur le [tableau de bord Tableau Public](https://public.tableau.com/app/profile/salma.mourad/viz/PricePulse/Tableaudebord1), construit à partir des CSV
de `outputs/tableau/`.

**Volumes** (exécution du pipeline sur PostgreSQL) :

| Source | Annonces brutes | Annonces valides | Taux de rejet |
|---|---|---|---|
| Amazon | 55 395 | 50 175 | 9,4 % |
| eBay | 1 500 | 1 457 | 2,9 % |
| Walmart | 713 | 700 | 1,8 % |
| **Total** | **57 608** | **52 332** | 9,2 % |

Contrôles qualité : statut **PASSED** ; chaque rejet est conservé avec son motif (`core.rejected_listings`).

**Qualité des données** (notebook 01) — le premier audit avait trouvé 756 « prix » textuels et 137 prix à 0.
La cause était dans la collecte : pour certaines annonces, le champ prix contient « 3.4 Fl Oz (Pack of 1) »
et l'ancien nettoyage le convertissait en 3,4 USD. Le nouveau nettoyage rejette ces annonces avec leur motif.
La collecte de décembre a révélé d'autres anomalies, toutes corrigées et testées : pages Amazon sans prix
(redemandées), champs décalés par le scraper (un nombre d'avis de 3,9 × 10^15 bloquait PostgreSQL), changement
de mise en page d'eBay (lecteur HTML propre au projet), prix eBay en fourchette (annonces à variantes rejetées).

| | Première version | PricePulse |
|---|---|---|
| Annonces exploitables | 50 444 (dont 893 prix faux) | 52 332 |
| Prix faux ou nuls | 893 | 0 (5 276 rejets tracés) |
| Produits catégorisés | 65,7 % | 88,9 % |
| Sources | Amazon seul | Amazon, eBay, Walmart |

**Comparaison des marketplaces** (notebook 02, annonces neuves et pertinentes) — sur les 19 produits présents
sur au moins deux marketplaces (au moins 3 annonces chacune), eBay est le moins cher pour 16 produits, Amazon pour 2,
Walmart pour 1 ; l'écart entre marketplaces dépasse souvent 20 %. Exemple : casque Sony WH-1000XM5, prix total
médian 287 USD sur Amazon, 148 USD sur eBay, 398 USD sur Walmart.

**Décote de l'occasion sur eBay** — médiane de 31 % sur 18 produits (la moitié entre 28 % et 38 %).

**Évolution des prix** (historisation dans `core.price_history`) — 48 produits Amazon retrouvés en février et en
décembre : prix médian en baisse de 8,7 % (promotions de fin d'année).

**Modèle de prix** (notebook 03, 51 247 annonces neuves, 10 250 de test) :

| Modèle | Erreur relative médiane | Prix à ±25 % | R² sur log(prix) |
|---|---|---|---|
| Référence : médiane de la catégorie | 55,0 % | 23,1 % | 0,14 |
| **Ridge sur TF-IDF du titre (retenu)** | **32,9 %** | **39,4 %** | **0,69** |
| Gradient boosting sur TF-IDF réduit (SVD) | 39,3 % | 33,8 % | 0,57 |

Le modèle est un second avis : seul, il ne suffirait pas à fixer un prix (il confond parfois produit et
accessoire, et ne voit pas l'état du produit).

**Exemple de recommandation** (`python recommend.py "Ninja air fryer" --persona fast_sale`) :

```
Prix recommandé : 109.99 USD  (fourchette 83.47 - 162.49, confiance moyenne)

Sur 107 annonces comparables (amazon, ebay, walmart), le prix total médian est de 162.49 USD (la moitié des
annonces entre 109.99 et 226.24 USD). Objectif choisi : vendre rapidement : le prix se place dans le quart le
moins cher des annonces comparables. Le modèle de régression, à partir de la description, estime le produit
à 95.31 USD. Prix recommandé : 109.99 USD.

Sources : amazon ok (45), ebay ok (55), walmart ok (38)
```

## Lancer le projet

Prérequis : Python 3.11+, PostgreSQL en local (le pipeline crée sa propre base `pricepulse`).

```bash
python -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env               # jeton Crawlbase, URL PostgreSQL

python collect.py --check          # vérifie les clés : 1 produit par source, rien n'est enregistré
python collect.py                  # collecte réelle des 25 produits sur Amazon, eBay et Walmart
python run_pipeline.py             # raw -> nettoyage -> qualité -> PostgreSQL -> exports
python train_model.py              # entraîne le modèle de prix (artifacts/)
python recommend.py "Ninja air fryer" --condition used --persona fast_sale
python run_api.py                  # http://127.0.0.1:8000/docs
pytest                             # tous les tests
python health_report.py            # rapport de santé dans outputs/health/
```

Sans PostgreSQL : `python run_pipeline.py --no-db` (tout fonctionne sauf l'historisation en base).
Avec Docker : `docker compose up --build` lance PostgreSQL et l'API.

Relancer `python run_pipeline.py` sur les mêmes fichiers ne charge rien de nouveau (un watermark par source) ;
après une nouvelle collecte, seuls les nouveaux prix sont historisés dans `core.price_history`.
`--full-refresh` recharge tout. Sans clés, le projet fonctionne sur les collectes déjà présentes dans `data/raw/`.

### API

```bash
curl -X POST http://127.0.0.1:8000/recommend-price -H "Content-Type: application/json" \
     -d '{"description": "yoga mat", "persona": "optimizer", "unit_cost": 12, "min_margin": 0.5}'
```

| Endpoint | Rôle |
|---|---|
| `POST /recommend-price` | recommandation (rapport complet : prix, justification, marché, explication, sources, temps) |
| `POST /jobs` puis `GET /jobs/{id}` | même chose en tâche de fond |
| `GET /health`, `GET /health/report` | état du service ; rapport de santé des sources et du modèle |
| `GET /providers`, `GET /personas` | sources actives, profils vendeur |

Codes d'erreur : `422` pas assez d'annonces fiables (le système refuse plutôt que d'inventer un prix),
`503` toutes les sources sont injoignables, `502` LLM indisponible.

### Utiliser un vrai LLM

Dans `.env` : `PRICEPULSE_LLM=ollama` (modèle local, `ollama pull llama3.1`) ou `PRICEPULSE_LLM=openai`
avec `OPENAI_API_KEY`. Le LLM sert aussi à trancher les cas limites du filtrage sémantique et, avec une API
compatible vision, à décrire une photo du produit (`image_url`).

## Assurance qualité

| Dossier | Ce qui est vérifié |
|---|---|
| `tests/unit` | conversions de champs, validation des DTO, sources, client HTTP (nouvelles tentatives, captcha, proxys), factory, IQR, filtrage sémantique, catégorisation, modèle, agent, dérive |
| `tests/contract` | contrats entre modules : schéma `PricePoint` produit par chaque source = ce qu'attendent l'analyseur et l'agent ; sérialisation JSON aller-retour |
| `tests/integration` | orchestrateur de bout en bout, source en panne, chargement incrémental et rollback sur SQLite |
| `tests/red_team` | médiane nulle, marge impossible, injection de prompt dans la description, LLM qui renvoie un prix inventé ou du texte, profils qui ne sortent jamais de leur fourchette |
| `tests/data_quality` | audit des données réelles (repris de l'audit QE du projet) |
| `tests/api` | endpoints, validation, codes d'erreur, tâches de fond |
| `load_tests/` | 100 utilisateurs simultanés avec Locust |

Métriques suivies : **exactitude** (prix valides, rapport cohérent avec les données), **résilience**
(panne d'une source, dérive du format, nouvelles tentatives), **confiance** (prix toujours dans la
fourchette du marché, justification limitée aux chiffres fournis).

**Test de charge** (Locust, 100 utilisateurs simultanés pendant 1 minute, API en un seul processus sur un
MacBook Air, mode snapshot) :

| Endpoint | Requêtes | Erreurs | Médiane | 95e centile | Max |
|---|---|---|---|---|---|
| `POST /recommend-price` | 2 206 | 0 (0 %) | 870 ms | 2 200 ms | 4 074 ms |
| `GET /health` | 460 | 0 (0 %) | 130 ms | 500 ms | 1 030 ms |
| **Total** | **2 666** (≈ 46 req/s) | **0** | 740 ms | 2 100 ms | 4 074 ms |

Aucune erreur sous charge. L'objectif fixé pour le 95e centile (< 2 s) est **légèrement dépassé** sur
`/recommend-price` (2,2 s) : le calcul (filtrage, statistiques, modèle) tourne dans un seul processus Python.
Piste : plusieurs workers uvicorn, ce qui suppose de sortir le suivi des tâches de fond de la mémoire (Redis).

## Structure

```
pricepulse/
  domain/          DTO (PricePoint, ProductQuery, MarketSummary, PriceReport...) et exceptions
  providers/       Module A : MarketProvider, Amazon, eBay, Walmart, factory, client HTTP résilient
  pipeline/        extraction, nettoyage, catégorisation, qualité, chargement PostgreSQL, exports
  analysis/        Module B : MarketAnalyzer
  ml/              modèle de régression du prix
  ai/              Module C : clients LLM, profils vendeur, filtrage sémantique, PricingAgent
  explainability/  Module D : PriceExplainer
  orchestrator/    PriceController (médiateur)
  api/             API FastAPI et tâches de fond
  monitoring/      rapport de santé, détection de dérive
sql/               schéma PostgreSQL, vues analytics, contrôles qualité, analyses
notebooks/         01 audit qualité · 02 analyse du marché · 03 modèle de prix · 04 démonstration
docs/              architecture et décisions d'architecture (ADR)
tests/  load_tests/
```

## Limites et pistes

- Une seule collecte eBay et Walmart (16 décembre 2026, 25 produits) : un produit absent de ces collectes
  ou trop rare dans le catalogue Amazon reçoit une réponse `422` au lieu d'une comparaison avec d'autres
  produits. En mode *live*, la recherche porte directement sur le produit.
- Pertinence des annonces fondée sur les mots du titre : la plupart des accessoires sont écartés, pas tous.
- Le format renvoyé par le scraper Walmart de Crawlbase peut évoluer : la conversion accepte plusieurs
  variantes de champs et `python collect.py --check` affiche ce qui est reçu.
- Planification : la collecte et le pipeline se lancent à la main (prochaine étape : tâche cron ou Airflow).
- Tâches de fond stockées en mémoire (en production : file de messages type Redis + Celery).
