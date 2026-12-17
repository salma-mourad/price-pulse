"""Exceptions métier de PricePulse.

Les données du web sont instables : chaque type d'échec a sa propre exception,
ce qui permet à l'orchestrateur de décider s'il continue (une source en panne)
ou s'il s'arrête (pas assez d'annonces pour recommander un prix).
"""


class PricePulseError(Exception):
    """Classe mère de toutes les erreurs du projet."""


class MarketUnreachableError(PricePulseError):
    """Une marketplace ne répond pas, bloque la requête ou renvoie un format inattendu."""

    def __init__(self, provider: str, reason: str):
        self.provider = provider
        self.reason = reason
        super().__init__(f"[{provider}] marketplace injoignable : {reason}")


class InsufficientDataError(PricePulseError):
    """Pas assez d'annonces fiables pour produire une recommandation."""

    def __init__(self, found: int, required: int, stage: str = "analyse"):
        self.found = found
        self.required = required
        self.stage = stage
        super().__init__(
            f"Données insuffisantes à l'étape « {stage} » : {found} annonce(s) exploitable(s), {required} requise(s)"
        )


class InvalidListingError(PricePulseError):
    """Une annonce brute ne peut pas être convertie en PricePoint."""


class ProviderNotFoundError(PricePulseError):
    """La factory ne connaît pas la source demandée."""


class LLMResponseError(PricePulseError):
    """Le LLM a renvoyé une réponse inutilisable (JSON invalide, prix inventé...)."""


class ModelNotTrainedError(PricePulseError):
    """Le modèle de prix n'a pas encore été entraîné (lancer train_model.py)."""
