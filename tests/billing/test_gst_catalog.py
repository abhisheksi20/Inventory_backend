import pytest

from services.billing.billing import BillingError, _country_code, DEFAULT_COUNTRY_CODE


def test_country_code_defaults_to_india() -> None:
    assert _country_code(None) == DEFAULT_COUNTRY_CODE
    assert _country_code("") == DEFAULT_COUNTRY_CODE


def test_country_code_normalizes() -> None:
    assert _country_code("in") == "IN"


def test_country_code_rejects_invalid() -> None:
    with pytest.raises(BillingError, match="2-letter"):
        _country_code("IND")
    with pytest.raises(BillingError, match="2-letter"):
        _country_code("1")