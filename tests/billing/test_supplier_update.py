import pytest

from services.billing.billing import BillingError
from services.billing.commerce import _supplier_fields


def test_supplier_fields_require_name() -> None:
    with pytest.raises(BillingError, match="name"):
        _supplier_fields({})


def test_supplier_fields_normalize_gstin() -> None:
    fields = _supplier_fields(
        {
            "name": "Acme",
            "phone": "",
            "address": "",
            "state": "Karnataka",
            "gstin": "29abcde1234f1z5",
        },
    )
    assert fields["gstin"] == "29ABCDE1234F1Z5"