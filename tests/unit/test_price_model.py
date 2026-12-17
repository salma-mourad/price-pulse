import numpy as np
import pandas as pd
import pytest

from pricepulse.domain.exceptions import ModelNotTrainedError
from pricepulse.ml.price_model import PriceModel


@pytest.fixture(scope="module")
def frame():
    rng = np.random.default_rng(0)
    rows = []
    for i in range(400):
        premium = i % 2 == 0
        rows.append({"title": f"{'premium titanium' if premium else 'basic plastic'} bottle model{i % 7}",
                     "category": "Sports & Outdoors", "is_prime": bool(i % 3), "free_shipping": True,
                     "price": float((80 if premium else 10) * rng.lognormal(0, 0.1))})
    return pd.DataFrame(rows)


def test_model_learns_price_level(frame):
    model = PriceModel(max_features=500)
    metrics = model.train_and_evaluate(frame)
    assert metrics["model"]["erreur_relative_mediane_pct"] < metrics["baseline_mediane_categorie"]["erreur_relative_mediane_pct"]
    assert model.predict("premium titanium bottle", "Sports & Outdoors") > 3 * model.predict("basic plastic bottle", "Sports & Outdoors")


def test_explanation_terms(frame):
    model = PriceModel(max_features=500).fit(PriceModel.prepare(frame))
    up, down = model.explain("premium titanium bottle", "Sports & Outdoors")
    assert {w.term for w in up} & {"premium", "titanium", "premium titanium"}
    assert all(w.effect_pct > 0 for w in up) and all(w.effect_pct < 0 for w in down)


def test_untrained_model_raises():
    with pytest.raises(ModelNotTrainedError):
        PriceModel().predict("anything")


def test_save_and_load(tmp_path, frame):
    model = PriceModel(max_features=500).fit(PriceModel.prepare(frame))
    model.save(tmp_path / "m.joblib", tmp_path / "metrics.json")
    assert PriceModel.load(tmp_path / "m.joblib").predict("premium titanium bottle") > 0
