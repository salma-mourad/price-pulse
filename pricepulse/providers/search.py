"""Moteur de recherche local utilisé en mode hors ligne (recherche dans les annonces collectées).

Il joue le rôle du moteur de recherche d'une marketplace : à partir d'une requête
texte, il renvoie les annonces dont le titre est le plus proche (TF-IDF + cosinus).
"""
from __future__ import annotations

from typing import Any, Callable, Sequence

import numpy as np
from sklearn.feature_extraction.text import TfidfVectorizer


class ListingIndex:
    def __init__(self, records: Sequence[dict[str, Any]], title_getter: Callable[[dict], str]):
        self.records = list(records)
        titles = [str(title_getter(r) or "") for r in self.records]
        self._vectorizer = TfidfVectorizer(
            lowercase=True, ngram_range=(1, 2), min_df=1, sublinear_tf=True, token_pattern=r"(?u)\b[\w-]{2,}\b"
        )
        self._matrix = self._vectorizer.fit_transform(titles) if titles else None

    def search(self, query: str, limit: int = 60, min_score: float = 0.12) -> list[dict[str, Any]]:
        if self._matrix is None or not query.strip():
            return []
        query_vector = self._vectorizer.transform([query])
        if query_vector.nnz == 0:
            return []
        scores = (self._matrix @ query_vector.T).toarray().ravel()
        candidates = np.where(scores >= min_score)[0]
        if candidates.size == 0:
            return []
        best = candidates[np.argsort(-scores[candidates])][:limit]
        return [dict(self.records[i], _search_score=round(float(scores[i]), 4)) for i in best]

    def __len__(self) -> int:
        return len(self.records)
