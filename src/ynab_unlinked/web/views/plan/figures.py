"""The figures next to each slider of the Plan, and reading one the user typed.

Each slider shows one or two figures: Income "3,300.00€ · +10%", Saving "1,292.15€ · 49%",
the years "12 years". Any of them can be typed instead of dragged. A figure is a straight
line of its slider's value (`figure = scale × value + offset`, in milliunits for an amount),
so a typed figure gives the value that makes it, and the slider's ends give the figures it
can be. Everything here is plain Python, tested directly.
"""

from __future__ import annotations

import math
import re
from dataclasses import dataclass
from typing import Literal

from ynab_unlinked.config.models.v2 import CurrencyFormat
from ynab_unlinked.core.plan import Fit
from ynab_unlinked.formatter import Formatter
from ynab_unlinked.web.amounts import plain_amount, read_amount
from ynab_unlinked.web.views.plan.data import (
    Plan,
    knob,
    percent,
    setting,
    split,
    stored,
    years_text,
)

Unit = Literal["money", "percent", "years"]

UNITS: dict[str, tuple[Unit, ...]] = {
    "income": ("money", "percent"),
    "spending": ("money", "percent"),
    "investing": ("money", "percent"),
    "saving": ("money", "percent"),
    "years": ("years",),
}
"""The figures next to each slider, in the order they read; a slider not here shows its
percentage alone."""

NOT_A_NUMBER = "Not a number"
NO_PERCENT = "Type it without %"
_NUMBER = re.compile(r"([+-]?)(\d*)(?:\.(\d*))?", re.ASCII)
_TYPING = re.compile(r"[0-9\s.,+\-−%]*", re.ASCII)
"""What a field holds on its way to a number: digits, signs, separators and `%`."""


def units(key: str) -> tuple[Unit, ...]:
    return UNITS.get(key, ("percent",))


@dataclass(frozen=True)
class Figure:
    """One figure next to a slider: what it reads, and the line from the slider to it."""

    unit: Unit
    text: str
    """As it is shown; empty when the slider does not show it where it stands."""
    scale: float
    offset: float
    amount: float = 0
    """What it reads, as a number (milliunits for an amount): what its field starts with."""

    @property
    def editable(self) -> bool:
        """A figure that does not move with its slider cannot say where to put it."""
        return bool(self.text) and self.scale != 0

    def at(self, value: float) -> float:
        return self.scale * value + self.offset

    def value_for(self, figure: float) -> float:
        return (figure - self.offset) / self.scale


def _line(
    key: str, unit: Unit, plan: Plan, found: Fit, currency_format: CurrencyFormat
) -> tuple[float, float] | None:
    """`(scale, offset)` of the figure in `unit` of the slider `key`; None when it has none.

    Income and spending are a change from what was measured; investing and saving are
    shares of what is left over, which has none to share when less than a cent is.
    """
    match key, unit:
        case (("income" | "spending"), "money"):
            base = getattr(found.assumptions, key)
            return base / 100, base
        case (("investing" | "saving"), "money"):
            left, _, _ = split(plan, currency_format)
            return max(left, 0) / 100, 0
        case "years", "years":
            return 1, 0
        case _, "percent" if key != "years":
            return 1, 0
    return None


def figures(key: str, plan: Plan, found: Fit, formatter: Formatter) -> list[Figure]:
    """The figures next to the slider `key`, in the order they read."""
    value = getattr(plan.knobs, key)
    shown: list[Figure] = []
    for unit in units(key):
        line = _line(key, unit, plan, found, formatter.currency_format)
        scale, offset = line or (0, 0)
        figure = scale * value + offset
        if unit == "money" and key in ("investing", "saving"):
            # Each on the cent, saving what investing leaves: the two add up to what is
            # left over as its title reads
            _, investing, saving = split(plan, formatter.currency_format)
            figure = investing if key == "investing" else saving
        match unit:
            case "money":
                text = formatter.format_amount_milli(round(figure))
            case "years":
                text = years_text(value)
            case _ if key in ("income", "spending"):
                # No change from what was measured reads as the amount alone
                text = f"{value:+.0f}%".replace("-", "−") if round(value) else ""
            case _:
                text = percent(figure, _digits(key))
        shown.append(Figure(unit, text, scale, offset, figure))
    return shown


def _digits(key: str) -> int:
    """The decimals a percentage is shown with, and a typed one is rounded to: one for the
    returns and inflation, none for the shares."""
    return 0 if key in ("income", "spending", "investing", "saving") else 1


def draft(figure: Figure, currency_format: CurrencyFormat) -> str:
    """What the field of a figure starts with: the figure without the currency."""
    if figure.unit == "money":
        return plain_amount(round(figure.amount), currency_format)
    if figure.unit == "years":
        return str(round(figure.amount))
    return figure.text


def _number(text: str, decimal_separator: str) -> float | None:
    """A plain number with a sign before it, `−` included: ASCII digits, `.` or the budget's
    own separator before its decimals."""
    text = text.replace(" ", "").replace(decimal_separator, ".")
    match = _NUMBER.fullmatch(text.replace(",", "\0"))
    if match is None or not (match[2] or match[3]):
        return None
    sign = -1 if match[1] == "-" else 1
    number = sign * float(f"{match[2] or 0}.{match[3] or 0}")
    # More digits than a float holds is no figure of a plan
    return number if math.isfinite(number) else None


def _rounded(value: float, digits: int) -> float:
    """`value` to `digits` decimals, halves away from zero."""
    return math.copysign(math.floor(abs(value) * 10**digits + 0.5) / 10**digits, value) + 0.0


def read(
    key: str,
    unit: Unit,
    text: str,
    plan: Plan,
    found: Fit,
    formatter: Formatter,
) -> dict[str, float] | str:
    """Where the sliders go for the figure typed in the field of the `unit` figure of the
    slider `key`, by key, or what to say when they cannot go there.

    A `%` at the end reads the percentage, whatever figure the field was opened on. The
    slider's ends hold. A figure typed is kept as it reads, not moved to the nearest step of
    the slider. Saving is kept as investing: 40% saved is 60% invested.
    """
    return _read(key, unit, text, plan, found, formatter)[0]


def _read(
    key: str,
    unit: Unit,
    text: str,
    plan: Plan,
    found: Fit,
    formatter: Formatter,
) -> tuple[dict[str, float] | str, bool]:
    """`read`, and whether what it says of `text` holds however it goes on: typing more
    digits cannot bring a figure back from past the end farthest from zero, but it can
    from the near one (4 of 4,400)."""
    text = text.strip().replace("−", "-")
    percentage = text.endswith("%")
    if percentage:
        unit, text = "percent", text[:-1]
    line = _line(key, unit, plan, found, formatter.currency_format)
    if line is None or line[0] == 0:
        return (NO_PERCENT, True) if percentage else (NOT_A_NUMBER, not _TYPING.fullmatch(text))
    if unit == "money":
        milliunits = read_amount(text, formatter.currency_format)
        if milliunits is None:
            symbol = formatter.currency_format.currency_symbol
            return NOT_A_NUMBER, not _TYPING.fullmatch(text.replace(symbol, ""))
        typed = float(milliunits)
        tolerance = 10 ** (3 - formatter.currency_format.decimal_digits) / 2
    else:
        number = _number(text, formatter.currency_format.decimal_separator)
        if number is None:
            return NOT_A_NUMBER, not _TYPING.fullmatch(text)
        digits = _digits(key) if unit == "percent" else 0
        typed = _rounded(number, digits)
        tolerance = 10**-digits / 2
    figure = Figure(unit, text, *line)
    low, high = knob(key).low, knob(key).high
    bottom, top = sorted((figure.at(low), figure.at(high)))
    if not bottom - tolerance <= typed <= top + tolerance:
        between = f"Between {_say(figure, bottom, key, formatter)} and " + _say(
            figure, top, key, formatter
        )
        return between, typed > max(top, 0) or typed < min(bottom, 0)
    if abs(figure.at(getattr(plan.start, key)) - typed) < tolerance:
        # What was measured, typed again: the slider goes back to it, no change
        kept = stored(key)
        return {kept: getattr(plan.start, kept)}, True
    return setting(key, min(max(figure.value_for(typed), low), high) + 0.0), True


def check(
    key: str,
    unit: Unit,
    text: str,
    plan: Plan,
    found: Fit,
    formatter: Formatter,
) -> str:
    """What is wrong with `text` as it is being typed, said at once: what `read` would say
    once nothing typed after it can put it right. A field on its way to a number (empty, a
    sign, `1.`) or short of the slider's near end (the 4 of 4,400) is not wrong yet."""
    said, holds = _read(key, unit, text, plan, found, formatter)
    return said if isinstance(said, str) and holds else ""


def _say(figure: Figure, value: float, key: str, formatter: Formatter) -> str:
    match figure.unit:
        case "money":
            return formatter.format_amount_milli(round(value))
        case "years":
            return years_text(value)
        case _:
            return percent(value, _digits(key))
