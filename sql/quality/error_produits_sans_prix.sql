-- Tout produit chargé a au moins une observation de prix
SELECT COUNT(*)
FROM core.products p
WHERE NOT EXISTS (
    SELECT 1 FROM core.price_history h WHERE h.source = p.source AND h.listing_id = p.listing_id
);
