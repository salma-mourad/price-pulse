-- Chaque prix historisé doit correspondre à un produit connu
SELECT COUNT(*)
FROM core.price_history h
LEFT JOIN core.products p ON p.source = h.source AND p.listing_id = h.listing_id
WHERE p.listing_id IS NULL;
