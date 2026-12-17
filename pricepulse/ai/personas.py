"""Profils de vendeur (« Seller Persona ») : chaque objectif commercial définit
une cible et une fourchette autorisée dans la distribution des prix du marché.
La fourchette est la limite que l'agent IA n'a pas le droit de dépasser.
"""
from __future__ import annotations

from dataclasses import dataclass

from pricepulse.domain.models import SellerPersona


@dataclass(frozen=True)
class Persona:
    key: SellerPersona
    label: str
    target: str        # statistique cible : "q1", "median" ou "q3"
    band: tuple[str, str]
    guidance: str


PERSONAS: dict[SellerPersona, Persona] = {
    SellerPersona.FAST_SALE: Persona(
        SellerPersona.FAST_SALE, "vente rapide", "q1", ("p10", "median"),
        "The seller wants to sell quickly. Prefer the lower part of the allowed range.",
    ),
    SellerPersona.MAX_PROFIT: Persona(
        SellerPersona.MAX_PROFIT, "marge maximale", "q3", ("median", "p90"),
        "The seller wants the highest margin and accepts a slower sale. Prefer the upper part of the allowed range.",
    ),
    SellerPersona.OPTIMIZER: Persona(
        SellerPersona.OPTIMIZER, "équilibre prix / vente", "median", ("q1", "q3"),
        "The seller wants a balance between price and probability of sale. Stay close to the median.",
    ),
}


def get_persona(key: SellerPersona) -> Persona:
    return PERSONAS[SellerPersona(key)]
