# ADR 0001 — Le LLM rédige, le code fixe les limites du prix

**Contexte.** Un LLM peut proposer un prix sans rapport avec les données (hallucination), suivre une
instruction cachée dans la description du produit (injection de prompt) ou renvoyer un texte non structuré.

**Décision.** Le prix cible et la fourchette autorisée sont calculés par le code à partir des quartiles du
marché et du profil vendeur. Le LLM reçoit ces faits, choisit un prix **dans** la fourchette et rédige la
justification au format JSON. La réponse est validée (JSON, nombre fini, fourchette) ; sinon elle est
écartée et une justification déterministe est produite. La description du produit est transmise comme une
donnée, jamais comme une instruction.

**Conséquences.** Le prix final est toujours défendable par les données (vérifié par `tests/red_team`).
Le LLM apporte la formulation et l'arbitrage dans la fourchette, pas les chiffres. Le système fonctionne
sans LLM (backend `rules`), ce qui rend les tests reproductibles.
