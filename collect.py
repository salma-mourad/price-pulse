"""Collecte réelle des annonces sur Amazon, eBay et Walmart.

Chaque source est enregistrée dans un nouveau fichier data/raw/<source>_<outil>_<date>.json.gz.
`python run_pipeline.py` le charge ensuite de façon incrémentale (seuls les nouveaux prix sont historisés).

    python collect.py --check                    # test rapide : 1 produit par source, affiche ce qui est reçu
    python collect.py                            # tous les produits de data/search_terms.txt, sur les 3 sources
    python collect.py --sources ebay,walmart     # seulement certaines sources
    python collect.py "Ninja air fryer" "yoga mat"

Clé nécessaire dans .env : CRAWLBASE_NORMAL_TOKEN (les trois sources passent par Crawlbase).
Option : EBAY_LIVE_TOOL=api avec EBAY_CLIENT_ID / EBAY_CLIENT_SECRET pour utiliser l'API officielle eBay.
Coût : 1 à 2 requêtes Crawlbase par produit et par source ; les pages eBay et Walmart sont rendues par un navigateur (plus de crédits).
"""
import argparse
import json
import sys
from datetime import datetime, timezone

from pricepulse import config
from pricepulse.domain.exceptions import MarketUnreachableError
from pricepulse.providers.amazon import AmazonProvider
from pricepulse.providers.ebay import EbayProvider
from pricepulse.providers.snapshot import save_snapshot
from pricepulse.providers.walmart import WalmartProvider

TOOLS = {"amazon": "crawlbase", "ebay": "crawlbase", "walmart": "crawlbase"}
LIMITS = {"amazon": 60, "ebay": 100, "walmart": 60}


def load_terms(args) -> list[str]:
    terms = list(args.terms)
    if not terms:
        lines = config.SEARCH_TERMS_FILE.read_text(encoding="utf-8").splitlines()
        terms = [line.strip() for line in lines if line.strip() and not line.startswith("#")]
    return terms[:1] if args.check else terms


def make_provider(name: str):
    return {"amazon": AmazonProvider, "ebay": EbayProvider, "walmart": WalmartProvider}[name](mode="live")


def collect_source(name: str, terms: list[str], check: bool) -> dict:
    provider = make_provider(name)
    collected_at = datetime.now(timezone.utc).isoformat(timespec="seconds")
    products, seen, errors = [], set(), []
    for term in terms:
        try:
            raw = provider.fetch_listings(term, limit=LIMITS[name])
        except MarketUnreachableError as exc:
            errors.append(f"{term} : {exc.reason}")
            print(f"  ! {name} | {term} : {exc.reason}")
            if "absent" in exc.reason or "refusées" in exc.reason:  # clé manquante : inutile de continuer
                break
            continue
        new = []
        for item in raw:
            key = provider.raw_listing_id(item)
            if key in seen:
                continue
            seen.add(key)
            new.append(dict(item, collected_at=collected_at, search_term=term))
        products.extend(new)
        valid, rejected = provider.clean_data(new)
        print(f"  {name:8} | {term:40} {len(new):4} annonces, {len(valid):4} valides")
        if check and new:
            print(f"      champs reçus : {sorted(k for k in new[0] if not k.startswith('_'))}")
            if valid:
                print(f"      exemple : {valid[0].title[:60]} | {valid[0].price} {valid[0].currency} | {valid[0].condition.value}")
            if rejected:
                print(f"      rejets : {sorted({r['reason'] for r in rejected})}")
    if check:  # réponse brute enregistrée pour pouvoir vérifier le format reçu
        crawlbase = getattr(provider, "crawlbase", None)
        body = getattr(crawlbase, "last_body", None) if crawlbase else None
        if body is not None:
            path = config.OUTPUT_DIR / "check" / f"{name}_reponse.json"
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(json.dumps(body, ensure_ascii=False, indent=2)[:200_000], encoding="utf-8")
            print(f"      réponse brute : {path.relative_to(config.PROJECT_ROOT)} (clés : {sorted(body)[:12]})")
        html = getattr(crawlbase, "last_html", None) if crawlbase else None
        if html:
            page = config.OUTPUT_DIR / "check" / f"{name}_page.html"
            page.write_text(html, encoding="utf-8")
            print(f"      page HTML : {page.relative_to(config.PROJECT_ROOT)}")
    result = {"source": name, "annonces": len(products), "erreurs": len(errors)}
    if products and not check:
        path = save_snapshot(name, getattr(provider, "collection_tool", TOOLS[name]), products, collected_at)
        result["fichier"] = str(path.relative_to(config.PROJECT_ROOT)) if path.is_relative_to(config.PROJECT_ROOT) else str(path)
    return result


def main() -> int:
    parser = argparse.ArgumentParser(description="Collecte réelle Amazon / eBay / Walmart")
    parser.add_argument("terms", nargs="*", help="produits à chercher (par défaut : data/search_terms.txt)")
    parser.add_argument("--sources", default="amazon,ebay,walmart")
    parser.add_argument("--check", action="store_true", help="1 produit par source, sans rien enregistrer")
    args = parser.parse_args()

    terms = load_terms(args)
    sources = [s.strip() for s in args.sources.split(",") if s.strip() in TOOLS]
    print(f"{len(terms)} produit(s), sources : {', '.join(sources)}")
    results = [collect_source(name, terms, args.check) for name in sources]
    print("\nRésumé :")
    print(json.dumps(results, ensure_ascii=False, indent=2))
    if args.check:
        print("\nTest terminé (rien n'a été enregistré). Si tout est correct : python collect.py")
    return 0 if any(r["annonces"] for r in results) else 1


if __name__ == "__main__":
    sys.exit(main())
