-- Relation entre la note produit et le prix (produits avec au moins 50 avis)
SELECT ROUND(product_rating::numeric, 1)                                       AS note,
       COUNT(*)                                                                AS nb_produits,
       ROUND(PERCENTILE_CONT(0.5) WITHIN GROUP (ORDER BY price)::numeric, 2)   AS prix_median
FROM analytics.v_latest_prices
WHERE reviews_count >= 50 AND product_rating IS NOT NULL
GROUP BY 1
HAVING COUNT(*) >= 20
ORDER BY 1;
