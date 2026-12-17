# ADR 0005 — REST synchrone + tâches de fond plutôt que WebSockets

**Contexte.** En mode live, interroger plusieurs marketplaces prend plusieurs secondes.

**Décision.** `POST /recommend-price` reste synchrone (simple à intégrer et à tester) ; `POST /jobs` lance
la même recommandation en tâche de fond et `GET /jobs/{id}` renvoie le résultat. Les sources sont interrogées
en parallèle dans le contrôleur.

**Conséquences.** Pas de connexion persistante à gérer côté client. Le stockage des tâches est en mémoire :
suffisant pour une démonstration, à remplacer par Redis et un gestionnaire de tâches pour plusieurs instances.
