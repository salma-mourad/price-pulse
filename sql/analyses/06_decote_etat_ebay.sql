-- Décote de l'occasion et du reconditionné sur eBay, par produit (prix total médian / prix neuf médian)
WITH etats AS (
    SELECT search_term,
           PERCENTILE_CONT(0.5) WITHIN GROUP (ORDER BY total_price) FILTER (WHERE condition = 'new')         AS neuf,
           PERCENTILE_CONT(0.5) WITHIN GROUP (ORDER BY total_price) FILTER (WHERE condition = 'used')        AS occasion,
           PERCENTILE_CONT(0.5) WITHIN GROUP (ORDER BY total_price) FILTER (WHERE condition = 'refurbished') AS reconditionne,
           COUNT(*) FILTER (WHERE condition = 'new')  AS nb_neuf,
           COUNT(*) FILTER (WHERE condition = 'used') AS nb_occasion
    FROM analytics.v_latest_prices
    WHERE source = 'ebay' AND search_term IS NOT NULL AND relevant
    GROUP BY search_term
)
SELECT search_term, nb_neuf, nb_occasion,
       ROUND(neuf::numeric, 2)                                  AS prix_neuf_median,
       ROUND(occasion::numeric, 2)                              AS prix_occasion_median,
       ROUND((100 * (1 - occasion / NULLIF(neuf, 0)))::numeric, 1)      AS decote_occasion_pct,
       ROUND((100 * (1 - reconditionne / NULLIF(neuf, 0)))::numeric, 1) AS decote_reconditionne_pct
FROM etats
WHERE nb_neuf >= 5 AND nb_occasion >= 5
ORDER BY decote_occasion_pct DESC;
