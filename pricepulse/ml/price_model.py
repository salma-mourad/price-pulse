"""Modèle de régression du prix (partie Data Science).

Question : à partir de la seule description d'un produit (titre), de sa catégorie et
de ses options de vente (Prime, livraison gratuite), à quel prix ce type de produit
se vend-il sur Amazon ?

- cible : log(1 + prix), car les prix sont très asymétriques (la plupart sous 50 USD,
  quelques-uns à plusieurs milliers) ;
- variables : TF-IDF des mots et paires de mots du titre, catégorie (one-hot),
  indicateurs Prime et livraison gratuite ;
- modèle : régression Ridge (linéaire régularisée). Elle est choisie parce qu'elle est
  explicable : la contribution de chaque mot du titre au prix est lisible directement
  (module d'explicabilité). Le notebook 03 la compare à d'autres modèles.

Ce modèle donne une estimation indépendante des annonces trouvées : l'agent s'en sert
comme second avis, et l'écart entre les deux entre dans le score de confiance.
"""
from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path
from typing import Optional

import joblib
import numpy as np
import pandas as pd
from scipy import sparse
from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.linear_model import Ridge
from sklearn.metrics import mean_absolute_error, median_absolute_error, r2_score
from sklearn.model_selection import train_test_split
from sklearn.preprocessing import OneHotEncoder

from pricepulse import config
from pricepulse.domain.exceptions import ModelNotTrainedError
from pricepulse.domain.models import WordContribution

MIN_PRICE, MAX_PRICE = 1.0, 5000.0


@dataclass
class TermEffect:
    term: str
    contribution: float  # sur l'échelle log


class PriceModel:
    def __init__(self, alpha: float = 1.0, max_features: int = 40_000):
        self.alpha = alpha
        self.max_features = max_features
        self.vectorizer: Optional[TfidfVectorizer] = None
        self.encoder: Optional[OneHotEncoder] = None
        self.regressor: Optional[Ridge] = None
        self.metrics: dict = {}

    # ------------------------------------------------------------------ préparation
    @staticmethod
    def prepare(listings: pd.DataFrame) -> pd.DataFrame:
        frame = listings[(listings["price"] >= MIN_PRICE) & (listings["price"] <= MAX_PRICE)].copy()
        frame["is_prime"] = frame["is_prime"].astype(bool)
        frame["free_shipping"] = frame["free_shipping"].astype(bool)
        return frame.reset_index(drop=True)

    def _features(self, frame: pd.DataFrame, fit: bool = False):
        titles = frame["title"].fillna("").str.lower()
        categories = frame[["category"]].fillna("Other")
        if fit:
            self.vectorizer = TfidfVectorizer(ngram_range=(1, 2), min_df=3, max_features=self.max_features,
                                              sublinear_tf=True, token_pattern=r"(?u)\b[\w-]{2,}\b")
            self.encoder = OneHotEncoder(handle_unknown="ignore")
            text = self.vectorizer.fit_transform(titles)
            cats = self.encoder.fit_transform(categories)
        else:
            text = self.vectorizer.transform(titles)
            cats = self.encoder.transform(categories)
        flags = sparse.csr_matrix(frame[["is_prime", "free_shipping"]].astype(float).to_numpy())
        return sparse.hstack([text, cats, flags]).tocsr()

    # ------------------------------------------------------------------ entraînement
    def fit(self, frame: pd.DataFrame) -> "PriceModel":
        x = self._features(frame, fit=True)
        self.regressor = Ridge(alpha=self.alpha)
        self.regressor.fit(x, np.log1p(frame["price"].to_numpy()))
        return self

    def train_and_evaluate(self, listings: pd.DataFrame, seed: int = config.RANDOM_SEED) -> dict:
        frame = self.prepare(listings)
        train, test = train_test_split(frame, test_size=0.2, random_state=seed)
        best = None
        for alpha in (0.3, 1.0, 3.0):  # petite recherche de régularisation sur une validation interne
            inner_train, valid = train_test_split(train, test_size=0.2, random_state=seed)
            candidate = PriceModel(alpha=alpha, max_features=self.max_features).fit(inner_train)
            error = median_absolute_error(np.log1p(valid["price"]), np.log1p(candidate.predict_frame(valid)))
            if best is None or error < best[1]:
                best = (alpha, error)
        self.alpha = best[0]
        self.fit(train)
        predictions = self.predict_frame(test)
        baseline = test["category"].map(train.groupby("category")["price"].median()).fillna(train["price"].median())
        self.metrics = {
            "n_train": int(len(train)), "n_test": int(len(test)), "alpha": self.alpha,
            "model": _scores(test["price"], predictions),
            "baseline_mediane_categorie": _scores(test["price"], baseline),
        }
        self.fit(frame)  # modèle final entraîné sur toutes les données
        self.metrics["n_final"] = int(len(frame))
        return self.metrics

    # ------------------------------------------------------------------ prédiction
    def _check(self) -> None:
        if self.regressor is None:
            raise ModelNotTrainedError("modèle non entraîné : lancer python train_model.py")

    def predict_frame(self, frame: pd.DataFrame) -> np.ndarray:
        self._check()
        return np.expm1(self.regressor.predict(self._features(frame)))

    def _single(self, title: str, category: str, is_prime: bool, free_shipping: bool) -> pd.DataFrame:
        return pd.DataFrame([{"title": title, "category": category or "Other", "is_prime": is_prime,
                              "free_shipping": free_shipping}])

    def predict(self, title: str, category: str = "Other", is_prime: bool = False, free_shipping: bool = True) -> float:
        return round(float(self.predict_frame(self._single(title, category, is_prime, free_shipping))[0]), 2)

    def explain(self, title: str, category: str = "Other", is_prime: bool = False, free_shipping: bool = True,
                top: int = 5) -> tuple[list[WordContribution], list[WordContribution]]:
        """Contribution de chaque mot du titre : coefficient × poids TF-IDF (modèle linéaire, donc exact)."""
        self._check()
        frame = self._single(title, category, is_prime, free_shipping)
        x = self._features(frame)
        n_terms = len(self.vectorizer.vocabulary_)
        row = x[0, :n_terms].tocoo()
        names = self.vectorizer.get_feature_names_out()
        effects = [TermEffect(names[j], float(v * self.regressor.coef_[j])) for j, v in zip(row.col, row.data)]
        effects.sort(key=lambda e: e.contribution)
        to_pct = lambda e: WordContribution(term=e.term, effect_pct=round((np.exp(e.contribution) - 1) * 100, 1))
        significant = [e for e in effects if abs(np.exp(e.contribution) - 1) >= 0.005]  # ignore les effets < 0,5 %
        down = [to_pct(e) for e in significant if e.contribution < 0][:top]
        up = [to_pct(e) for e in reversed(significant) if e.contribution > 0][:top]
        return up, down

    def top_terms(self, k: int = 15) -> dict[str, list[tuple[str, float]]]:
        self._check()
        names = self.vectorizer.get_feature_names_out()
        coefs = self.regressor.coef_[: len(names)]
        order = np.argsort(coefs)
        return {"plus_cher": [(names[i], round(float(coefs[i]), 3)) for i in order[::-1][:k]],
                "moins_cher": [(names[i], round(float(coefs[i]), 3)) for i in order[:k]]}

    # ------------------------------------------------------------------ persistance
    def save(self, path: Path = config.PRICE_MODEL_PATH, metrics_path: Path = config.MODEL_METRICS_PATH) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        joblib.dump(self, path)
        metrics_path.write_text(json.dumps(self.metrics, indent=2, ensure_ascii=False), encoding="utf-8")

    @staticmethod
    def load(path: Path = config.PRICE_MODEL_PATH) -> "PriceModel":
        if not Path(path).exists():
            raise ModelNotTrainedError(f"modèle absent ({path}) : lancer python train_model.py")
        return joblib.load(path)


def _scores(actual: pd.Series, predicted) -> dict:
    actual = np.asarray(actual, dtype=float)
    predicted = np.asarray(predicted, dtype=float)
    ape = np.abs(predicted - actual) / actual
    return {
        "mae": round(float(mean_absolute_error(actual, predicted)), 2),
        "erreur_absolue_mediane": round(float(median_absolute_error(actual, predicted)), 2),
        "erreur_relative_mediane_pct": round(float(np.median(ape) * 100), 1),
        "part_a_moins_de_25pct": round(float(np.mean(ape <= 0.25) * 100), 1),
        "r2_log": round(float(r2_score(np.log1p(actual), np.log1p(predicted))), 3),
    }
