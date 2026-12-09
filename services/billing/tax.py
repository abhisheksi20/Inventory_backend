from __future__ import annotations

from decimal import Decimal

_MONEY = Decimal("0.0001")
_RUPEE = Decimal("0.01")


def split_tax(
    taxable: Decimal,
    percent: Decimal,
    same_state: bool,
) -> tuple[Decimal, Decimal, Decimal]:
    tax = (taxable * percent / Decimal("100")).quantize(_MONEY)
    if not same_state:
        return Decimal("0.0000"), Decimal("0.0000"), tax
    half = (tax / 2).quantize(_MONEY)
    return half, (tax - half).quantize(_MONEY), Decimal("0.0000")


def money(value: Decimal) -> Decimal:
    return value.quantize(_MONEY)


def rupees(value: Decimal) -> Decimal:
    return value.quantize(_RUPEE)
