"""Client HTTP résilient pour les sources « live ».

- rotation des User-Agent (les marketplaces bloquent les clients trop réguliers) ;
- rotation de proxys (liste fournie par PRICEPULSE_PROXIES) ;
- nouvelles tentatives avec attente exponentielle sur 429, 5xx et erreurs réseau ;
- détection des pages anti-robot (captcha) ;
- toute erreur définitive devient une MarketUnreachableError.
"""
from __future__ import annotations

import itertools
import logging
import random
import time
from typing import Any, Optional

import requests

from pricepulse import config
from pricepulse.domain.exceptions import MarketUnreachableError

logger = logging.getLogger(__name__)

USER_AGENTS = [
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 14_5) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/17.5 Safari/605.1.15",
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0 Safari/537.36",
    "Mozilla/5.0 (X11; Linux x86_64; rv:127.0) Gecko/20100101 Firefox/127.0",
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64; rv:127.0) Gecko/20100101 Firefox/127.0",
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0 Safari/537.36",
]

CAPTCHA_MARKERS = ("robot check", "captcha", "are you a human", "unusual traffic")
RETRYABLE_STATUS = {429, 500, 502, 503, 504, 520, 521, 522, 523, 524}  # 52x : échec temporaire côté Crawlbase / Cloudflare


class UserAgentRotator:
    def __init__(self, agents: Optional[list[str]] = None, seed: Optional[int] = None):
        self._agents = list(agents or USER_AGENTS)
        random.Random(seed).shuffle(self._agents)
        self._cycle = itertools.cycle(self._agents)

    def next(self) -> str:
        return next(self._cycle)


class ProxyRotator:
    def __init__(self, proxies: Optional[list[str]] = None):
        self._proxies = list(proxies or [])
        self._cycle = itertools.cycle(self._proxies) if self._proxies else None

    def next(self) -> Optional[dict[str, str]]:
        if self._cycle is None:
            return None
        proxy = next(self._cycle)
        return {"http": proxy, "https": proxy}

    def __len__(self) -> int:
        return len(self._proxies)


class ResilientHttpClient:
    def __init__(
        self,
        provider: str,
        session: Optional[requests.Session] = None,
        max_retries: int = config.HTTP_MAX_RETRIES,
        timeout: float = config.HTTP_TIMEOUT,
        backoff: float = 1.0,
        user_agents: Optional[UserAgentRotator] = None,
        proxies: Optional[ProxyRotator] = None,
        sleep=time.sleep,
    ):
        self.provider = provider
        self.session = session or requests.Session()
        self.max_retries = max_retries
        self.timeout = timeout
        self.backoff = backoff
        self.user_agents = user_agents or UserAgentRotator()
        self.proxies = proxies or ProxyRotator(config.HTTP_PROXIES)
        self._sleep = sleep

    def get_json(self, url: str, params: Optional[dict] = None, headers: Optional[dict] = None,
                 timeout: Optional[float] = None, max_retries: Optional[int] = None) -> Any:
        last_error = "inconnue"
        max_retries = max_retries or self.max_retries
        for attempt in range(1, max_retries + 1):
            request_headers = {"User-Agent": self.user_agents.next(), "Accept": "application/json"}
            request_headers.update(headers or {})
            try:
                response = self.session.get(
                    url, params=params, headers=request_headers, timeout=timeout or self.timeout, proxies=self.proxies.next()
                )
            except requests.RequestException as exc:
                last_error = f"erreur réseau ({exc.__class__.__name__})"
            else:
                if response.status_code in RETRYABLE_STATUS:
                    last_error = f"HTTP {response.status_code}"
                elif response.status_code >= 400:
                    raise MarketUnreachableError(self.provider, f"HTTP {response.status_code}")
                else:
                    text_start = response.text[:2000].lower()
                    if any(marker in text_start for marker in CAPTCHA_MARKERS):
                        last_error = "page anti-robot (captcha)"
                    else:
                        try:
                            return response.json()
                        except ValueError:
                            raise MarketUnreachableError(self.provider, "réponse non JSON (format inattendu)")
            logger.warning("%s : tentative %s/%s échouée (%s)", self.provider, attempt, max_retries, last_error)
            if attempt < max_retries:
                self._sleep(self.backoff * 2 ** (attempt - 1))
        raise MarketUnreachableError(self.provider, f"{last_error} après {max_retries} tentative(s)")
