-- Même produit, trois marketplaces : prix total médian (article + livraison) des annonces neuves
-- et écart de chaque source par rapport à la source la moins chère
WITH neuf AS (
    SELECT search_term, source, nb_annonces, prix_total_median
    FROM analytics.v_marketplace_comparison
    WHERE condition = 'new' AND nb_annonces >= 3
)
SELECT search_term, source, nb_annonces, prix_total_median,
       ROUND(100.0 * (prix_total_median / MIN(prix_total_median) OVER (PARTITION BY search_term) - 1), 1)
           AS ecart_vs_moins_cher_pct
FROM neuf
ORDER BY search_term, prix_total_median;
