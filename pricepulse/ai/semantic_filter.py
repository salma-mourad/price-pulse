"""Filtrage sémantique : l'annonce correspond-elle vraiment au produit cherché ?

Exemple : une recherche « Sony headphones » ne doit pas garder « Headphone extension
cable for Sony » (un accessoire bien moins cher, qui ferait baisser le prix recommandé).

1. Règles : part des mots importants de la requête présents dans le titre (les
   références contenant des chiffres, comme « wh-1000xm5 », comptent double) et
   détection des accessoires.
2. Optionnel : les cas limites sont soumis au LLM (si le backend n'est pas « rules »).
"""
from __future__ import annotations

import json
import re
from dataclasses import dataclass
from typing import Optional

from pricepulse.ai.llm import LLMClient, RuleBasedLLM
from pricepulse.domain.exceptions import LLMResponseError
from pricepulse.domain.models import PricePoint

STOPWORDS = {
    "the", "a", "an", "and", "or", "for", "with", "of", "in", "on", "to", "by", "new", "best", "set", "pack", "kit",
    "le", "la", "les", "de", "des", "du", "et", "pour", "avec", "un", "une", "gen", "generation",
}
ACCESSORY_WORDS = {
    "case", "cover", "cable", "charger", "charging", "adapter", "replacement", "strap", "band", "protector",
    "skin", "sticker", "stand", "mount", "holder", "tip", "tips", "cushion", "cushions", "pad", "pads",
    "earpads", "battery", "refill", "filter", "filters", "remote", "sleeve", "pouch", "bag", "decal", "parts",
    "hook", "hooks", "earhook", "skins", "lanyard", "keychain",
}
# expressions qui désignent une pièce détachée ou un élément vendu seul (« Replacement left earbud », « case only »)
ACCESSORY_PHRASES = ("replacement", "case only", "charging case only", "left only", "right only", "box only",
                     "empty box", "parts only")
_MATERIAL_CASE = re.compile(r"\b(aluminum|aluminium|stainless steel|titanium|steel)\s+case\b")
_TOKEN = re.compile(r"[a-z0-9]+(?:[-.][a-z0-9]+)*")


def _stem(word: str) -> str:
    return word[:-1] if len(word) > 3 and word.endswith("s") and not word.endswith("ss") else word


_ORDINAL = re.compile(r"^(\d+)(?:st|nd|rd|th)$")


def tokens(text: str) -> list[str]:
    """Mots significatifs : « 2nd » devient « 2 », « generation » / « gen » sont ignorés."""
    words = []
    for token in _TOKEN.findall(text.lower()):
        token = _ORDINAL.sub(r"\1", token)
        if token not in STOPWORDS:
            words.append(_stem(token))
    return words


@dataclass
class FilterDecision:
    point: PricePoint
    score: float
    accessory: bool
    kept: bool
    reason: str


class SemanticFilter:
    def __init__(self, llm: Optional[LLMClient] = None, threshold: float = 0.8, relaxed_threshold: float = 0.6,
                 borderline: float = 0.45):
        self.llm = llm
        self.threshold = threshold
        self.relaxed_threshold = relaxed_threshold
        self.borderline = borderline

    @staticmethod
    def model_codes(text: str) -> set[str]:
        """Références produit : mots mêlant lettres et chiffres (wh-1000xm5, ps5, m2...)."""
        return {t for t in tokens(text) if any(c.isdigit() for c in t) and any(c.isalpha() for c in t)
                and t not in {"oz", "ml"} and not re.fullmatch(r"\d+(oz|ml|l|g|kg|lb|in|ft|pcs|pc|pack|w|mah|gb|tb|mm|cm|qt)", t)}

    def score(self, query: str, title: str) -> tuple[float, bool]:
        query_tokens = tokens(query)
        if not query_tokens:
            return 0.0, False
        title_tokens = set(tokens(title))
        title_joined = " ".join(title_tokens)
        weight_total = weight_found = 0.0
        for token in query_tokens:
            weight = 2.0 if any(ch.isdigit() for ch in token) else 1.0
            weight_total += weight
            if token in title_tokens or (len(token) >= 4 and token in title_joined):
                weight_found += weight
        score = weight_found / weight_total
        codes = self.model_codes(query)
        if codes and not codes & title_tokens:
            score = min(score, 0.5)  # la référence exacte (ex. « wh-1000xm5 ») doit apparaître dans le titre
        query_set = set(query_tokens)
        raw_title = f" {title.lower()} "
        query_lower = query.lower()
        accessory = any(phrase in raw_title and phrase not in query_lower for phrase in ACCESSORY_PHRASES)
        if not accessory:
            # nom principal de l'annonce = premier segment du titre (avant « , », « - », « | », « with »).
            # « Nintendo Switch OLED Case, Hard Shell » est un étui ; « Apple Watch Series 9 Aluminum Case »
            # reste une montre (le boîtier fait partie de la description).
            head = re.split(r",| - | – | \| | with | w/ |\(", title.lower())[0]
            head = _MATERIAL_CASE.sub(" ", head)
            accessory = bool((set(tokens(head)) & ACCESSORY_WORDS) - query_set)
        product_noun = query_tokens[-1]
        for marker in (" for ", " compatible with "):
            if accessory:
                break
            position = raw_title.find(marker)
            if position <= 0:
                continue
            # nom principal de l'annonce : avant « for », sans les extras introduits par « with »
            core = tokens(raw_title[:position].split(" with ")[0])
            if not core:
                continue
            extra = (set(core) & ACCESSORY_WORDS) - query_set
            if (core[-1] in ACCESSORY_WORDS and core[-1] not in query_set) or (extra and product_noun not in core):
                accessory = True
                break
        return round(score, 3), accessory

    def filter(self, query: str, listings: list[PricePoint], min_keep: int = 0) -> list[FilterDecision]:
        """Garde les annonces du bon produit. Si moins de `min_keep` annonces passent le seuil strict,
        le seuil est assoupli (recherche élargie aux produits très proches)."""
        decisions = self._filter(query, listings, self.threshold)
        if min_keep and sum(d.kept for d in decisions) < min_keep:
            relaxed = self._filter(query, listings, self.relaxed_threshold)
            for d in relaxed:
                if d.kept and d.reason == "titre correspondant":
                    d.reason = "correspondance partielle (recherche élargie)"
            return relaxed
        return decisions

    def _filter(self, query: str, listings: list[PricePoint], threshold: float) -> list[FilterDecision]:
        decisions = []
        borderline: list[int] = []
        for point in listings:
            score, accessory = self.score(query, point.title)
            if accessory:
                decisions.append(FilterDecision(point, score, True, False, "accessoire du produit cherché"))
                continue
            kept = score >= threshold
            decisions.append(FilterDecision(point, score, False, kept, "titre correspondant" if kept else "titre trop éloigné"))
            if self.borderline <= score < threshold:
                borderline.append(len(decisions) - 1)
        if borderline and self.llm is not None and not isinstance(self.llm, RuleBasedLLM):
            self._ask_llm(query, decisions, borderline)
        return decisions

    def _ask_llm(self, query: str, decisions: list[FilterDecision], indexes: list[int]) -> None:
        facts = {"task": "match", "threshold": self.threshold,
                 "items": [{"id": i, "title": decisions[i].point.title, "rule_score": decisions[i].score} for i in indexes]}
        system = "You check whether marketplace listings are the same product as the search query. Reply in JSON."
        user = (f"Search query: {query!r}. For each item, decide if the listing is the same product (not an accessory, "
                f"not a different product). Return {{\"matches\": [ids]}}.\n<facts>{json.dumps(facts)}</facts>")
        try:
            matches = set(int(i) for i in self.llm.complete_json(system, user).get("matches", []))
        except (LLMResponseError, TypeError, ValueError):
            return  # en cas d'échec du LLM, on garde la décision des règles
        for i in indexes:
            if i in matches:
                decisions[i].kept, decisions[i].reason = True, "validé par le LLM"
