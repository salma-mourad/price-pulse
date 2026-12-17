"""Étape 5 : exports pour l'analyse (Tableau Public) et profils de référence du monitoring."""
from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any, Optional

import numpy as np
import pandas as pd

from pricepulse import config
from pricepulse.pipeline.db import Database
from pricepulse.providers.factory import ProviderFactory

PRICE_BINS = [0, 10, 25, 50, 100, 250, 500, 1000, np.inf]
MIN_SHARE_OF_MEDIAN = 0.3
PRICE_LABELS = ["<10", "10-25", "25-50", "50-100", "100-250", "250-500", "500-1000", ">=1000"]


def _targeted(listings: pd.DataFrame) -> pd.DataFrame:
    """Annonces pertinentes des collectes ciblées, sans les prix très bas qui trahissent un accessoire.

    Une annonce à moins de 30 % du prix médian du produit (même état, toutes sources) est presque toujours
    un accessoire qui a échappé au filtrage sémantique : elle est écartée des comparaisons.
    """
    targeted = listings[listings["search_term"].notna() & (listings["relevant"] == True)]  # noqa: E712
    if targeted.empty:
        return targeted
    reference = targeted.groupby(["search_term", "condition"])["total_price"].transform("median")
    return targeted[targeted["total_price"] >= MIN_SHARE_OF_MEDIAN * reference]


def marketplace_comparison(listings: pd.DataFrame, min_listings: int = 3) -> pd.DataFrame:
    """Prix total médian par produit recherché, source et état (au moins `min_listings` annonces)."""
    targeted = _targeted(listings)
    columns = ["search_term", "source", "condition", "nb_annonces", "prix_total_median", "livraison_moyenne"]
    if targeted.empty:
        return pd.DataFrame(columns=columns)
    table = (targeted.groupby(["search_term", "source", "condition"])
             .agg(nb_annonces=("listing_id", "count"), prix_total_median=("total_price", "median"),
                  livraison_moyenne=("shipping_cost", "mean"))
             .round(2).reset_index())
    return table[table["nb_annonces"] >= min_listings][columns]


def ebay_depreciation(listings: pd.DataFrame, min_listings: int = 5) -> pd.DataFrame:
    """Décote de l'occasion par rapport au neuf sur eBay, par produit recherché."""
    ebay = _targeted(listings)
    ebay = ebay[(ebay["source"] == "ebay") & ebay["condition"].isin(["new", "used"])]
    columns = ["search_term", "nb_neuf", "prix_neuf_median", "nb_occasion", "prix_occasion_median", "decote_pct"]
    if ebay.empty:
        return pd.DataFrame(columns=columns)
    stats = ebay.groupby(["search_term", "condition"])["total_price"].agg(["count", "median"]).unstack("condition")
    if ("count", "used") not in stats.columns or ("count", "new") not in stats.columns:
        return pd.DataFrame(columns=columns)
    table = pd.DataFrame({
        "nb_neuf": stats[("count", "new")], "prix_neuf_median": stats[("median", "new")],
        "nb_occasion": stats[("count", "used")], "prix_occasion_median": stats[("median", "used")],
    }).dropna()
    table = table[(table["nb_neuf"] >= min_listings) & (table["nb_occasion"] >= min_listings)]
    table["decote_pct"] = (1 - table["prix_occasion_median"] / table["prix_neuf_median"]) * 100
    return table.round(1).reset_index()[columns].sort_values("decote_pct", ascending=False)


def price_evolution(listings: pd.DataFrame) -> pd.DataFrame:
    """Produits Amazon observés à deux dates : premier et dernier prix, variation en %."""
    amazon = listings[listings["source"] == "amazon"].copy()
    columns = ["listing_id", "title", "category", "date_debut", "prix_debut", "date_fin", "prix_fin", "variation_pct"]
    if amazon.empty:
        return pd.DataFrame(columns=columns)
    amazon["date"] = pd.to_datetime(amazon["collected_at"], utc=True, format="ISO8601").dt.date
    amazon = amazon.sort_values("date")
    tracked = amazon.groupby("listing_id").filter(lambda rows: rows["date"].nunique() > 1)
    if tracked.empty:
        return pd.DataFrame(columns=columns)
    grouped = tracked.groupby("listing_id")
    table = pd.DataFrame({
        "title": grouped["title"].last(), "category": grouped["category"].last(),
        "date_debut": grouped["date"].first(), "prix_debut": grouped["price"].first(),
        "date_fin": grouped["date"].last(), "prix_fin": grouped["price"].last(),
    })
    table["variation_pct"] = ((table["prix_fin"] / table["prix_debut"] - 1) * 100).round(1)
    return table.reset_index()[columns].sort_values("variation_pct")


def export_tableau(listings: pd.DataFrame, rejected: pd.DataFrame, out_dir: Optional[Path] = None) -> list[Path]:
    """Tableau Public ne se connecte pas à PostgreSQL : on lui fournit des CSV."""
    out_dir = out_dir or config.OUTPUT_DIR / "tableau"
    out_dir.mkdir(parents=True, exist_ok=True)
    slim = listings[["source", "listing_id", "title", "category", "condition", "price", "shipping_cost", "total_price",
                     "product_rating", "reviews_count", "seller_rating", "bought_last_month", "sponsored",
                     "free_shipping", "search_term", "relevant", "collected_at"]].copy()
    slim["price_band"] = pd.cut(slim["total_price"], PRICE_BINS, right=False, labels=PRICE_LABELS)
    paths = [out_dir / name for name in ("listings.csv", "category_summary.csv", "marketplace_comparison.csv",
                                         "rejections.csv", "decote_ebay.csv", "evolution_prix.csv")]
    slim.to_csv(paths[0], index=False)
    summary = (
        listings[listings["condition"] == "new"].groupby("category")
        .agg(nb_produits=("listing_id", "count"), prix_median=("total_price", "median"), prix_moyen=("total_price", "mean"),
             note_moyenne=("product_rating", "mean"), pct_sponsorisees=("sponsored", "mean"),
             achats_mois_dernier=("bought_last_month", "sum"))
        .round(2)
        .sort_values("nb_produits", ascending=False)
    )
    summary["pct_sponsorisees"] = (summary["pct_sponsorisees"] * 100).round(1)
    summary.to_csv(paths[1])
    marketplace_comparison(listings).to_csv(paths[2], index=False)
    rejected.groupby(["source", "reason"]).size().rename("nb").sort_values(ascending=False).to_csv(paths[3])
    ebay_depreciation(listings).to_csv(paths[4], index=False)
    price_evolution(listings).to_csv(paths[5], index=False)
    return paths


def export_sql_analyses(db: Database, out_dir: Optional[Path] = None) -> list[Path]:
    out_dir = out_dir or config.OUTPUT_DIR / "analyses"
    out_dir.mkdir(parents=True, exist_ok=True)
    paths = []
    for sql_file in sorted((config.SQL_DIR / "analyses").glob("*.sql")):
        frame = db.query_df(sql_file.read_text(encoding="utf-8"))
        path = out_dir / f"{sql_file.stem}.csv"
        frame.to_csv(path, index=False)
        paths.append(path)
    return paths


def _profile(source: str, records: list[dict[str, Any]], listings: pd.DataFrame, rejection_rate: float) -> dict:
    log_prices = np.log1p(listings["price"].to_numpy())
    edges = np.quantile(log_prices, np.linspace(0, 1, 11))
    edges[0], edges[-1] = -np.inf, np.inf
    counts, _ = np.histogram(log_prices, bins=edges)
    terms = sorted({str(r.get("search_term")) for r in records if r.get("search_term")})
    return {
        "source": source,
        "source_file": records[0].get("_source_file") if records else None,
        # empreinte de la liste de produits collectés : on ne compare que des collectes de même périmètre
        "terms_signature": hashlib.sha1("|".join(terms).encode()).hexdigest()[:12] if terms else "catalogue",
        "n_listings": int(len(listings)),
        "field_completeness": ProviderFactory.create(source, mode="snapshot").schema_completeness(records),
        "rejection_rate": round(rejection_rate, 4),
        "price_quantiles": {str(q): round(float(listings["price"].quantile(q)), 2) for q in (0.05, 0.25, 0.5, 0.75, 0.95)},
        "log_price_bin_edges": [float(e) if np.isfinite(e) else ("inf" if e > 0 else "-inf") for e in edges],
        "log_price_bin_shares": [round(float(c) / len(log_prices), 6) for c in counts],
        "category_shares": {k: round(float(v), 4) for k, v in listings["category"].value_counts(normalize=True).items()},
    }


def build_reference_profiles(records: list[dict[str, Any]], listings: pd.DataFrame) -> dict[str, dict]:
    """Photographie de la collecte la plus récente de chaque source : référence pour détecter une dérive."""
    profiles = {}
    for source in sorted(listings["source"].unique()):
        latest = listings[listings["source"] == source]["source_file"].dropna().max()
        src_records = [r for r in records if r.get("_source") == source and r.get("_source_file") == latest]
        src_listings = listings[(listings["source"] == source) & (listings["source_file"] == latest)]
        if src_listings.empty or not src_records:
            continue
        rejection_rate = 1 - len(src_listings) / len(src_records)
        profiles[source] = _profile(source, src_records, src_listings, rejection_rate)
    return profiles


def save_json(payload: dict, path: Path) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, indent=2, ensure_ascii=False, default=str), encoding="utf-8")
    return path
