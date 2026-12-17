-- Les notes produit sont comprises entre 0 et 5
SELECT COUNT(*) FROM core.price_history WHERE product_rating < 0 OR product_rating > 5;
