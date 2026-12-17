import pytest

from pricepulse.domain.exceptions import ProviderNotFoundError
from pricepulse.providers.amazon import AmazonProvider
from pricepulse.providers.base import MarketProvider
from pricepulse.providers.factory import ProviderFactory


def test_create_known_provider():
    assert isinstance(ProviderFactory.create("Amazon"), AmazonProvider)


def test_unknown_provider():
    with pytest.raises(ProviderNotFoundError):
        ProviderFactory.create("cdiscount")


def test_dynamic_loading():
    provider = ProviderFactory.create("pricepulse.providers.walmart:WalmartProvider")
    assert provider.name == "walmart"


def test_dynamic_loading_rejects_non_provider():
    with pytest.raises(ProviderNotFoundError):
        ProviderFactory.create("pricepulse.config:DATA_DIR")


def test_register_requires_market_provider():
    with pytest.raises(TypeError):
        ProviderFactory.register("bad")(dict)


def test_abstract_class_cannot_be_instantiated():
    with pytest.raises(TypeError):
        MarketProvider()
