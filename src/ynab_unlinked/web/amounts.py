"""Amounts the user types and the plain figures their fields start with.

Pure functions, no NiceGUI: the views that take a typed amount (a balance in Net worth, a
figure of the Plan) read and prefill it the same way, the way the budget writes amounts.
"""

from __future__ import annotations

from ynab_unlinked.config.models.v2 import CurrencyFormat
from ynab_unlinked.core.balances import parse_amount_to_milliunits
from ynab_unlinked.formatter import Formatter


def plain_amount(milliunits: int, currency_format: CurrencyFormat) -> str:
    """An amount as the budget writes it, without the currency: what an amount field holds."""
    plain = currency_format.model_copy(update={"display_symbol": False})
    return Formatter("YYYY-MM-DD", plain).format_amount_milli(milliunits)


def read_amount(text: str, currency_format: CurrencyFormat) -> int | None:
    """The typed amount in milliunits, with the budget's separators first, then plain."""
    try:
        return parse_amount_to_milliunits(
            text,
            decimal_separator=currency_format.decimal_separator,
            group_separator=currency_format.group_separator,
        )
    except ValueError:
        return parse_amount_to_milliunits(text)
