# ADR 0002 — Collecte réelle enregistrée, puis recherche hors ligne dans les collectes

**Contexte.** La première version n'avait de données réelles que pour Amazon (février 2026) ; eBay et
Walmart étaient simulés. Un outil de prix n'a de valeur que s'il compare de vrais prix. Par ailleurs,
interroger les marketplaces à chaque requête coûte (Crawlbase est payant au-delà de l'offre gratuite) et
rend les tests dépendants du réseau.

**Décision.** Les trois sources sont réelles et collectées avec Crawlbase (scrapers `amazon-serp`,
`ebay-serp`, `walmart-serp`) : un seul compte et un seul jeton, et Amazon comme Walmart n'offrent pas
d'API de recherche publique. Pour eBay, l'API officielle Browse (jeton OAuth « client credentials ») est
disponible en option (`EBAY_LIVE_TOOL=api`) ; elle n'est pas le choix par défaut car son activation en
production impose une démarche de conformité (notifications de suppression de comptes) inadaptée à un
projet qui conserve des annonces.

`collect.py` interroge les trois sources pour une même liste de produits (`data/search_terms.txt`) et
enregistre chaque collecte, brute, dans `data/raw/<source>_<outil>_<date>.json.gz`. Le pipeline et l'API
travaillent ensuite sur ces fichiers (mode `snapshot`) ; le mode `live` reste disponible pour interroger
une marketplace en direct.

**Conséquences.** Les résultats sont reproductibles et les tests tournent sans réseau. La liste de
produits commune permet de comparer les marketplaces et de mesurer la vraie décote d'occasion sur eBay.
Les enchères eBay sont exclues (un prix d'enchère en cours n'est pas un prix de vente), l'identité des
vendeurs n'est pas conservée et les collectes eBay ne sont pas publiées. Les données ne sont fraîches qu'à la date de la dernière collecte : il faut
relancer `collect.py` régulièrement (planification : prochaine étape).
