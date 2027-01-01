"""Import: Files -> Review -> Done.

Files arrive from the drop zone on this page, from the shell's pending uploads (dropped on
another page) and from drops while the view is on screen. Each one is saved into a temporary
directory owned by the flow, detected on its own (`core.detect`), mapped to its account and
compared with YNAB (`core.importing.build_import_plan`). The review lists what will be
created; one click commits every file in turn (`commit_import_plan`) and logs it. A switch
next to the stepper hides the rows that are not sent (already in YNAB, left out), on until
the user turns it off, which the browser remembers. Once the files are in YNAB they can be
removed from this computer (`removal`).

This is the twin of `yul load auto`, built on the same core calls. The model is in `data`,
the file rows in `rows`, the tables in `tables`.
"""

from __future__ import annotations

import dataclasses
import datetime as dt
from collections.abc import Sequence
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Literal

from nicegui import background_tasks, context, run, ui
from ynab import TransactionClearedStatus

from ynab_unlinked.config import LatestConfig
from ynab_unlinked.core.detect import Candidate, detect_loaders
from ynab_unlinked.core.importing import (
    ImportPlan,
    ImportResult,
    ImportRow,
    build_import_plan,
    commit_import_plan,
    file_digest,
    import_entry,
    rows_to_send,
    send_count,
)
from ynab_unlinked.entities.registry import loaders
from ynab_unlinked.formatter import Formatter
from ynab_unlinked.store import ExcludedRow, StoredAccount
from ynab_unlinked.text import done_title
from ynab_unlinked.web import shell
from ynab_unlinked.web.components import set_class
from ynab_unlinked.web.components.controls import switch
from ynab_unlinked.web.components.dropzone import dropzone
from ynab_unlinked.web.state import state
from ynab_unlinked.web.storage import tab_storage, user_storage
from ynab_unlinked.web.views.import_.cards import (
    Progress,
    done_card,
    files_footer,
    progress_card,
    review_card,
    review_footer,
)
from ynab_unlinked.web.views.import_.data import (
    HIDE_SETTLED,
    STEPS,
    ImportFile,
    Status,
    Totals,
    account_label,
    chosen_accounts,
    excluded_row,
    forget_gone_account,
    held_count,
    imported_files,
    left_out_count,
    mark_repeated,
    problem_text,
    read_file,
    scheduled_count,
    send_counts,
    take_candidate,
)
from ynab_unlinked.web.views.import_.refused import RefusedCard, RefusedFile
from ynab_unlinked.web.views.import_.removal import offer_removal
from ynab_unlinked.web.views.import_.rows import draw_row
from ynab_unlinked.web.views.import_.tables import RowActions, status_legend
from ynab_unlinked.web.wording import IMPORT_FAILED, left_out_entry, plural, ynab_error_message

_FLOW_KEY = "yul.import_flow"
_SHOW_ALL_KEY = "yul.import_show_all"


def _hide_settled() -> bool:
    """Whether the tables hide the rows that are not sent: yes until the user turned it off
    (or outside a browser session)."""
    try:
        return user_storage().get(_SHOW_ALL_KEY) is not True
    except RuntimeError:
        return True


class ImportFlow:
    """One run of the Files -> Review -> Done flow in one browser tab."""

    def __init__(self) -> None:
        self.files: list[ImportFile] = []
        self.rows: dict[int, ui.element] = {}
        self.tempdir: TemporaryDirectory[str] | None = None
        self.step = 0
        self.committing = False
        self.reconciled = False
        self.hide_settled = _hide_settled()
        """The tables list only the rows to send or to check (`data.HIDE_SETTLED`)."""
        self.next_key = 1
        self.account_names: dict[str, str] | None = None
        self.accounts: list[StoredAccount] | None = None
        """Every account of the budget, closed ones too; None until read, or if that failed."""
        self.accounts_synced: dt.datetime | None = None
        """`state().last_sync` when `accounts` were read: a newer sync reads them again."""
        self.stepper: list[ui.element] = []
        self.content: ui.element | None = None
        self.drop_area: ui.element | None = None
        self.file_list: ui.element | None = None
        self.footer: ui.element | None = None
        self.review_boxes: dict[int, ui.element] = {}
        self.legend: ui.element | None = None
        self.filter: ui.element | None = None

    # ---- lifecycle -----------------------------------------------------------------------

    def render(self) -> ui.element:
        with ui.element("div").classes("yul-imp") as root:
            with ui.element("div").classes("yul-imp-stepper").mark("stepper"):
                for index, title in enumerate(STEPS):
                    if index:
                        ui.element("div").classes("yul-imp-ln")
                    with ui.element("div").classes("yul-imp-st").mark(f"step-{index + 1}") as st:
                        ui.label(str(index + 1)).classes("num")
                        ui.label(title)
                    self.stepper.append(st)
                ui.element("span").classes("yul-grow")
                self.filter = switch(HIDE_SETTLED, self.hide_settled, self.set_hide_settled)
                self.filter.mark("hide-settled")
            self.content = ui.element("div")
        self.show_files()
        return root

    def close(self) -> None:
        """Remove the uploaded files from disk."""
        if self.tempdir is not None:
            self.tempdir.cleanup()
            self.tempdir = None

    def reset(self) -> None:
        self.close()
        self.files = []
        self.rows = {}
        self.committing = False
        self.reconciled = False
        self.account_names = None
        self.accounts = None
        self.show_files()

    def set_step(self, step: int) -> None:
        self.step = step
        for index, element in enumerate(self.stepper):
            set_class(element, "on", index == step)
            set_class(element, "done", index < step)
        self.show_filter()

    def show_filter(self) -> None:
        """The switch is there while there are tables to filter: Files with a file, Review."""
        if self.filter is not None:
            self.filter.set_visibility(self.step < 2 and bool(self.files))

    def set_hide_settled(self, on: bool) -> None:
        self.hide_settled = on
        user_storage()[_SHOW_ALL_KEY] = not on
        if self.step == 0:
            for item in self.files:
                draw_row(self, item)
        elif self.step == 1:
            for item in self.ready:
                self.draw_review_card(item)
            self.draw_review_legend()

    def formatter(self) -> Formatter:
        return state().require_formatter()

    @property
    def active(self) -> list[ImportFile]:
        return [item for item in self.files if item.status is not Status.UNSUPPORTED]

    @property
    def ready(self) -> list[ImportFile]:
        return [item for item in self.files if item.status is Status.READY]

    # ---- files arriving ------------------------------------------------------------------

    async def add_files(self, uploads: Sequence[shell.UploadedFile]) -> None:
        if not uploads:
            return
        if self.committing:
            shell.notify("Wait for the import to finish before adding files", "warn")
            return
        if self.step == 2:
            self.reset()
        elif self.step == 1:
            self.show_files()

        if self.tempdir is None:
            self.tempdir = TemporaryDirectory(prefix="yul-import-")
        added: list[ImportFile] = []
        for upload in uploads:
            key = self.next_key
            self.next_key += 1
            name = Path(upload.name).name or "statement"
            path = Path(self.tempdir.name) / str(key) / name
            await upload.save(path)
            item = ImportFile(key=key, name=name, size=upload.size(), path=path)
            item.digest = await run.io_bound(file_digest, path) or ""
            mark_repeated(item, [*self.files, *added])
            added.append(item)

        first = not self.files
        self.files.extend(added)
        if first:
            self.draw_drop_area()
        for item in added:
            self.add_row(item)
            if item.status is Status.UNSUPPORTED:
                continue
            # NiceGUI returns the task as a bare `asyncio.Task`
            background_tasks.create(self.detect(item), name=f"yul detect {item.name}")
        self.draw_footer()

    async def detect(self, item: ImportFile) -> None:
        try:
            config, _ = state().require()
            detections = await run.io_bound(detect_loaders, [item.path], config)
        except Exception as error:
            item.status = Status.UNSUPPORTED
            item.problem = f"Could not be read: {error}"
            self.refresh(item)
            return
        [detection] = detections

        item.detection = detection
        if (best := detection.best) is not None:
            await self.use(item, best)
        elif detection.ambiguous:
            item.status = Status.CHOOSE
            self.refresh(item)
        else:
            item.status = Status.UNSUPPORTED
            item.problem = problem_text(detection, loaders())
            self.refresh(item)

    async def use(self, item: ImportFile, candidate: Candidate) -> None:
        """Take `candidate` for the file (detection applied the saved options): account, then plan."""
        config, _ = state().require()
        if not take_candidate(item, candidate, config.entity(candidate.loader.name)):
            self.refresh(item)
            return
        await self.advance(item)

    async def reparse(self, item: ImportFile, options: dict[str, str]) -> None:
        """Read the file again with other option values (a select on the row changed)."""
        if item.candidate is None:
            return
        item.version += 1
        version = item.version
        item.status = Status.PLANNING
        item.plan = None
        self.refresh(item)
        spec = item.candidate.loader
        transactions, error = await run.io_bound(read_file, spec, item.path, options) or ((), None)
        if version != item.version:
            return
        item.candidate = dataclasses.replace(
            item.candidate, options=options, transactions=transactions, error=error
        )
        await self.advance(item)

    async def advance(self, item: ImportFile) -> None:
        """Build the plan once the file has transactions and an account."""
        candidate = item.candidate
        if candidate is None:
            return
        if candidate.transactions is None:
            item.status = Status.ERROR
            item.problem = f"{candidate.loader.title} could not read it: {candidate.error}"
            self.refresh(item)
            return
        # The names of the accounts on every row, and the choices when one is missing
        await self.account_choices()
        forget_gone_account(item, self.accounts)
        if item.account_id is None:
            item.status = Status.ACCOUNT
            self.refresh(item)
            return

        config, client = state().require()
        store = state().store
        account_id = item.account_id
        item.version += 1
        version = item.version
        item.status = Status.PLANNING
        item.plan = None
        self.refresh(item)
        transactions = candidate.transactions

        def plan_file() -> ImportPlan:
            return build_import_plan(
                client,
                config.budget.id,
                account_id,
                candidate.loader.name,
                item.path,
                list(transactions),
                store=store,
            )

        try:
            plan = await run.io_bound(plan_file)
        except Exception as error:
            if version != item.version:
                return
            item.status = Status.ERROR
            item.problem = ynab_error_message(error)
            self.refresh(item)
            return
        if version != item.version:
            return
        item.plan = plan
        item.status = Status.READY
        item.problem = None
        self.refresh(item)

    async def account_choices(self) -> dict[str, str]:
        """Accounts a file can go to: every open account of the budget.

        Read from the budget copy (synced when a page opens and the copy is older than
        `AUTO_SYNC_AFTER`), so saved accounts are checked without asking YNAB. Read again
        after each sync, so an account closed in YNAB since is seen once the copy has it.
        """
        synced = state().last_sync
        if self.account_names is None or synced != self.accounts_synced:
            self.accounts_synced = synced
            try:
                self.accounts = await state().budget_accounts()
            except Exception as error:
                shell.notify(ynab_error_message(error), "warn")
                # The list read before, if any, until the next sync
                if self.account_names is None:
                    self.accounts = None
                    self.account_names = {}
                return self.account_names
            self.account_names = {a.id: a.name for a in self.accounts if not a.closed}
        return self.account_names

    def account_name(self, account_id: str) -> str:
        return account_label(account_id, self.account_names or {}, state().require()[0])

    # ---- row actions ---------------------------------------------------------------------

    async def pick_account(self, item: ImportFile, account_id: str | None) -> None:
        if not account_id:
            return
        item.account_id = account_id
        item.account_chosen = True
        item.account_gone = None
        await self.advance(item)

    async def change_option(self, item: ImportFile, key: str, value: str) -> None:
        if item.candidate is None or item.candidate.options.get(key) == value:
            return
        await self.reparse(item, {**item.candidate.options, key: value})

    def remove(self, item: ImportFile) -> None:
        item.version += 1
        if item in self.files:
            self.files.remove(item)
        if (row := self.rows.pop(item.key, None)) is not None:
            row.delete()
        if not self.files:
            self.reset()
            return
        self.draw_footer()

    def toggle(self, item: ImportFile) -> None:
        item.open = not item.open
        if (row := self.rows.get(item.key)) is not None:
            set_class(row, "open", item.open)

    # ---- step 1: files -------------------------------------------------------------------

    def show_files(self) -> None:
        self.set_step(0)
        assert self.content is not None
        self.content.clear()
        self.rows = {}
        with self.content:
            self.drop_area = ui.element("div")
            self.file_list = ui.element("div").classes("yul-imp-files").mark("import-files")
            self.footer = ui.element("div")
        self.draw_drop_area()
        for item in self.files:
            self.add_row(item)
        self.draw_footer()

    def draw_drop_area(self) -> None:
        if self.drop_area is None:
            return
        self.drop_area.clear()
        with self.drop_area:
            dropzone(self.add_files, compact=bool(self.files))

    def add_row(self, item: ImportFile) -> None:
        assert self.file_list is not None
        with self.file_list:
            row = ui.element("div").classes("yul-imp-file").mark(f"file-{item.key}")
        self.rows[item.key] = row
        draw_row(self, item)

    def refresh(self, item: ImportFile) -> None:
        if self.step == 0 and item in self.files:
            draw_row(self, item)
            self.draw_footer()

    def draw_footer(self) -> None:
        if self.footer is None or self.step != 0:
            return
        self.footer.clear()
        self.show_filter()
        if not self.files:
            return
        with self.footer:
            files_footer(self.files, self.active, self.ready, self.show_review)

    # ---- step 2: review ------------------------------------------------------------------

    def show_review(self) -> None:
        ready = self.ready
        if not ready or any(item.blocking for item in self.files):
            return
        self.set_step(1)
        assert self.content is not None
        self.content.clear()
        self.review_boxes = {}
        with self.content, ui.element("div").classes("yul-stagger"):
            self.legend = ui.element("div")
            for item in ready:
                self.review_boxes[item.key] = ui.element("div")
        with self.content:
            self.footer = ui.element("div")
        for item in ready:
            self.draw_review_card(item)
        self.draw_review_legend()
        self.draw_review_footer()

    def redraw_review(self, item: ImportFile) -> None:
        """After a row of `item` changed: its card, and the legend and footer that count it."""
        self.draw_review_card(item)
        self.draw_review_legend()
        self.draw_review_footer()

    def draw_review_legend(self) -> None:
        if self.legend is None or self.step != 1:
            return
        self.legend.clear()
        with self.legend:
            status_legend(
                [item.plan for item in self.ready if item.plan is not None], self.hide_settled
            )

    def draw_review_card(self, item: ImportFile) -> None:
        if (box := self.review_boxes.get(item.key)) is None or item.plan is None:
            return
        box.clear()
        actions = RowActions(
            leave_out=lambda row: self.leave_out(item, row),
            include=lambda row: self.include(item, row),
            send_anyway=lambda row: self.send_anyway(item, row),
        )
        with box:
            review_card(
                item,
                self.account_name(item.plan.account_id),
                self.formatter(),
                actions,
                hide_settled=self.hide_settled,
            )

    def draw_review_footer(self) -> None:
        if self.footer is None or self.step != 1:
            return
        self.footer.clear()
        with self.footer:
            review_footer(
                self.ready,
                reconciled=self.reconciled,
                on_reconciled=lambda on: setattr(self, "reconciled", on),
                on_back=self.show_files,
                on_import=self.commit,
            )

    async def leave_out(self, item: ImportFile, row: ImportRow) -> None:
        """Leave the row out of this import and of every later one to the account."""
        if item.plan is None or self.committing:
            return
        excluded = excluded_row(item.plan.account_id, row)
        if not await self.note_left_out("exclude", excluded):
            return
        item.plan = item.plan.exclude({row.import_id})
        self.redraw_review(item)
        shell.notify(f"{row.transaction.payee} left out of imports")

    async def include(self, item: ImportFile, row: ImportRow) -> None:
        """Send a row left out before, in this import and the later ones."""
        if item.plan is None or self.committing:
            return
        if not await self.note_left_out("include", excluded_row(item.plan.account_id, row)):
            return
        item.plan = item.plan.include({row.import_id})
        self.redraw_review(item)
        shell.notify(f"{row.transaction.payee} included in imports again")

    async def send_anyway(self, item: ImportFile, row: ImportRow) -> None:
        """Send a row that may be in YNAB with this import. Nothing to remember: once sent,
        YNAB holds it."""
        if item.plan is None or self.committing:
            return
        item.plan = item.plan.send_anyway({row.import_id})
        self.redraw_review(item)
        shell.notify(f"{row.transaction.payee} will be {'scheduled' if row.future else 'imported'}")

    async def note_left_out(self, kind: Literal["exclude", "include"], row: ExcludedRow) -> bool:
        """Save the choice on this computer and log it. False, after a toast, when it failed."""
        config, _ = state().require()
        store = state().store
        message, details = left_out_entry(
            kind, row, self.account_name(row.account_id), self.formatter()
        )

        try:
            if kind == "exclude":
                await run.io_bound(store.exclude, config.budget.id, row)
            else:
                await run.io_bound(store.include, config.budget.id, row.account_id, row.import_id)
            await run.io_bound(store.log, config.budget.id, kind, message, details)
        except Exception as error:
            shell.notify(f"Could not save it on this computer: {error}", "error")
            return False
        return True

    # ---- step 3: done --------------------------------------------------------------------

    async def commit(self) -> None:
        if self.committing:
            return
        ready = [item for item in self.ready if item.plan is not None]
        self.committing = True
        done: list[ImportFile] = []
        try:
            if await self.accounts_gone(ready):
                return
            done, removal = await self.commit_files(ready)
        except Exception:
            # The import button that started the commit is gone with the review
            assert self.content is not None
            with self.content:
                shell.notify(IMPORT_FAILED, "error")
            return
        finally:
            self.committing = False
        # The import is over: what is left is a question about the files it read
        await offer_removal(imported_files(done, self.files), removal)

    async def accounts_gone(self, ready: Sequence[ImportFile]) -> bool:
        """Check the saved accounts again before sending: a sync since the files were read
        may say YNAB closed one. Those files go back to the list to pick another account."""
        await self.account_choices()
        gone = [item for item in ready if forget_gone_account(item, self.accounts)]
        if not gone:
            return False
        for item in gone:
            item.status = Status.ACCOUNT
        self.show_files()
        names = ", ".join(item.name for item in gone)
        shell.notify(
            f"Pick another account for {names}: the saved one is no longer open in YNAB", "warn"
        )
        return True

    async def commit_files(
        self, ready: Sequence[ImportFile]
    ) -> tuple[list[ImportFile], ui.element]:
        """Send every file in turn. Returns the ones that are done (sent, or with nothing
        new to send) and the element under the Done card for what happens to them next."""
        await self.save_accounts(ready)
        config, client = state().require()
        cleared = (
            TransactionClearedStatus.RECONCILED
            if self.reconciled
            else TransactionClearedStatus.CLEARED
        )

        self.set_step(2)
        assert self.content is not None
        self.content.clear()
        progress: dict[int, Progress] = {}
        with self.content:
            for item, sending in zip(ready, send_counts(ready), strict=True):
                assert item.plan is not None
                progress[item.key] = progress_card(
                    item, self.account_name(item.plan.account_id), sum(sending)
                )
            done_area = ui.element("div")
            removal = ui.element("div").classes("yul-imp-removal").mark("removal")

        store = state().store
        totals = Totals()
        done: list[ImportFile] = []
        refused: list[RefusedFile] = []
        committed: list[ImportPlan] = []
        turned_away: set[tuple[str, str]] = set()
        for item in ready:
            assert item.plan is not None and item.candidate is not None
            plan = item.plan
            card = progress[item.key]
            # A row an earlier file sent is there by now, unless YNAB did not take it: that
            # one is counted once, as refused or not scheduled
            sending = {row.import_id for row in rows_to_send(plan, committed)}
            repeated = [
                row
                for row in plan.unsent
                if row.import_id not in sending
                and (plan.account_id, row.import_id) not in turned_away
            ]
            creates, schedules = send_count(repeated)
            totals.skipped += plan.already_imported_count + creates
            totals.already_scheduled += scheduled_count(plan) + schedules
            totals.left_out += left_out_count(plan)
            totals.held += held_count(plan)
            if not sending:
                card.nothing_new()
                done.append(item)
                continue
            card.running()
            try:
                result = await run.io_bound(
                    commit_import_plan,
                    client,
                    config.budget.id,
                    plan,
                    cleared,
                    store=store,
                    earlier=tuple(committed),
                )
            except Exception as error:
                totals.failed += 1
                message = ynab_error_message(error)
                card.failed(message)
                shell.notify(f"{item.name}: {message}", "error")
                continue
            committed.append(plan)
            not_taken = [*result.refused, *(failed.row for failed in result.unscheduled)]
            turned_away.update((plan.account_id, row.import_id) for row in not_taken)
            totals.created += result.created
            totals.scheduled += len(result.scheduled)
            totals.refused += len(result.refused)
            totals.unscheduled += len(result.unscheduled)
            card.created(result, self.formatter())
            if result.unscheduled:
                # The file is still needed for the rows YNAB does not have
                rows = plural(len(result.unscheduled), "row")
                shell.notify(f"{item.name}: {rows} could not be scheduled", "error")
            else:
                done.append(item)
            await self.log(item, plan, result)
            if result.refused:
                refused.append(
                    RefusedFile(
                        key=item.key,
                        bank=item.candidate.loader.title,
                        account_id=plan.account_id,
                        account_name=self.account_name(plan.account_id),
                        file=item.name,
                        rows=result.refused,
                    )
                )

        self.close()
        with done_area:
            done_card(totals, self.reset)
            if refused:
                RefusedCard(refused, self.formatter(), self.note_left_out)
        if totals.created or totals.scheduled:
            # Reconcile and Net worth sync before showing the store again
            state().invalidate()
            shell.notify(done_title(totals.created, totals.scheduled))
        return done, removal

    async def save_accounts(self, items: Sequence[ImportFile]) -> None:
        if not (chosen := chosen_accounts(items)):
            return

        def set_accounts(config: LatestConfig) -> None:
            for name, account_id in chosen:
                config.set_entity_account(name, account_id)

        await shell.save_config(set_accounts)
        for item in items:
            item.account_chosen = False

    async def log(self, item: ImportFile, plan: ImportPlan, result: ImportResult) -> None:
        config, _ = state().require()
        assert item.candidate is not None
        message, details = import_entry(
            item.candidate.loader.name,
            item.name,
            self.account_name(plan.account_id),
            plan,
            result,
        )
        try:
            await run.io_bound(state().store.log, config.budget.id, "import", message, details)
        except Exception as error:
            shell.notify(f"Could not record the import in the activity log: {error}", "warn")


@shell.view(
    shell.IMPORT_PATH,
    key="import",
    title="Import",
    subtitle="Files → Review → Done",
    icon="import",
    order=20,
    live=False,
)
async def import_view() -> None:
    storage = tab_storage()
    if isinstance(previous := storage.get(_FLOW_KEY), ImportFlow):
        previous.close()
    flow = ImportFlow()
    storage[_FLOW_KEY] = flow
    # NiceGUI types the handler as a bare `Callable`
    context.client.on_delete(flow.close)

    root = flow.render()
    shell.on_drop(flow.add_files, owner=root)
    if pending := shell.pending_uploads():
        await flow.add_files(pending)
