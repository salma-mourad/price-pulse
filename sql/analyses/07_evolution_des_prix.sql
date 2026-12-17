-- Historisation : produits Amazon observés à plusieurs dates (février puis collectes suivantes)
SELECT p.category,
       COUNT(DISTINCT c.listing_id)                                                     AS nb_produits_suivis,
       ROUND(PERCENTILE_CONT(0.5) WITHIN GROUP (ORDER BY c.variation_pct)::numeric, 1)  AS variation_mediane_pct,
       ROUND(100.0 * AVG(CASE WHEN c.variation_pct < 0 THEN 1 ELSE 0 END), 1)           AS pct_en_baisse,
       ROUND(100.0 * AVG(CASE WHEN c.variation_pct > 0 THEN 1 ELSE 0 END), 1)           AS pct_en_hausse
FROM analytics.v_price_changes c
JOIN core.products p USING (source, listing_id)
WHERE c.variation_pct IS NOT NULL
GROUP BY p.category
ORDER BY nb_produits_suivis DESC;
