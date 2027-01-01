"""The cards and footers of the steps: the Files and Review footers, a card per file to
import in Review and Done, and the Done summary."""

from __future__ import annotations

from collections.abc import Callable, Sequence
from dataclasses import dataclass
from typing import Any

from nicegui import ui

from ynab_unlinked.core.importing import ImportResult
from ynab_unlinked.formatter import Formatter
from ynab_unlinked.text import UNSCHEDULED_RETRY, done_title
from ynab_unlinked.web import shell
from ynab_unlinked.web.components import button, check, glass_card, icon, pill, spinner
from ynab_unlinked.web.views.import_.data import (
    ImportFile,
    Totals,
    done_summary,
    held_count,
    import_label,
    left_out_count,
    scheduled_count,
    send_totals,
    unscheduled_note,
)
from ynab_unlinked.web.views.import_.tables import RowActions, badge, plan_table
from ynab_unlinked.web.wording import plural


def files_footer(
    files: Sequence[ImportFile],
    active: Sequence[ImportFile],
    ready: Sequence[ImportFile],
    on_review: Callable[[], Any],
) -> None:
    """The sticky footer of Files: what is ready, and Review once every file is settled."""
    blocked = any(item.blocking for item in files)
    transactions = sum(len(item.plan.rows) for item in ready if item.plan)
    new, schedule = send_totals(ready)
    held = sum(held_count(item.plan) for item in ready if item.plan)
    left_out = sum(left_out_count(item.plan) for item in ready if item.plan)
    scheduled = sum(scheduled_count(item.plan) for item in ready if item.plan)
    already = sum(item.plan.already_imported_count for item in ready if item.plan)
    with ui.element("div").classes("yul-foot").mark("files-footer"):
        with ui.element("div").classes("yul-grow yul-foot-stat"):
            ui.label(plural(len(active), "file"))
            ui.label(plural(transactions, "transaction"))
            ui.label(f"{new} new").classes("yul-good")
            if schedule:
                ui.label(f"{schedule} to schedule").classes("yul-accent").mark("files-schedule")
            if held:
                ui.label(f"{held} to check").classes("yul-warn").mark("files-held")
            ui.label(f"{already} already in YNAB").classes("yul-muted").mark("files-in-ynab")
            if scheduled:
                ui.label(f"{scheduled} already scheduled").classes("yul-muted").mark(
                    "files-scheduled"
                )
            if left_out:
                ui.label(f"{left_out} left out").classes("yul-muted").mark("files-left-out")
            if unsupported := len(files) - len(active):
                ui.label(f"{plural(unsupported, 'file')} skipped").classes("yul-faint")
        review = button(
            f"Review {plural(len(ready), 'file')}", kind="primary", on_click=on_review
        ).mark("review")
        if blocked or not ready:
            review.disable()


def review_footer(
    ready: Sequence[ImportFile],
    *,
    reconciled: bool,
    on_reconciled: Callable[[bool], Any],
    on_back: Callable[[], Any],
    on_import: Callable[[], Any],
) -> None:
    """The sticky footer of Review: the totals, "import as reconciled", Back and Import."""
    new, schedule = send_totals(ready)
    left_out = sum(left_out_count(item.plan) for item in ready if item.plan)
    held = sum(held_count(item.plan) for item in ready if item.plan)
    accounts = {item.account_id for item in ready if item.plan and item.plan.unsent}
    with ui.element("div").classes("yul-foot").mark("review-footer"):
        with ui.element("div").classes("yul-grow yul-foot-stat"):
            ui.label(
                f"{plural(new, 'new transaction')} in {plural(len(accounts), 'account')}"
            ).style("font-weight:600").mark("review-summary")
            if schedule:
                ui.label(f"{schedule} to schedule").classes("yul-accent").mark("review-schedule")
            if held:
                ui.label(f"{held} to check").classes("yul-warn").mark("review-held")
            if left_out:
                ui.label(f"{left_out} left out").classes("yul-muted").mark("review-left-out")
            switch = ui.switch("import as reconciled", value=reconciled).mark("reconciled")
            switch.on_value_change(lambda e: on_reconciled(bool(e.value)))
        button("Back", kind="ghost", on_click=on_back).mark("back")
        go = button(import_label(new, schedule), kind="primary", on_click=on_import).mark("import")
        if not new and not schedule:
            go.disable()


def review_card(
    item: ImportFile,
    account_name: str,
    formatter: Formatter,
    actions: RowActions,
    *,
    hide_settled: bool = False,
) -> None:
    """A ready file in Review: its bank, account and file, the counts and its rows (without
    the ones `hide_settled` hides)."""
    assert item.plan is not None and item.candidate is not None
    with glass_card().classes("yul-imp-card").mark(f"review-{item.key}"):
        # One line when wide. On a phone the bank and the counts share the first line, with
        # the account and the file under the bank.
        with ui.element("div").classes("yul-imp-card-head"):
            badge(item.suffix, small=True)
            with ui.element("div").classes("yul-imp-card-main"):
                ui.label(item.candidate.loader.title).classes("yul-imp-card-title")
                pill(f"→ {account_name}")
                ui.label(item.name).classes("yul-imp-card-file yul-faint yul-small")
            with ui.element("div").classes("yul-imp-counts"):
                if held := held_count(item.plan):
                    pill(f"{held} to check", "warn").mark(f"review-held-{item.key}")
                if left_out := left_out_count(item.plan):
                    pill(f"{left_out} left out").mark(f"review-left-out-{item.key}")
                if schedule := len(item.plan.rows_to_schedule):
                    pill(f"{schedule} to schedule", "acc").mark(f"review-schedule-{item.key}")
                pill(f"{len(item.plan.new_rows)} new / {len(item.plan.rows)}", "acc").mark(
                    f"review-count-{item.key}"
                )
        plan_table(item.plan, formatter, item.key, actions, hide_settled=hide_settled)


@dataclass(frozen=True)
class Progress:
    """A file's card in Done: its status line and progress bar, updated as it is committed."""

    key: int
    status: ui.element
    bar: ui.element
    fill: ui.element
    notes: ui.element

    def nothing_new(self) -> None:
        self.fill.style("width:100%")

    def running(self) -> None:
        self.status.clear()
        with self.status:
            spinner()
        self.bar.classes(add="active")
        self.fill.style("width:60%")

    def failed(self, message: str) -> None:
        self.bar.classes(remove="active")
        self.fill.style("width:100%;background:var(--bad)")
        self.status.clear()
        with self.status:
            ui.label("failed").classes("yul-bad")
        with self.notes:
            ui.label(message).classes("yul-bad").mark(f"commit-error-{self.key}")

    def created(self, result: ImportResult, formatter: Formatter) -> None:
        self.bar.classes(remove="active")
        self.fill.style("width:100%")
        self.status.clear()
        with self.status:
            if result.created or not result.scheduled:
                ui.label(f"{result.created} created").classes("yul-good")
            if result.created and result.scheduled:
                ui.label("·").classes("yul-faint")
            if result.scheduled:
                ui.label(f"{len(result.scheduled)} scheduled").classes("yul-good").mark(
                    f"commit-scheduled-{self.key}"
                )
            if result.refused:
                ui.label("·").classes("yul-faint")
                ui.label(f"YNAB did not take {len(result.refused)}").classes("yul-warn").mark(
                    f"commit-refused-{self.key}"
                )
            if result.unscheduled:
                ui.label("·").classes("yul-faint")
                ui.label(f"{len(result.unscheduled)} not scheduled").classes("yul-bad")
        if not result.unscheduled:
            return
        with self.notes:
            for index, failed in enumerate(result.unscheduled):
                ui.label(unscheduled_note(failed, formatter)).classes("yul-bad").mark(
                    f"commit-unscheduled-{self.key}-{index}"
                )
            ui.label(UNSCHEDULED_RETRY).classes("yul-muted")


def progress_card(item: ImportFile, account_name: str, sending: int) -> Progress:
    """A file's card in Done, waiting (or "nothing new") until its turn comes to send its
    `sending` rows."""
    with glass_card().classes("yul-imp-card").mark(f"progress-{item.key}"):
        # One line when wide. On a phone the account and the status share the first line and
        # the file goes under them.
        with ui.element("div").classes("yul-imp-prog-head"):
            ui.label(account_name).classes("yul-imp-prog-account")
            ui.label(f"{plural(sending, 'transaction')} · {item.name}").classes(
                "yul-imp-prog-file yul-muted"
            )
            status = ui.element("div").classes("yul-imp-prog-status yul-row yul-small")
        with status:
            ui.label("waiting" if sending else "nothing new").classes("yul-muted")
        with ui.element("div").classes("yul-prog") as bar:
            fill = ui.element("i").style("width:0%")
        notes = ui.element("div").classes("yul-imp-prog-notes yul-small")
    return Progress(key=item.key, status=status, bar=bar, fill=fill, notes=notes)


def done_card(totals: Totals, on_more: Callable[[], Any]) -> None:
    """What the commit did, with Reconcile next and "Import more"."""
    with glass_card().classes("yul-imp-done").mark("done-card"):
        if not totals.nothing_went_in:
            check(big=True)
        else:
            # No check that says it all worked
            with ui.element("div").classes("yul-imp-done-alert").mark("done-alert"):
                icon("alert", 44)
        ui.label(done_title(totals.created, totals.scheduled)).classes("yul-h2").mark("done-title")
        ui.label(done_summary(totals)).classes("yul-lede").mark("done-summary")
        with ui.element("div").classes("yul-imp-done-acts"):
            button(
                "Reconcile these accounts",
                kind="primary",
                on_click=lambda: ui.navigate.to(shell.RECONCILE_PATH),
            ).mark("reconcile")
            button("Import more", on_click=on_more).mark("import-more")
