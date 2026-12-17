"""Lance le pipeline de données.

    python run_pipeline.py                 # chargement incrémental dans PostgreSQL
    python run_pipeline.py --full-refresh  # vide les tables du projet et recharge tout
    python run_pipeline.py --no-db         # sans base : fichiers traités et exports seulement
"""
import argparse
import logging
import sys

from pricepulse import config
from pricepulse.pipeline.run import PipelineFailed, run_pipeline


def main() -> int:
    parser = argparse.ArgumentParser(description="Pipeline PricePulse")
    parser.add_argument("--full-refresh", action="store_true", help="recharge tout depuis les fichiers bruts")
    parser.add_argument("--no-db", action="store_true", help="n'utilise pas PostgreSQL")
    parser.add_argument("--db-url", default=config.DB_URL, help="URL de la base (défaut : PRICEPULSE_DB_URL)")
    args = parser.parse_args()
    logging.basicConfig(level=logging.WARNING, format="%(levelname)s %(name)s : %(message)s")

    try:
        summary = run_pipeline(args.db_url, full_refresh=args.full_refresh, with_db=not args.no_db)
    except PipelineFailed as exc:
        print(f"ÉCHEC du pipeline : {exc}")
        return 1

    print(f"Lot {summary.batch_id}")
    print(f"  annonces brutes   : {summary.raw_count:>7,}  {summary.raw_by_source}")
    print(f"  annonces valides  : {summary.valid:>7,}  {summary.valid_by_source}")
    print(f"  annonces rejetées : {summary.rejected:>7,}")
    for reason, count in sorted(summary.rejection_reasons.items(), key=lambda kv: -kv[1]):
        print(f"      - {reason} : {count:,}")
    print(f"  qualité           : {summary.quality_status} (outputs/quality_report.json)")
    if summary.load:
        load = summary.load
        print(f"  chargement        : {load.rows_loaded:,} prix historisés, {load.products_upserted:,} produits, "
              f"par source {load.loaded_by_source}")
        failed_warn = {k: v for k, v in load.sql_checks.items() if k.startswith("warn_") and v}
        if failed_warn:
            print(f"  avertissements SQL: {failed_warn}")
    print(f"  dérive des données: {summary.drift_status}")
    print(f"  durées (s)        : {summary.durations}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
