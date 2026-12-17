import pytest

from pricepulse.providers.parsing import has_free_shipping, parse_bought, parse_int, parse_money, parse_rating


@pytest.mark.parametrize("text, expected", [("$15.99", 15.99), ("$1,148.00", 1148.0), ("12,99 €", 12.99),
                                            ("€ 7.50", 7.5), (42, 42.0)])
def test_parse_money_valid(text, expected):
    assert parse_money(text) == expected


@pytest.mark.parametrize("text", ["3.4 Fl Oz (Pack of 1)", "Kit", "with coupon", "", None, "$0.00", -3])
def test_parse_money_rejects_non_prices(text):
    # « 3.4 Fl Oz » était converti en 3,4 USD dans la première version du projet
    assert parse_money(text) is None


def test_parse_rating():
    assert parse_rating("4.7 out of 5 stars") == 4.7
    assert parse_rating("") is None
    assert parse_rating("12 out of 5") is None


@pytest.mark.parametrize("text, expected", [("12,902", 12902), ("356", 356), ("(1.2K)", 1200), ("Carbon impact", 0),
                                            ("100+ bought in past month", 0), ("Price product page$180.93$180.93", 0),
                                            ("$5.99 delivery Feb 17 - 23", 0), (None, 0)])
def test_parse_int_only_accepts_counts(text, expected):
    # champs décalés trouvés dans la collecte Amazon : ils ne doivent pas devenir un nombre d'avis
    assert parse_int(text) == expected


@pytest.mark.parametrize("text, expected", [("10K+ bought in past month", 10000), ("50+ bought in past month", 50),
                                            ("1.5K+ bought in past month", 1500), ("", None), ("Best seller", None)])
def test_parse_bought(text, expected):
    assert parse_bought(text) == expected


def test_free_shipping():
    assert has_free_shipping("FREE delivery Sat, Feb 7")
    assert not has_free_shipping("Only 3 left")
