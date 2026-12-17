-- Annonces rejetées par le nettoyage, par lot et par motif
SELECT batch_id, reason AS motif, COUNT(*) AS nb
FROM core.rejected_listings
GROUP BY batch_id, reason
ORDER BY batch_id DESC, nb DESC;
