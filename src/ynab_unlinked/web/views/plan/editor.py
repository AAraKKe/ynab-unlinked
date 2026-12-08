"""The figures next to a slider of the Plan, each one a button that opens a field for it.

Clicking a figure (or Enter on it) turns the figures into a field holding that one, with a
check and a cross (DESIGN rule 5): Enter or the check moves the slider to what was typed,
Escape or the cross leaves it where it was. What is wrong with what is typed shows under it,
and the check is off until it is put right. What the figures mean and how a typed one is read
is `figures`; the view says which one is open, one at a time.
"""

from __future__ import annotations

from collections.abc import Callable

from nicegui import ui

from ynab_unlinked.web.components import button, clickable, select_on_focus, set_class
from ynab_unlinked.web.views.plan.figures import Figure, Unit, units

FIGURE_TITLE = "Type a value"


class KnobFigures:
    """The figures of one slider and, while one is being typed, its field."""

    def __init__(self, key: str, label: str, on_open: Callable[[str, Unit], None]) -> None:
        self.key = key
        self.label = label
        self.shown: dict[Unit, Figure] = {}
        self.labels: dict[Unit, ui.label] = {}
        self.seps: dict[Unit, ui.label] = {}
        self.hint: ui.label | None = None
        self.accept: ui.button | None = None
        self.box = ui.element("span").classes("yul-knob-v yul-num").mark(f"plan-{key}-value")
        with self.box:
            for index, unit in enumerate(units(key)):
                if index:
                    self.seps[unit] = ui.label().classes("yul-knob-sep")
                figure = ui.label().classes("yul-knob-fig").mark(f"plan-{key}-{unit}")
                clickable(figure, lambda unit=unit: on_open(key, unit))
                figure.props["title"] = FIGURE_TITLE
                self.labels[unit] = figure
        self.editor = ui.element("div").classes("yul-knob-editor")
        self.editor.set_visibility(False)

    def show(self, shown: list[Figure]) -> None:
        """Put the figures of where the slider stands; one it does not show is left out."""
        self.shown = {figure.unit: figure for figure in shown}
        for unit, label in self.labels.items():
            figure = self.shown[unit]
            label.set_text(figure.text)
            label.set_visibility(bool(figure.text))
            # One that does not move with the slider (the goal's amount when nothing stays
            # in the budget) is read, not typed
            set_class(label, "fixed", not figure.editable)
            label.props["tabindex"] = "0" if figure.editable else "-1"
            label.props["aria-label"] = f"{self.label} {figure.text}, {FIGURE_TITLE.lower()}"
            label.update()
        for unit, sep in self.seps.items():
            first = self.shown[units(self.key)[0]].text
            sep.set_text("·" if first and self.shown[unit].text else "")
            sep.set_visibility(bool(sep.text))

    def edit(
        self,
        unit: Unit,
        draft: str,
        hint: str,
        *,
        on_type: Callable[[str], None],
        on_accept: Callable[[], None],
        on_cancel: Callable[[], None],
    ) -> None:
        """Open the field of the figure in `unit`, holding `draft`."""
        self.box.set_visibility(False)
        self.editor.clear()
        with self.editor:
            field = (
                ui.input(value=draft, on_change=lambda e: on_type(str(e.value or "")))
                .props('outlined dense autofocus input-style="text-align:right"')
                .classes("yul-knob-input")
                .mark(f"plan-{self.key}-input")
            )
            field.props["aria-label"] = f"{self.label}, {_say(unit)}"
            select_on_focus(field)
            field.on("keydown.enter", on_accept)
            field.on("keydown.escape", on_cancel)
            self.accept = button(
                icon_name="check", kind="primary", small=True, on_click=on_accept
            ).mark(f"plan-{self.key}-accept")
            self.accept.props["title"] = f"Set {self.label.lower()}"
            cancel = button(icon_name="x", kind="ghost", small=True, on_click=on_cancel).mark(
                f"plan-{self.key}-cancel"
            )
            cancel.props["title"] = "Cancel"
            # A line of its own under the field, so a long one does not push the buttons out
            self.hint = ui.label().classes("yul-bad yul-knob-hint").mark(f"plan-{self.key}-hint")
            self.say(hint)
        self.editor.set_visibility(True)

    def say(self, hint: str) -> None:
        """Say why what was typed cannot be set, or nothing; the check is off meanwhile."""
        if self.hint is not None:
            self.hint.set_text(hint)
            self.hint.set_visibility(bool(hint))
        if self.accept is not None:
            self.accept.set_enabled(not hint)

    def close(self) -> None:
        self.editor.clear()
        self.editor.set_visibility(False)
        self.hint = self.accept = None
        self.box.set_visibility(True)


def _say(unit: Unit) -> str:
    return {"money": "an amount", "percent": "a percentage", "years": "years"}[unit]
