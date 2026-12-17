"""Génère le rapport de santé (sources, dérive, modèle, base) dans outputs/health/.

    python health_report.py            # avec vérification de PostgreSQL
    python health_report.py --no-db
"""
import argparse
import json

from pricepulse import config
from pricepulse.monitoring.health import HealthReportGenerator
from pricepulse.orchestrator.controller import PriceController


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--no-db", action="store_true")
    args = parser.parse_args()
    controller = PriceController.from_config()
    generator = HealthReportGenerator(list(controller.providers.values()), None if args.no_db else config.DB_URL,
                                      model_loaded=controller.price_model is not None)
    report = generator.generate()
    json_path, md_path = generator.save(report)
    print(json.dumps({"status": report["status"],
                      "providers": {p["provider"]: p["status"] for p in report["providers"]},
                      "database": report["database"].get("status")}, ensure_ascii=False, indent=2))
    print(f"Rapport : {md_path.relative_to(config.PROJECT_ROOT)}")


if __name__ == "__main__":
    main()
