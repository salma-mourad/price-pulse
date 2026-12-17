# ADR 0003 — Chargement incrémental par watermark et historisation des prix

**Contexte.** Les collectes se répètent ; il faut garder l'évolution des prix sans dupliquer les données,
et ne jamais laisser la base dans un état partiel.

**Décision.** Schémas `raw` (JSON d'origine), `core` (`products`, `price_history`, `rejected_listings`),
`etl` (exécutions, watermarks) et `analytics` (vues). Le watermark est la date de collecte la plus récente
chargée pour chaque source ; seules les annonces plus récentes sont chargées. La clé de `price_history` est
(source, annonce, date de collecte). Chargement et contrôles SQL sont dans une même transaction.

**Conséquences.** Le pipeline est idempotent (le relancer ne change rien) et chaque lot est tracé dans
`etl.pipeline_runs`. Limite : une annonce collectée avec une date plus ancienne que le watermark est ignorée
(acceptable car les collectes sont datées à l'exécution).
