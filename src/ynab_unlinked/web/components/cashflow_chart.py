"""The charts of Cash flow and Spending, in the look of `history_chart` and `flow_chart`.

- `income_spending_options`: income and spending side by side per month; the month still
  running is faded. A note in YNAB sits over the month's taller bar; otherwise what stood out
  in its income sits over the income bar and what stood out in its spending over the spending
  bar. A month with both sends them apart, income to the left and spending to the right, each
  tied to its bar by a line. A label that would cover another one is hidden; the tooltip of
  the month always says what stood out, under the whole note.
- `rate_options`: the savings rate of each complete month, with its average dashed. A chart of
  its own: a rate never shares an axis with amounts.
- `volatility_options`: one dot per category, average monthly spending across (log scale)
  and how much it moves up (steady at the bottom, spiky at the top).
"""

from __future__ import annotations

import datetime as dt
import html
import json
from collections.abc import Mapping, Sequence
from typing import Any

from nicegui import ui

from ynab_unlinked.config.models.v2 import CurrencyFormat
from ynab_unlinked.core.cashflow import CategoryTrend, FlowMonth
from ynab_unlinked.web.components.flow_chart import MONTH_JS
from ynab_unlinked.web.components.history_chart import (
    compact_js,
    money_js,
    note_html,
    note_js,
    tooltip_block,
)
from ynab_unlinked.web.theme import Palette

FLOW_HEIGHT = 240
RATE_HEIGHT = 150
SCATTER_HEIGHT = 280
INCOME_SLOT = 0
SPENDING_SLOT = 1
APART = 10
"""How far out from its bar, in pixels, a label of a month with both labels sits."""
ABOVE = 18
"""How far above the month's taller bar, in pixels, the labels of a month with both sit."""
LABELLED = 6
"""How many dots of the volatility chart carry their category's name."""

_TOOLTIP_CSS = (
    "border-radius:10px;padding:8px 10px;font-size:12px;min-width:150px;"
    "backdrop-filter:blur(14px);-webkit-backdrop-filter:blur(14px);"
    "box-shadow:0 10px 30px rgba(0,0,0,.3);"
)


def _tooltip(palette: Palette) -> dict[str, Any]:
    return {
        "confine": True,
        "backgroundColor": "transparent",
        "borderWidth": 0,
        "padding": 0,
        "extraCssText": (
            f"{_TOOLTIP_CSS}background:var(--surface-solid);border:1px solid var(--border-2);"
            f"color:{palette.text};"
        ),
    }


def _axis_label(palette: Palette) -> dict[str, Any]:
    return {"color": palette.text_3, "fontSize": 11, "fontFamily": "Inter, system-ui"}


def _value_axis(palette: Palette, formatter: str) -> dict[str, Any]:
    return {
        "type": "value",
        "axisLine": {"show": False},
        "axisTick": {"show": False},
        "splitNumber": 4,
        "splitLine": {"show": True, "lineStyle": {"color": palette.hair, "width": 1}},
        "axisLabel": {**_axis_label(palette), ":formatter": formatter},
    }


def _month_axis(palette: Palette, keys: Sequence[str]) -> dict[str, Any]:
    return {
        "type": "category",
        "data": list(keys),
        "axisLine": {"show": False},
        "axisTick": {"show": False},
        "axisLabel": {
            **_axis_label(palette),
            "hideOverlap": True,
            ":formatter": f"(value, index) => ({MONTH_JS})(value, index, false)",
        },
    }


def _legend(palette: Palette) -> dict[str, Any]:
    return {
        "show": True,
        "top": 0,
        "left": 0,
        "icon": "roundRect",
        "itemWidth": 10,
        "itemHeight": 10,
        "itemGap": 16,
        "textStyle": {"color": palette.text_2, "fontSize": 12},
    }


def _told(month: FlowMonth, notes: Mapping[dt.date, str]) -> list[str]:
    """What the tooltip of a month says about it, as HTML: its whole note (the bar carries the
    first line, cut) and what stood out. The chart may hide a label that would cover another
    one, and on a long range it is hard to tell which month one is over."""
    note = notes.get(month.month) or month.note
    told = [note_html(note)] if note else []
    if month.income_label:
        told.append(html.escape(f"{month.income_label} brought more than usual"))
    if month.spending_label:
        told.append(html.escape(f"{month.spending_label} spent more than usual"))
    return told


RUNNING_OPACITY = 0.4
"""How faded the bar of the month still running is: it is not a whole month yet."""


def income_spending_options(
    months: Sequence[FlowMonth],
    palette: Palette,
    currency_format: CurrencyFormat,
    notes: Mapping[dt.date, str] | None = None,
) -> dict[str, Any]:
    """`notes` holds the whole note of each month, which its tooltip writes."""
    keys = [month.month.strftime("%Y-%m") for month in months]

    def bars(
        name: str, color: str, values: Sequence[int], labels: Sequence[str | None]
    ) -> dict[str, Any]:
        return {
            "type": "bar",
            "name": name,
            "color": color,
            "barMaxWidth": 18,
            "barGap": "15%",
            "emphasis": {"disabled": True},
            "data": [
                {
                    "value": value / 1000,
                    "itemStyle": {
                        "borderRadius": [3, 3, 0, 0],
                        "opacity": 1 if month.complete else RUNNING_OPACITY,
                    },
                    "label": {
                        "show": bool(label),
                        "position": "top",
                        "formatter": label or "",
                        "color": palette.text_2,
                        "fontSize": 10.5,
                    },
                    "labelLine": {
                        "show": pair,
                        "lineStyle": {"color": palette.text_3, "width": 1},
                    },
                }
                for month, value, label, pair in zip(months, values, labels, both, strict=True)
            ],
        }

    def apart(values: Sequence[int], others: Sequence[int], side: str) -> str:
        """Where the labels of a month with both go: `ABOVE` the taller bar, `APART` out to
        `side` of their own. A bar only knows its own rectangle, so the taller one's top comes
        from how much taller it is than this one."""
        taller = [
            max(value, other) / value if pair and value > 0 else None
            for value, other, pair in zip(values, others, both, strict=True)
        ]
        out, align = (-APART, "right") if side == "left" else (APART, "left")
        return (
            "(p) => {"
            f"const taller = {json.dumps(taller)}[p.dataIndex];"
            "if (taller == null) return {hideOverlap: true};"
            "const r = p.rect;"
            f"return {{x: r.x + r.width / 2 + ({out}), y: r.y + r.height * (1 - taller) - {ABOVE},"
            f" align: '{align}', verticalAlign: 'bottom', hideOverlap: true}};"
            "}"
        )

    income_taller = [m.income >= m.spending for m in months]
    both = [bool(m.income_label and m.spending_label and not m.note) for m in months]
    income_labels = [
        (m.note if taller else None) if m.note else m.income_label
        for m, taller in zip(months, income_taller, strict=True)
    ]
    spending_labels = [
        (None if taller else m.note) if m.note else m.spending_label
        for m, taller in zip(months, income_taller, strict=True)
    ]
    income = [m.income for m in months]
    spending = [m.spending for m in months]
    told = json.dumps([_told(m, notes or {}) for m in months])
    tooltip_js = (
        "(params) => {"
        "const ps = Array.isArray(params) ? params : [params];"
        f"const money = {money_js(currency_format)};"
        f"const title = ({MONTH_JS})(ps[0].name, 1, true);"
        "const income = ps.find((p) => p.seriesName === 'Income');"
        "const spending = ps.find((p) => p.seriesName === 'Spending');"
        "const row = (name, value) => '<div style=\"display:flex;justify-content:space-between;"
        f'gap:14px"><span style="color:{palette.text_2}">\' + name + \'</span><b style="'
        "font-variant-numeric:tabular-nums\">' + value + '</b></div>';"
        "let rows = row('Income', money(income ? income.value : 0))"
        " + row('Spending', money(spending ? spending.value : 0));"
        "if (income && spending) { const saved = income.value - spending.value;"
        " rows += row('Saved', money(saved) + (income.value > 0 ? ' · '"
        " + Math.round(saved / income.value * 100) + '%' : '')); }"
        f"const told = {told}[ps[0].dataIndex];"
        # Each on a line of its own, apart: a note of several lines ends where the next begins
        f"if (told.length) rows += {json.dumps(tooltip_block(palette))}"
        " + told.map((line, i) => '<div' + (i ? ' style=\"margin-top:4px\"' : '') + '>'"
        " + line + '</div>').join('') + '</div>';"
        f"return '<div style=\"color:{palette.text_3};margin-bottom:4px\">' + title + '</div>' + rows;"
        "}"
    )
    return {
        "animationDuration": 500,
        "textStyle": {"fontFamily": "Inter, system-ui, sans-serif"},
        "grid": {"left": 4, "right": 8, "top": 40, "bottom": 4, "containLabel": True},
        "legend": _legend(palette),
        "tooltip": {
            **_tooltip(palette),
            "trigger": "axis",
            "axisPointer": {"type": "shadow", "shadowStyle": {"color": palette.hair}},
            ":formatter": tooltip_js,
        },
        "xAxis": _month_axis(palette, keys),
        "yAxis": _value_axis(palette, compact_js(currency_format)),
        "series": [
            bars("Income", palette.series[INCOME_SLOT], income, income_labels)
            | {":labelLayout": apart(income, spending, "left")},
            bars("Spending", palette.series[SPENDING_SLOT], spending, spending_labels)
            | {":labelLayout": apart(spending, income, "right")},
        ],
    }


def rate_options(
    months: Sequence[FlowMonth],
    palette: Palette,
    average: float | None,
    notes: Mapping[dt.date, str] | None = None,
) -> dict[str, Any]:
    keys = [month.month.strftime("%Y-%m") for month in months]
    rates = [
        None if not month.complete or month.rate is None else round(month.rate * 100, 1)
        for month in months
    ]
    mark = (
        {
            "silent": True,
            "symbol": "none",
            "label": {
                "show": True,
                "position": "insideEndTop",
                "formatter": f"average {average * 100:.1f}%",
                "color": palette.text_2,
                "fontSize": 10.5,
            },
            "lineStyle": {"color": palette.text_2, "type": "dashed", "width": 1},
            "data": [{"yAxis": round(average * 100, 1)}],
        }
        if average is not None
        else None
    )
    series: dict[str, Any] = {
        "type": "line",
        "name": "Savings rate",
        "color": palette.series[INCOME_SLOT],
        "symbol": "circle",
        "symbolSize": 7,
        "connectNulls": False,
        "lineStyle": {"width": 2, "cap": "round", "join": "round"},
        "emphasis": {"disabled": True},
        "data": rates,
    }
    if mark is not None:
        series["markLine"] = mark
    return {
        "animationDuration": 500,
        "textStyle": {"fontFamily": "Inter, system-ui, sans-serif"},
        "grid": {"left": 4, "right": 8, "top": 12, "bottom": 4, "containLabel": True},
        "tooltip": {
            **_tooltip(palette),
            "trigger": "axis",
            "axisPointer": {"type": "line", "lineStyle": {"color": palette.text_3, "width": 1}},
            ":formatter": (
                "(params) => { const p = Array.isArray(params) ? params[0] : params;"
                f" return ({MONTH_JS})(p.name, 1, true) + ': '"
                " + (p.value == null ? 'still running' : p.value + '%')"
                f" + ({note_js(notes, keys, palette)})(p.name); }}"
            ),
        },
        "xAxis": _month_axis(palette, keys),
        "yAxis": _value_axis(palette, "(v) => v + '%'"),
        "series": [series],
    }


WORD_OPACITY = 0.72
"""How strong a dot of the scatter is: the words' colours are status colours, quieter here
because they mark a kind of category, not something to act on (the mix bars match in CSS)."""


def word_color(label: str | None, palette: Palette) -> str:
    """The colour of a category's word: steady green, variable grey, spiky amber, lumpy the
    accent, and a fainter grey without a word yet."""
    return {
        "steady": palette.good,
        "variable": palette.text_2,
        "spiky": palette.warn,
        "lumpy": palette.accent_solid,
    }.get(label or "", palette.text_3)


def volatility_options(
    trends: Sequence[CategoryTrend], palette: Palette, currency_format: CurrencyFormat
) -> dict[str, Any]:
    shown = [t for t in trends if t.volatility.cv is not None and t.mean >= 1000]
    named = {t.category_id for t in sorted(shown, key=lambda t: -t.mean)[:LABELLED]}
    named |= (
        {t.category_id for t in shown if t.volatility.label == "spiky"}
        if len(named) < LABELLED
        else set()
    )
    names = [t.name for t in shown]
    return {
        "animationDuration": 500,
        "textStyle": {"fontFamily": "Inter, system-ui, sans-serif"},
        "grid": {"left": 4, "right": 28, "top": 22, "bottom": 22, "containLabel": True},
        "tooltip": {
            **_tooltip(palette),
            "trigger": "item",
            ":formatter": (
                "(p) => {"
                f"const names = {json.dumps(names)};"
                f"const money = {money_js(currency_format)};"
                "return '<b>' + names[p.dataIndex] + '</b><br>' + money(p.value[0])"
                " + ' a month · moves ' + Math.round(p.value[1] * 100) + '%';"
                "}"
            ),
        },
        "xAxis": {
            "type": "log",
            # Room for the largest category's dot and name on the right
            ":max": "(extent) => extent.max * 1.8",
            "axisLine": {"show": False},
            "axisTick": {"show": False},
            "splitLine": {"show": False},
            "axisLabel": {
                **_axis_label(palette),
                "showMaxLabel": False,
                ":formatter": compact_js(currency_format),
            },
        },
        "yAxis": {**_value_axis(palette, "(v) => Math.round(v * 100) + '%'"), "min": 0},
        "series": [
            {
                "type": "scatter",
                "symbolSize": 10,
                "itemStyle": {"borderColor": palette.hair, "borderWidth": 2},
                "emphasis": {"scale": 1.3, "itemStyle": {"opacity": 1}},
                "labelLayout": {"hideOverlap": True},
                "data": [
                    {
                        "value": [
                            round(t.mean / 1000, 2),
                            round(t.volatility.cv or 0, 3),
                        ],
                        # Each dot in the colour of its word
                        "itemStyle": {
                            "color": word_color(t.volatility.label, palette),
                            "opacity": WORD_OPACITY,
                        },
                        "label": {
                            "show": t.category_id in named,
                            "position": "top",
                            "distance": 6,
                            "formatter": t.name,
                            "color": palette.text_2,
                            "fontSize": 10.5,
                        },
                    }
                    for t in shown
                ],
            }
        ],
    }


DETAIL_HEIGHT = 200
HISTOGRAM_HEIGHT = 240


_DASHES = "path://M0,4h4v2h-4z M6,4h4v2h-4z M12,4h4v2h-4z"


def category_months_options(
    months: Sequence[str],
    spent: Sequence[int],
    palette: Palette,
    currency_format: CurrencyFormat,
    mean: float,
    line: str = "Average",
    notes: Mapping[dt.date, str] | None = None,
    running: bool = False,
) -> dict[str, Any]:
    """One category's spending each month (`YYYY-MM` keys) and its average as a dashed line.

    `line` names the dashed line in the legend: a lumpy category's is what to set aside. The
    tooltip of a month ends with its note in `notes` (`note_js`). With `running` the last month
    is the one still running, faded.
    """
    money = money_js(currency_format)
    bars: list[Any] = [value / 1000 for value in spent]
    if running and bars:
        bars[-1] = {"value": bars[-1], "itemStyle": {"opacity": RUNNING_OPACITY}}
    return {
        "animationDuration": 400,
        "textStyle": {"fontFamily": "Inter, system-ui, sans-serif"},
        "grid": {"left": 4, "right": 8, "top": 30, "bottom": 4, "containLabel": True},
        "legend": {
            **_legend(palette),
            "itemWidth": 16,
            "itemHeight": 10,
            "data": [
                {"name": "Spent"},
                # Three filled dashes: the dashed average line
                {"name": line, "icon": _DASHES, "itemStyle": {"color": palette.text_2}},
            ],
        },
        "tooltip": {
            **_tooltip(palette),
            "trigger": "axis",
            "axisPointer": {"type": "shadow", "shadowStyle": {"color": palette.hair}},
            ":formatter": (
                "(params) => { const ps = Array.isArray(params) ? params : [params];"
                f" const money = {money};"
                f" return ({MONTH_JS})(ps[0].name, 1, true) + '<br>' + ps.map((p) =>"
                " p.seriesName + ' ' + money(p.value)).join('<br>')"
                f" + ({note_js(notes, months, palette)})(ps[0].name); }}"
            ),
        },
        "xAxis": _month_axis(palette, months),
        "yAxis": _value_axis(palette, compact_js(currency_format)),
        "series": [
            {
                "type": "bar",
                "name": "Spent",
                "color": palette.series[INCOME_SLOT],
                "barMaxWidth": 16,
                "itemStyle": {"borderRadius": [3, 3, 0, 0]},
                "emphasis": {"disabled": True},
                "data": bars,
            },
            {
                "type": "line",
                "name": line,
                "color": palette.text_2,
                "symbol": "none",
                "lineStyle": {"type": "dashed", "width": 1},
                "emphasis": {"disabled": True},
                "data": [round(mean / 1000, 2)] * len(spent),
            },
        ],
    }


def histogram_options(
    bins: Sequence[tuple[int, int, int]], palette: Palette, currency_format: CurrencyFormat
) -> dict[str, Any]:
    """How many months fell in each slice (low, high, months) of a category's monthly amounts.

    The slices are written in whole units and slanted, so close ones stay apart and readable;
    with the budget's decimals when they are narrower than a unit, or the ends of one would
    read the same. On a narrow chart a label that would cover the one before it is left out.
    """
    keys = [f"{low / 1000}|{high / 1000}" for low, high, _ in bins]
    # One slice is a category that never moved: its two ends are the same amount anyway
    narrow = len(bins) > 1 and any(high - low < 1000 for low, high, _ in bins)
    digits = None if narrow else 0
    slice_js = (
        f"(value) => {{ const [low, high] = String(value).split('|').map(Number);"
        f" const m = {money_js(currency_format, digits)}; return m(low) + '–' + m(high); }}"
    )
    return {
        "animationDuration": 400,
        "textStyle": {"fontFamily": "Inter, system-ui, sans-serif"},
        # Room on the left for the first slanted label
        "grid": {"left": 36, "right": 16, "top": 16, "bottom": 4, "containLabel": True},
        "tooltip": {
            **_tooltip(palette),
            "trigger": "axis",
            "axisPointer": {"type": "shadow", "shadowStyle": {"color": palette.hair}},
            ":formatter": (
                "(params) => { const p = Array.isArray(params) ? params[0] : params;"
                f" return ({slice_js})(p.name) + ': ' + p.value"
                " + (p.value === 1 ? ' month' : ' months'); }"
            ),
        },
        "xAxis": {
            "type": "category",
            "data": keys,
            "axisLine": {"show": False},
            "axisTick": {"show": False},
            "axisLabel": {
                **_axis_label(palette),
                "interval": 0,
                "hideOverlap": True,
                "rotate": 45,
                ":formatter": slice_js,
            },
        },
        "yAxis": {**_value_axis(palette, "(v) => v"), "minInterval": 1},
        "series": [
            {
                "type": "bar",
                "name": "Months",
                "color": palette.series[4],
                "barCategoryGap": "8%",
                "itemStyle": {"borderRadius": [3, 3, 0, 0]},
                "emphasis": {"disabled": True},
                "data": [months for _, _, months in bins],
            }
        ],
    }


def chart(options: dict[str, Any], height: int) -> ui.echart:
    return ui.echart(options, renderer="svg").style(f"height:{height}px;width:100%")
