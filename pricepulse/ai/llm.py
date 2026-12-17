"""Clients LLM (composition : l'agent possède un client, sans dépendre d'un fournisseur précis).

- `RuleBasedLLM` : sans clé ni réseau, déterministe. Il lit les faits transmis dans
  le prompt et rédige une justification à partir de règles. C'est le mode par défaut,
  utilisé par les tests et quand aucun LLM n'est configuré.
- `OllamaLLM` : modèle local (ex. llama3.1) servi par Ollama.
- `OpenAICompatibleLLM` : toute API compatible OpenAI (OpenAI, Mistral, Groq...).

Tous renvoient un dict JSON ; une réponse inutilisable lève LLMResponseError.
"""
from __future__ import annotations

import json
import re
from abc import ABC, abstractmethod
from typing import Any, Optional

import requests

from pricepulse import config
from pricepulse.domain.exceptions import LLMResponseError

FACTS_PATTERN = re.compile(r"<facts>(.*?)</facts>", re.DOTALL)


def extract_json(text: str) -> dict[str, Any]:
    """Extrait le premier objet JSON d'une réponse (les LLM ajoutent parfois du texte autour)."""
    text = text.strip()
    if text.startswith("```"):
        text = re.sub(r"^```(?:json)?|```$", "", text, flags=re.MULTILINE).strip()
    try:
        value = json.loads(text)
    except json.JSONDecodeError:
        start, end = text.find("{"), text.rfind("}")
        if start == -1 or end <= start:
            raise LLMResponseError("aucun objet JSON dans la réponse du LLM")
        try:
            value = json.loads(text[start:end + 1])
        except json.JSONDecodeError as exc:
            raise LLMResponseError(f"JSON invalide renvoyé par le LLM : {exc}") from exc
    if not isinstance(value, dict):
        raise LLMResponseError("le LLM doit renvoyer un objet JSON")
    return value


class LLMClient(ABC):
    name = "abstract"
    supports_vision = False

    @abstractmethod
    def complete_json(self, system: str, user: str) -> dict[str, Any]:
        """Envoie le prompt et renvoie la réponse sous forme de dict."""

    def describe_image(self, image_url: str) -> Optional[str]:  # pragma: no cover - dépend du backend
        return None


class RuleBasedLLM(LLMClient):
    """Remplaçant déterministe d'un LLM, piloté par le bloc <facts> du prompt."""

    name = "rules"

    def complete_json(self, system: str, user: str) -> dict[str, Any]:
        match = FACTS_PATTERN.search(user)
        if not match:
            raise LLMResponseError("prompt sans bloc <facts>")
        facts = json.loads(match.group(1))
        task = facts.get("task")
        if task == "pricing":
            return self._pricing(facts)
        if task == "match":
            return {"matches": [item["id"] for item in facts["items"] if item.get("rule_score", 0) >= facts["threshold"]]}
        raise LLMResponseError(f"tâche inconnue : {task}")

    @staticmethod
    def _pricing(f: dict[str, Any]) -> dict[str, Any]:
        cur = f["currency"]
        price = f["anchor_price"]
        market = f["market"]
        persona_text = {
            "fast_sale": "vendre rapidement : le prix se place dans le quart le moins cher des annonces comparables",
            "max_profit": "maximiser la marge : le prix se place dans le quart le plus cher, ce qui allonge le délai de vente",
            "optimizer": "équilibrer prix et chances de vente : le prix reste proche de la médiane du marché",
        }[f["persona"]]
        parts = [
            f"Sur {market['n_used']} annonces comparables ({', '.join(market['sources'])}), "
            f"le prix total médian est de {market['median']:.2f} {cur} "
            f"(la moitié des annonces entre {market['q1']:.2f} et {market['q3']:.2f} {cur}).",
            f"Objectif choisi : {persona_text}.",
        ]
        if f["condition"] != "new":
            reliability = "mesurée sur les annonces" if f["condition_reliable"] else "estimée par défaut, faute d'annonces suffisantes"
            parts.append(f"État « {f['condition_label']} » : décote de {round((1 - f['condition_factor']) * 100)} % ({reliability}).")
        if f.get("model_estimate"):
            parts.append(f"Le modèle de régression, à partir de la description, estime le produit à {f['model_estimate']:.2f} {cur}.")
        if f.get("cost_floor"):
            parts.append(f"Le prix ne descend pas sous {f['cost_floor']:.2f} {cur} pour respecter la marge demandée.")
        parts.append(f"Prix recommandé : {price:.2f} {cur}.")
        factors = [
            f"médiane du marché {market['median']:.2f} {cur}",
            f"objectif {f['persona_label']}",
            f"{market['n_used']} annonces après filtrage ({market['outliers_removed']} valeurs aberrantes écartées)",
        ]
        if f["condition"] != "new":
            factors.append(f"décote d'état {round((1 - f['condition_factor']) * 100)} %")
        return {"recommended_price": price, "justification": " ".join(parts), "key_factors": factors}


class OllamaLLM(LLMClient):
    name = "ollama"

    def __init__(self, url: str = config.OLLAMA_URL, model: str = config.OLLAMA_MODEL, timeout: float = 60):
        self.url, self.model, self.timeout = url.rstrip("/"), model, timeout

    def complete_json(self, system: str, user: str) -> dict[str, Any]:
        try:
            response = requests.post(
                f"{self.url}/api/chat",
                json={"model": self.model, "stream": False, "format": "json", "options": {"temperature": 0.2},
                      "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}]},
                timeout=self.timeout,
            )
            response.raise_for_status()
            content = response.json()["message"]["content"]
        except (requests.RequestException, KeyError, ValueError) as exc:
            raise LLMResponseError(f"Ollama indisponible : {exc}") from exc
        return extract_json(content)


class OpenAICompatibleLLM(LLMClient):
    name = "openai"
    supports_vision = True

    def __init__(self, base_url: str = config.OPENAI_BASE_URL, api_key: str = config.OPENAI_API_KEY,
                 model: str = config.OPENAI_MODEL, timeout: float = 60):
        if not api_key:
            raise LLMResponseError("OPENAI_API_KEY manquante")
        self.base_url, self.api_key, self.model, self.timeout = base_url.rstrip("/"), api_key, model, timeout

    def _post(self, messages: list[dict], json_mode: bool = True) -> str:
        body: dict[str, Any] = {"model": self.model, "messages": messages, "temperature": 0.2}
        if json_mode:
            body["response_format"] = {"type": "json_object"}
        try:
            response = requests.post(f"{self.base_url}/chat/completions", json=body, timeout=self.timeout,
                                     headers={"Authorization": f"Bearer {self.api_key}"})
            response.raise_for_status()
            return response.json()["choices"][0]["message"]["content"]
        except (requests.RequestException, KeyError, IndexError, ValueError) as exc:
            raise LLMResponseError(f"API LLM indisponible : {exc}") from exc

    def complete_json(self, system: str, user: str) -> dict[str, Any]:
        return extract_json(self._post([{"role": "system", "content": system}, {"role": "user", "content": user}]))

    def describe_image(self, image_url: str) -> Optional[str]:
        content = self._post([{"role": "user", "content": [
            {"type": "text", "text": "Give a short e-commerce search query (brand, model, product type) for this product. "
                                     "Answer with the query only."},
            {"type": "image_url", "image_url": {"url": image_url}},
        ]}], json_mode=False)
        return content.strip().strip('"')[:120] or None


def create_llm(backend: str = config.LLM_BACKEND) -> LLMClient:
    backend = (backend or "rules").lower()
    if backend == "ollama":
        return OllamaLLM()
    if backend == "openai":
        return OpenAICompatibleLLM()
    return RuleBasedLLM()
