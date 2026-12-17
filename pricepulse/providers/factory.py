"""Factory des sources : crée les providers à partir de leur nom.

Ajouter une marketplace = écrire une sous-classe de MarketProvider puis l'enregistrer,
soit avec le décorateur `@ProviderFactory.register("nom")`, soit dynamiquement avec
un chemin « module:Classe » (ex. PRICEPULSE_PROVIDERS="amazon,mon_module:CdiscountProvider").
Aucun autre fichier n'a besoin d'être modifié.
"""
from __future__ import annotations

import importlib
from typing import Callable, Optional

from pricepulse import config
from pricepulse.domain.exceptions import ProviderNotFoundError
from pricepulse.providers.amazon import AmazonProvider
from pricepulse.providers.base import MarketProvider
from pricepulse.providers.ebay import EbayProvider
from pricepulse.providers.walmart import WalmartProvider


class ProviderFactory:
    _registry: dict[str, type[MarketProvider]] = {
        "amazon": AmazonProvider,
        "ebay": EbayProvider,
        "walmart": WalmartProvider,
    }

    @classmethod
    def register(cls, name: str) -> Callable[[type[MarketProvider]], type[MarketProvider]]:
        def decorator(provider_cls: type[MarketProvider]) -> type[MarketProvider]:
            if not issubclass(provider_cls, MarketProvider):
                raise TypeError(f"{provider_cls.__name__} doit hériter de MarketProvider")
            cls._registry[name.lower()] = provider_cls
            return provider_cls

        return decorator

    @classmethod
    def available(cls) -> list[str]:
        return sorted(cls._registry)

    @classmethod
    def create(cls, name: str, **kwargs) -> MarketProvider:
        key = name.strip()
        if ":" in key:  # chargement dynamique « paquet.module:Classe »
            module_name, class_name = key.split(":", 1)
            try:
                provider_cls = getattr(importlib.import_module(module_name), class_name)
            except (ImportError, AttributeError) as exc:
                raise ProviderNotFoundError(f"impossible de charger {key} : {exc}") from exc
            if not (isinstance(provider_cls, type) and issubclass(provider_cls, MarketProvider)):
                raise ProviderNotFoundError(f"{key} n'est pas un MarketProvider")
            return provider_cls(**kwargs)
        provider_cls = cls._registry.get(key.lower())
        if provider_cls is None:
            raise ProviderNotFoundError(f"source inconnue : {name!r} (disponibles : {', '.join(cls.available())})")
        return provider_cls(**kwargs)

    @classmethod
    def from_config(cls, names: Optional[list[str]] = None) -> list[MarketProvider]:
        return [cls.create(name) for name in (names or config.ENABLED_PROVIDERS)]
