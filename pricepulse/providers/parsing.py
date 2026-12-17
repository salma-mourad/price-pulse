"""Fonctions de conversion des champs texte renvoyés par les marketplaces."""
from __future__ import annotations

import math
import re
from datetime import datetime, timezone
from typing import Any, Optional

_MONEY = re.compile(r"^\s*(?P<symbol>[$€£]|US\$|USD|EUR|GBP)?\s*(?P<amount>\d{1,3}(?:[,\s]\d{3})*(?:\.\d+)?|\d+(?:[.,]\d+)?)\s*(?P<suffix>[$€£])?\s*$")
_NUMBER = re.compile(r"\d+(?:[.,]\d+)?")
_BOUGHT = re.compile(r"(?P<value>\d+(?:\.\d+)?)\s*(?P<unit>[KkMm])?\+?\s*bought", re.IGNORECASE)


def parse_money(value: Any) -> Optional[float]:
    """« $1,148.00 » -> 1148.0. Renvoie None si le texte n'est pas un montant.

    Le cas « 3.4 Fl Oz (Pack of 1) », trouvé lors de l'audit qualité, n'est pas
    un prix : il est rejeté au lieu d'être converti en 3.4.
    """
    if value is None:
        return None
    if isinstance(value, (int, float)):
        return float(value) if math.isfinite(value) and value > 0 else None
    match = _MONEY.match(str(value))
    if not match:
        return None
    amount = match.group("amount").replace(" ", "")
    if "," in amount and "." not in amount and len(amount.split(",")[-1]) == 2:
        amount = amount.replace(",", ".")  # format européen « 12,99 »
    amount = amount.replace(",", "")
    try:
        number = float(amount)
    except ValueError:
        return None
    return number if number > 0 else None


def parse_rating(value: Any) -> Optional[float]:
    """« 4.7 out of 5 stars » -> 4.7."""
    if value in (None, ""):
        return None
    if isinstance(value, (int, float)):
        return float(value) if 0 <= value <= 5 else None
    match = _NUMBER.search(str(value))
    if not match:
        return None
    rating = float(match.group().replace(",", "."))
    return rating if 0 <= rating <= 5 else None


_COUNT = re.compile(r"^\(?\s*(\d{1,3}(?:,\d{3})+|\d+)(?:\.(\d+))?\s*([KkMm])?\+?\s*\)?$")


def parse_int(value: Any) -> int:
    """Nombre d'avis : « 12,902 » -> 12902, « (1.2K) » -> 1200.

    Tout autre texte vaut 0. Le scraper Amazon décale parfois les champs : on a trouvé dans le nombre
    d'avis « 100+ bought in past month » ou « Price product page$180.93$180.93 », qui donnaient des
    nombres absurdes (jusqu'à 3,9 × 10^15) si l'on gardait tous les chiffres.
    """
    if value in (None, ""):
        return 0
    if isinstance(value, (int, float)):
        return int(value) if value >= 0 else 0
    match = _COUNT.match(str(value).strip())
    if not match:
        return 0
    number = float(match.group(1).replace(",", "") + (f".{match.group(2)}" if match.group(2) else ""))
    number *= {"K": 1_000, "M": 1_000_000}.get((match.group(3) or "").upper(), 1)
    return int(number)


def parse_bought(value: Any) -> Optional[int]:
    """« 10K+ bought in past month » -> 10000 (borne basse affichée par Amazon)."""
    if not value:
        return None
    match = _BOUGHT.search(str(value))
    if not match:
        return None
    number = float(match.group("value"))
    unit = (match.group("unit") or "").upper()
    number *= {"K": 1_000, "M": 1_000_000}.get(unit, 1)
    return int(number)


def has_free_shipping(message: Any) -> bool:
    return "free delivery" in str(message or "").lower() or "free shipping" in str(message or "").lower()


def parse_datetime(value: Any) -> datetime:
    if isinstance(value, datetime):
        return value if value.tzinfo else value.replace(tzinfo=timezone.utc)
    if value:
        try:
            parsed = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
            return parsed if parsed.tzinfo else parsed.replace(tzinfo=timezone.utc)
        except ValueError:
            pass
    return datetime.now(timezone.utc)
