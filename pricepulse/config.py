"""Configuration centrale de PricePulse.

Toutes les valeurs peuvent être surchargées par des variables d'environnement
(voir `.env.example`). Le fichier `.env` à la racine est lu s'il existe.
"""
from __future__ import annotations

import os
from pathlib import Path

try:  # python-dotenv est optionnel
    from dotenv import load_dotenv

    load_dotenv(Path(__file__).resolve().parent.parent / ".env")
except ImportError:  # pragma: no cover
    pass

PROJECT_ROOT = Path(__file__).resolve().parent.parent
DATA_DIR = PROJECT_ROOT / "data"
RAW_DIR = DATA_DIR / "raw"
PROCESSED_DIR = DATA_DIR / "processed"
SQL_DIR = PROJECT_ROOT / "sql"
SEARCH_TERMS_FILE = DATA_DIR / "search_terms.txt"
OUTPUT_DIR = PROJECT_ROOT / "outputs"
ARTIFACTS_DIR = PROJECT_ROOT / "artifacts"

PROCESSED_LISTINGS = PROCESSED_DIR / "listings.csv.gz"
REJECTED_LISTINGS = PROCESSED_DIR / "rejected.csv"
REFERENCE_PROFILE = ARTIFACTS_DIR / "reference_profile.json"
PRICE_MODEL_PATH = ARTIFACTS_DIR / "price_model.joblib"
MODEL_METRICS_PATH = ARTIFACTS_DIR / "metrics.json"

# Base PostgreSQL propre au projet (séparée des bases des autres projets)
DB_URL = os.getenv("PRICEPULSE_DB_URL", "postgresql://salmamourad@localhost:5432/pricepulse")

# Sources activées et mode de chaque source :
#   "snapshot" : recherche dans les annonces réellement collectées (data/raw), sans réseau
#   "live"     : interroge la marketplace en direct (clés d'accès nécessaires)
ENABLED_PROVIDERS = [p.strip() for p in os.getenv("PRICEPULSE_PROVIDERS", "amazon,ebay,walmart").split(",") if p.strip()]
AMAZON_MODE = os.getenv("PRICEPULSE_AMAZON_MODE", "snapshot")
EBAY_MODE = os.getenv("PRICEPULSE_EBAY_MODE", "snapshot")
WALMART_MODE = os.getenv("PRICEPULSE_WALMART_MODE", "snapshot")

# Accès aux API en mode live
CRAWLBASE_TOKEN = os.getenv("CRAWLBASE_NORMAL_TOKEN", "")
CRAWLBASE_JS_TOKEN = os.getenv("CRAWLBASE_JS_TOKEN", "")  # si une page a besoin d'un navigateur (JavaScript)
EBAY_LIVE_TOOL = os.getenv("EBAY_LIVE_TOOL", "crawlbase")  # « crawlbase » ou « api » (API officielle eBay)
EBAY_CLIENT_ID = os.getenv("EBAY_CLIENT_ID", "")          # « App ID » du compte développeur eBay
EBAY_CLIENT_SECRET = os.getenv("EBAY_CLIENT_SECRET", "")  # « Cert ID » du compte développeur eBay
EBAY_MARKETPLACE = os.getenv("EBAY_MARKETPLACE", "EBAY_US")
HTTP_PROXIES = [p.strip() for p in os.getenv("PRICEPULSE_PROXIES", "").split(",") if p.strip()]
HTTP_TIMEOUT = float(os.getenv("PRICEPULSE_HTTP_TIMEOUT", "20"))
HTTP_MAX_RETRIES = int(os.getenv("PRICEPULSE_HTTP_MAX_RETRIES", "3"))

# LLM : "rules" (sans clé, déterministe), "ollama" (modèle local) ou "openai" (API compatible OpenAI)
LLM_BACKEND = os.getenv("PRICEPULSE_LLM", "rules")
OLLAMA_URL = os.getenv("OLLAMA_URL", "http://localhost:11434")
OLLAMA_MODEL = os.getenv("OLLAMA_MODEL", "llama3.1")
OPENAI_BASE_URL = os.getenv("OPENAI_BASE_URL", "https://api.openai.com/v1")
OPENAI_API_KEY = os.getenv("OPENAI_API_KEY", "")
OPENAI_MODEL = os.getenv("OPENAI_MODEL", "gpt-4o-mini")

# Paramètres d'analyse
MIN_LISTINGS = int(os.getenv("PRICEPULSE_MIN_LISTINGS", "5"))
MAX_LISTINGS_PER_PROVIDER = int(os.getenv("PRICEPULSE_MAX_LISTINGS", "60"))
RANDOM_SEED = 42
