"""Entraîne le modèle de régression du prix sur les annonces neuves nettoyées par le pipeline (toutes sources).

    python train_model.py
"""
import json
import sys

import pandas as pd

from pricepulse import config
from pricepulse.ml.price_model import PriceModel


def main() -> int:
    if not config.PROCESSED_LISTINGS.exists():
        print("Fichier data/processed/listings.csv.gz absent : lancer d'abord python run_pipeline.py")
        return 1
    listings = pd.read_csv(config.PROCESSED_LISTINGS, low_memory=False)
    listings = listings[listings["condition"] == "new"]  # le modèle estime le prix d'un produit neuf
    model = PriceModel()
    metrics = model.train_and_evaluate(listings)
    model.save()
    print(json.dumps(metrics, indent=2, ensure_ascii=False))
    print(f"Modèle enregistré dans {config.PRICE_MODEL_PATH.relative_to(config.PROJECT_ROOT)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
