-- Vues d'analyse (PostgreSQL). Recréées à chaque exécution du pipeline.

-- Dernier prix connu de chaque produit
CREATE OR REPLACE VIEW analytics.v_latest_prices AS
SELECT DISTINCT ON (h.source, h.listing_id)
       h.source, h.listing_id, p.title, p.category, h.condition, h.price, h.shipping_cost,
       h.price + h.shipping_cost AS total_price, h.currency, h.product_rating, h.reviews_count, h.seller_rating,
       h.bought_last_month, h.is_prime, h.sponsored, h.free_shipping, h.search_term, h.collected_at, h.relevant
FROM core.price_history h
JOIN core.products p USING (source, listing_id)
ORDER BY h.source, h.listing_id, h.collected_at DESC;

-- Statistiques de prix par catégorie (produits neufs, toutes sources)
CREATE OR REPLACE VIEW analytics.v_category_prices AS
SELECT category,
       COUNT(*)                                                      AS nb_produits,
       ROUND(AVG(price), 2)                                          AS prix_moyen,
       ROUND(PERCENTILE_CONT(0.5)  WITHIN GROUP (ORDER BY price)::numeric, 2) AS prix_median,
       ROUND(PERCENTILE_CONT(0.25) WITHIN GROUP (ORDER BY price)::numeric, 2) AS q1,
       ROUND(PERCENTILE_CONT(0.75) WITHIN GROUP (ORDER BY price)::numeric, 2) AS q3,
       ROUND(AVG(product_rating), 2)                                 AS note_moyenne,
       ROUND(100.0 * AVG(CASE WHEN sponsored THEN 1 ELSE 0 END), 1)  AS pct_sponsorisees,
       SUM(COALESCE(bought_last_month, 0))                           AS achats_mois_dernier
FROM analytics.v_latest_prices
WHERE condition = 'new'
GROUP BY category;

-- Même produit recherché sur les trois marketplaces : prix total médian par source et par état
-- (seulement les annonces pertinentes : ni accessoire, ni autre modèle)
CREATE OR REPLACE VIEW analytics.v_marketplace_comparison AS
SELECT search_term, source, condition,
       COUNT(*)                                                                    AS nb_annonces,
       ROUND(PERCENTILE_CONT(0.5) WITHIN GROUP (ORDER BY total_price)::numeric, 2) AS prix_total_median,
       ROUND(AVG(shipping_cost), 2)                                                AS livraison_moyenne
FROM analytics.v_latest_prices
WHERE search_term IS NOT NULL AND relevant
GROUP BY search_term, source, condition;

-- Évolution des prix entre deux collectes (historisation) : variation par rapport à l'observation précédente
CREATE OR REPLACE VIEW analytics.v_price_changes AS
SELECT source, listing_id, collected_at, price,
       LAG(price) OVER w                                   AS prix_precedent,
       ROUND(100.0 * (price - LAG(price) OVER w) / NULLIF(LAG(price) OVER w, 0), 2) AS variation_pct
FROM core.price_history
WINDOW w AS (PARTITION BY source, listing_id ORDER BY collected_at);

-- Suivi des exécutions du pipeline
CREATE OR REPLACE VIEW analytics.v_pipeline_runs AS
SELECT run_id, batch_id, status, started_at, finished_at,
       EXTRACT(EPOCH FROM (finished_at - started_at))::int AS duree_s,
       rows_extracted, rows_valid, rows_rejected, rows_loaded, message
FROM etl.pipeline_runs
ORDER BY run_id DESC;
