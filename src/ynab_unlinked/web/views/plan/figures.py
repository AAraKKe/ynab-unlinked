"""The figures next to each slider of the Plan, and reading one the user typed.

Each slider shows one or two figures: Income "3,300.00€ · +10%", the goal's share "17% ·
203.83€", the years "12 years". Any of them can be typed instead of dragged. A figure is a
straight line of its slider's value (`figure = scale × value + offset`, in milliunits for an
amount), so a typed figure gives the value that makes it, and the slider's ends give the
figures it can be. Everything here is plain Python, tested directly.
"""

from __future__ import annotations

from dataclasses import dataclass
from decimal import ROUND_HALF_UP, Decimal
from typing import Literal

from ynab_unlinked.config.models.v2 import CurrencyFormat
from ynab_unlinked.core.plan import Fit
from ynab_unlinked.formatter import Formatter
from ynab_unlinked.web.amounts import plain_amount, read_amount
from ynab_unlinked.web.views.plan.data import KNOBS, Plan, ceiling, percent, years_text

Unit = Literal["money", "percent", "years"]

UNITS: dict[str, tuple[Unit, ...]] = {
    "income": ("money", "percent"),
    "spending": ("money", "percent"),
    "net_assets": ("money", "percent"),
    "to_goal": ("percent", "money"),
    "years": ("years",),
}
"""The figures next to each slider, in the order they read; a slider not here shows its
percentage alone."""

NOT_A_NUMBER = "Not a number"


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

    @property
    def editable(self) -> bool:
        """A figure that does not move with its slider cannot say where to put it."""
        return bool(self.text) and self.scale != 0

    def at(self, value: float) -> float:
        return self.scale * value + self.offset

    def value_for(self, figure: float) -> float:
        return (figure - self.offset) / self.scale


def _line(key: str, unit: Unit, plan: Plan, found: Fit) -> tuple[float, float] | None:
    """`(scale, offset)` of the figure in `unit` of the slider `key`; None when it has none.

    Income and spending are a change from what was measured; what ends up in assets is a
    share of what comes in, read as an amount or as its share of what is saved; the goal's
    share is of what stays in the budget.
    """
    yours = plan.yours
    match key, unit:
        case (("income" | "spending"), "money"):
            base = getattr(found.assumptions, key)
            return base / 100, base
        case "net_assets", "money":
            return yours.income / 100, 0
        case "net_assets", "percent":
            return (yours.income / yours.saving, 0) if yours.saving > 0 else None
        case "to_goal", "money":
            return max(yours.stays, 0) / 100, 0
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
        line = _line(key, unit, plan, found)
        scale, offset = line or (0, 0)
        figure = scale * value + offset
        match unit:
            case "money":
                text = formatter.format_amount_milli(round(figure))
            case "years":
                text = years_text(value)
            case _ if key in ("income", "spending"):
                # No change from what was measured reads as the amount alone
                text = f"{value:+.0f}%".replace("-", "−") if value else ""
            case _ if key == "net_assets":
                # Of what is saved; when assets give back, the amount alone
                text = percent(figure) if line and figure >= 0 else ""
            case _:
                text = percent(figure, _digits(key, unit))
        shown.append(Figure(unit, text, scale, offset))
    return shown


def knob_value(key: str, plan: Plan, found: Fit, formatter: Formatter) -> str:
    """What stands next to a slider: its value, and the amount it makes where it is a share."""
    return " · ".join(f.text for f in figures(key, plan, found, formatter) if f.text)


def _digits(key: str, unit: Unit) -> int:
    """The decimals a figure is shown with, and a typed one is rounded to."""
    if unit == "percent" and key not in ("income", "spending", "net_assets", "to_goal"):
        return 1
    return 0


def draft(figure: Figure, value: float, currency_format: CurrencyFormat) -> str:
    """What the field of a figure starts with: the figure without the currency."""
    if figure.unit == "money":
        return plain_amount(round(figure.at(value)), currency_format)
    if figure.unit == "years":
        return str(round(value))
    return figure.text


def _number(text: str) -> float | None:
    """A plain number, `.` or `,` before its decimals; a sign before it, `−` included."""
    text = text.strip().replace("−", "-").replace(" ", "")
    sign = -1 if text.startswith("-") else 1
    text = text.lstrip("+-")
    whole, _, decimals = text.replace(",", ".").partition(".")
    if not whole.isdigit() and not (not whole and decimals.isdigit()):
        return None
    if decimals and not decimals.isdigit():
        return None
    return sign * float(f"{whole or 0}.{decimals or 0}")


def _rounded(value: float, digits: int) -> float:
    return float(Decimal(str(value)).quantize(Decimal(1).scaleb(-digits), ROUND_HALF_UP))


def read(
    key: str,
    unit: Unit,
    text: str,
    plan: Plan,
    found: Fit,
    formatter: Formatter,
) -> float | str:
    """Where the slider `key` goes for the figure typed in the field of its `unit` figure,
    or what to say when it cannot go there.

    A `%` at the end reads the percentage, whatever figure the field was opened on. The
    slider's own limits hold: its ends and, for what ends up in assets, all that is saved.
    A figure typed is kept as it reads, not moved to the nearest step of the slider.
    """
    text = text.strip()
    if text.endswith("%"):
        unit, text = "percent", text[:-1]
    line = _line(key, unit, plan, found)
    if line is None or line[0] == 0:
        return NOT_A_NUMBER
    if unit == "money":
        milliunits = read_amount(text, formatter.currency_format)
        if milliunits is None:
            return NOT_A_NUMBER
        typed = float(milliunits)
        tolerance = 10 ** (3 - formatter.currency_format.decimal_digits) / 2
    else:
        number = _number(text)
        if number is None:
            return NOT_A_NUMBER
        digits = _digits(key, unit)
        typed = _rounded(number, digits)
        tolerance = 10**-digits / 2
    figure = Figure(unit, text, *line)
    knob = next(knob for knob in KNOBS if knob.key == key)
    low, high = knob.low, knob.high
    if key == "net_assets":
        high = min(high, ceiling(found, plan.knobs))
    ends = sorted((figure.at(low), figure.at(high)))
    if not ends[0] - tolerance <= typed <= ends[1] + tolerance:
        return f"Between {_say(figure, ends[0], key, formatter)} and " + _say(
            figure, ends[1], key, formatter
        )
    start = getattr(plan.start, key)
    if abs(figure.at(start) - typed) < tolerance:
        # What was measured, typed again: the slider goes back to it, no change
        return start
    return min(max(figure.value_for(typed), low), high)


def _say(figure: Figure, value: float, key: str, formatter: Formatter) -> str:
    match figure.unit:
        case "money":
            return formatter.format_amount_milli(round(value))
        case "years":
            return years_text(value)
        case _:
            return percent(value, _digits(key, "percent"))
