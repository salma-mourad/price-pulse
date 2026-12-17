"""Client de l'API Crawlbase (Crawling API + « scrapers » prêts à l'emploi).

Crawlbase récupère la page de la marketplace à notre place (proxys, anti-robot) puis,
avec le paramètre `scraper` (amazon-serp, walmart-serp...), renvoie les résultats de
recherche déjà structurés en JSON. Documentation : https://crawlbase.com/docs/scrapers
"""
from __future__ import annotations

import json
from typing import Any, Optional

from pricepulse import config
from pricepulse.domain.exceptions import MarketUnreachableError
from pricepulse.providers.http import ResilientHttpClient

CRAWLBASE_URL = "https://api.crawlbase.com/"
JAVASCRIPT_TIMEOUT = 120  # une page rendue dans un navigateur peut prendre près d'une minute


class CrawlbaseClient:
    def __init__(self, provider: str, token: Optional[str] = None, http_client: Optional[ResilientHttpClient] = None):
        self.provider = provider
        # None : jeton du fichier .env ; "" : aucun jeton (utile dans les tests)
        self.token = config.CRAWLBASE_TOKEN if token is None else token
        self.http = http_client or ResilientHttpClient(provider)
        self.last_body: Optional[dict[str, Any]] = None  # dernière réponse reçue (diagnostic : collect.py --check)
        self.last_html: Optional[str] = None

    def scrape(self, url: str, scraper: str, javascript: bool = False, retries: Optional[int] = None) -> dict[str, Any]:
        """Renvoie le contenu structuré (« body ») produit par le scraper Crawlbase.

        javascript=True : la page est affichée dans un vrai navigateur avant extraction (plus lent, plus
        cher), utile quand la version simple de la page ne contient pas les résultats.
        """
        if not self.token:
            raise MarketUnreachableError(self.provider, "jeton Crawlbase absent (CRAWLBASE_NORMAL_TOKEN dans .env)")
        params = {"token": self.token, "url": url, "scraper": scraper, "format": "json"}
        if javascript:
            params["javascript"] = "true"
        payload = self.http.get_json(CRAWLBASE_URL, params=params, timeout=JAVASCRIPT_TIMEOUT if javascript else None,
                                     max_retries=retries)
        status = str(payload.get("pc_status", payload.get("original_status", "200")))
        if status not in ("200", "None"):
            raise MarketUnreachableError(self.provider, f"Crawlbase a répondu {status} pour {scraper}")
        body = payload.get("body", payload)
        if isinstance(body, str):  # selon les options, le corps peut arriver sous forme de texte JSON
            try:
                body = json.loads(body)
            except json.JSONDecodeError as exc:
                raise MarketUnreachableError(self.provider, f"réponse Crawlbase illisible ({exc})") from exc
        if not isinstance(body, dict):
            raise MarketUnreachableError(self.provider, "réponse Crawlbase inattendue (objet JSON attendu)")
        self.last_body = body
        return body

    def fetch_html(self, url: str, javascript: bool = False) -> str:
        """Renvoie le code HTML brut de la page (sans scraper), quand le scraper prêt à l'emploi ne suffit pas."""
        if not self.token:
            raise MarketUnreachableError(self.provider, "jeton Crawlbase absent (CRAWLBASE_NORMAL_TOKEN dans .env)")
        params = {"token": self.token, "url": url, "format": "json"}
        if javascript:
            params["javascript"] = "true"
        payload = self.http.get_json(CRAWLBASE_URL, params=params, timeout=JAVASCRIPT_TIMEOUT if javascript else None)
        status = str(payload.get("pc_status", payload.get("original_status", "200")))
        if status not in ("200", "None"):
            raise MarketUnreachableError(self.provider, f"Crawlbase a répondu {status} pour la page HTML")
        html = payload.get("body")
        if not isinstance(html, str) or not html.strip():
            raise MarketUnreachableError(self.provider, "page HTML vide")
        self.last_html = html
        return html
