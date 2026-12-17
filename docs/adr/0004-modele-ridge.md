# ADR 0004 — Régression Ridge sur le titre plutôt qu'un modèle plus complexe

**Contexte.** Le modèle doit estimer un prix à partir d'une description, et son estimation doit pouvoir
être expliquée au vendeur.

**Décision.** Régression Ridge sur TF-IDF du titre (mots et paires de mots), catégorie et options de vente,
avec log(1 + prix) comme cible. Comparée à la médiane de la catégorie et à un gradient boosting sur TF-IDF
réduit par SVD (notebook 03), elle obtient la meilleure erreur (R² 0,69 sur log(prix), erreur relative médiane 32,9 %).

**Conséquences.** La contribution de chaque mot est exacte (coefficient × poids TF-IDF), ce qui alimente
le module d'explicabilité. Le modèle reste un second avis pondéré, car il ne voit ni l'état du produit ni
la distinction produit / accessoire.
