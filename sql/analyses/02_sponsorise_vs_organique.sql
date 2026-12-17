-- Les annonces sponsorisées sont-elles plus chères que les résultats organiques ? (prix médians par catégorie)
-- (l'indicateur Prime n'est renseigné que pour 0,6 % des annonces collectées : il n'est pas exploitable)
SELECT category,
       COUNT(*) FILTER (WHERE sponsored)                                                             AS nb_sponsorisees,
       COUNT(*) FILTER (WHERE NOT sponsored)                                                         AS nb_organiques,
       ROUND((PERCENTILE_CONT(0.5) WITHIN GROUP (ORDER BY price) FILTER (WHERE sponsored))::numeric, 2)     AS median_sponsorisees,
       ROUND((PERCENTILE_CONT(0.5) WITHIN GROUP (ORDER BY price) FILTER (WHERE NOT sponsored))::numeric, 2) AS median_organiques
FROM analytics.v_latest_prices
GROUP BY category
HAVING COUNT(*) FILTER (WHERE sponsored) >= 30
ORDER BY category;
