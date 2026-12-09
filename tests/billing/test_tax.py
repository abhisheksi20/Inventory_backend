from decimal import Decimal

from services.billing.tax import split_tax


def test_same_state_splits_the_rate_in_half() -> None:
    cgst, sgst, igst = split_tax(Decimal("100"), Decimal("18"), True)
    assert cgst == Decimal("9.0000")
    assert sgst == Decimal("9.0000")
    assert igst == Decimal("0.0000")


def test_other_state_uses_igst() -> None:
    cgst, sgst, igst = split_tax(Decimal("100"), Decimal("18"), False)
    assert cgst == Decimal("0.0000")
    assert sgst == Decimal("0.0000")
    assert igst == Decimal("18.0000")
