-- Aucun prix nul ou négatif dans l'historique
SELECT COUNT(*) FROM core.price_history WHERE price <= 0;
