-- Demande (achats affichés le mois dernier, donnée Amazon) par tranche de prix, produits neufs
SELECT CASE
           WHEN price < 10 THEN '1. < 10'
           WHEN price < 25 THEN '2. 10-25'
           WHEN price < 50 THEN '3. 25-50'
           WHEN price < 100 THEN '4. 50-100'
           WHEN price < 500 THEN '5. 100-500'
           ELSE '6. >= 500'
       END                                                   AS tranche_prix,
       COUNT(*)                                              AS nb_produits,
       ROUND(AVG(product_rating), 2)                         AS note_moyenne,
       PERCENTILE_CONT(0.5) WITHIN GROUP (ORDER BY COALESCE(bought_last_month, 0)) AS achats_median,
       SUM(COALESCE(bought_last_month, 0))                   AS achats_total
FROM analytics.v_latest_prices
WHERE condition = 'new'
GROUP BY 1
ORDER BY 1;
