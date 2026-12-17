"""Recommandation de prix en ligne de commande (sans lancer l'API).

    python recommend.py "Sony WH-1000XM5 wireless headphones"
    python recommend.py "Ninja air fryer" --condition used --persona fast_sale
    python recommend.py "Stanley tumbler 40 oz" --cost 20 --margin 0.3 --json
"""
import argparse
import sys

from pricepulse.domain.exceptions import PricePulseError
from pricepulse.domain.models import Condition, ProductQuery, SellerPersona
from pricepulse.orchestrator.controller import PriceController


def main() -> int:
    parser = argparse.ArgumentParser(description="PricePulse : prix de vente recommandé")
    parser.add_argument("description")
    parser.add_argument("--condition", choices=[c.value for c in Condition], default="new")
    parser.add_argument("--persona", choices=[p.value for p in SellerPersona], default="optimizer")
    parser.add_argument("--cost", type=float, help="coût d'achat du produit")
    parser.add_argument("--margin", type=float, help="marge minimale (0.3 = 30 %%)")
    parser.add_argument("--sources", help="sources séparées par des virgules (ex. amazon,ebay)")
    parser.add_argument("--json", action="store_true", help="affiche le rapport complet en JSON")
    args = parser.parse_args()

    try:
        query = ProductQuery(description=args.description, condition=args.condition, persona=args.persona,
                             unit_cost=args.cost, min_margin=args.margin,
                             marketplaces=args.sources.split(",") if args.sources else None)
        report = PriceController.from_config().recommend(query)
    except PricePulseError as exc:
        print(f"Impossible de recommander un prix : {exc}")
        return 1

    if args.json:
        print(report.model_dump_json(indent=2))
        return 0
    rec = report.recommendation
    print(f"\nPrix recommandé : {rec.recommended_price:.2f} {rec.currency}  "
          f"(fourchette {rec.price_low:.2f} - {rec.price_high:.2f}, confiance {rec.confidence.value})")
    print(f"\n{rec.justification}\n")
    print("Facteurs :")
    for factor in report.explanation.factors:
        print(f"  - {factor.name} : {factor.effect}")
    if report.explanation.model_terms_up:
        print("  - Mots qui augmentent l'estimation du modèle : "
              + ", ".join(f"{w.term} (+{w.effect_pct:.0f} %)" for w in report.explanation.model_terms_up))
    print("\nSources : " + ", ".join(f"{s.provider} {'ok' if s.ok else 'ERREUR'} ({s.listings})" for s in report.sources))
    for warning in rec.warnings:
        print(f"  ! {warning}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
