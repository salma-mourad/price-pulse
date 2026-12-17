-- Variations de prix de plus de 50 % entre deux observations d'un même produit (à vérifier)
SELECT COUNT(*) FROM (
    SELECT price, LAG(price) OVER (PARTITION BY source, listing_id ORDER BY collected_at) AS previous_price
    FROM core.price_history
) t
WHERE previous_price IS NOT NULL AND ABS(price - previous_price) > 0.5 * previous_price;
