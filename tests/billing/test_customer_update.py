import pytest

from services.billing.billing import BillingError, _customer_fields


def test_customer_fields_require_name() -> None:
    with pytest.raises(BillingError, match="name"):
        _customer_fields({})


def test_customer_fields_normalize_gstin() -> None:
    fields = _customer_fields(
        {
            "name": "Acme",
            "phone": "",
            "address": "",
            "state": "Karnataka",
            "gstin": "29abcde1234f1z5",
        },
    )
    assert fields["gstin"] == "29ABCDE1234F1Z5"