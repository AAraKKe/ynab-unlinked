"""Turn the transactions of a bank export into YNAB transactions."""

from __future__ import annotations

import datetime as dt
import hashlib
from collections.abc import Collection, Sequence
from dataclasses import dataclass, replace
from enum import StrEnum
from pathlib import Path
from typing import Any

from ynab import (
    ScheduledTransactionDetail,
    ScheduledTransactionFrequency,
    TransactionClearedStatus,
    TransactionDetail,
)

from ynab_unlinked import clock
from ynab_unlinked.core.progress import NO_PROGRESS, Progress
from ynab_unlinked.models import PendingImport, Transaction, assign_import_ids, milliunits
from ynab_unlinked.store import Store
from ynab_unlinked.text import import_message
from ynab_unlinked.ynab_api.client import Client
from ynab_unlinked.ynab_api.errors import Failure, classify

IMPORT_BUFFER_DAYS = 15
"""Days before the earliest transaction of a file that YNAB is read from to spot the rows it
already has (`yul load --buffer`, the app's import)."""

MATCH_WINDOW_DAYS = 10
"""How far apart YNAB still matches an imported transaction with one entered by hand of the
same amount."""


class RowStatus(StrEnum):
    NEW = "new"
    """Sent to YNAB on commit."""
    SCHEDULE = "schedule"
    """Dated after today, which YNAB refuses in a transaction: created on commit as a scheduled
    transaction on its own date."""
    SCHEDULED = "scheduled"
    """A scheduled transaction waiting in YNAB has its date and amount: never sent."""
    IN_YNAB = "in_ynab"
    """YNAB holds its import id: never sent again."""
    MATCHED = "matched"
    """Matched in YNAB with a transaction entered by hand that did not take the import id (a
    reconciled one): in YNAB too, never sent again."""
    MAYBE_IN_YNAB = "maybe_in_ynab"
    """Probably the import behind a match the budget copy has no record of, or a transaction
    scheduled for a day near it (`ImportRow.twin`): held back until the user sends it anyway or
    leaves it out."""
    EXCLUDED = "excluded"
    """Left out by the user, saved in the store so later runs leave it out too."""


@dataclass(frozen=True)
class Twin:
    """A transaction in YNAB with the amount of a row, which may be that row.

    Either one entered by hand that YNAB matched with an imported one nobody can name: YNAB
    hides the imported transaction and the budget copy never saw it (it was matched before a
    sync brought it), so its import id is lost. A row of the same amount around this date is
    most likely that import. Or a `scheduled` one, on its next date.
    """

    date: dt.date
    payee: str
    scheduled: bool = False


@dataclass(frozen=True)
class ImportRow:
    transaction: Transaction
    import_id: str
    already_imported: bool
    matched: bool = False
    """YNAB holds it only through a match (`RowStatus.MATCHED`); `already_imported` is True."""
    excluded: bool = False
    """In the store's registry of rows left out of imports."""
    future: bool = False
    """Dated after the day the plan was built (`RowStatus.SCHEDULE`)."""
    scheduled: Twin | None = None
    """The scheduled transaction in YNAB this row is (`RowStatus.SCHEDULED`)."""
    twin: Twin | None = None
    """The transaction in YNAB this row may already be (`RowStatus.MAYBE_IN_YNAB`)."""
    anyway: bool = False
    """The user sends it although it has a `twin`. Only for this plan: once sent, YNAB holds
    its import id."""

    @property
    def status(self) -> RowStatus:
        if self.already_imported:
            return RowStatus.MATCHED if self.matched else RowStatus.IN_YNAB
        if self.excluded:
            return RowStatus.EXCLUDED
        if self.scheduled is not None:
            return RowStatus.SCHEDULED
        if self.twin is not None and not self.anyway:
            return RowStatus.MAYBE_IN_YNAB
        return RowStatus.SCHEDULE if self.future else RowStatus.NEW


@dataclass(frozen=True)
class ImportPlan:
    entity_name: str
    account_id: str
    input_file: Path
    rows: tuple[ImportRow, ...]

    @property
    def new_rows(self) -> tuple[ImportRow, ...]:
        """The rows a commit creates as transactions."""
        return self.with_status(RowStatus.NEW)

    @property
    def rows_to_schedule(self) -> tuple[ImportRow, ...]:
        """The rows a commit creates as scheduled transactions."""
        return self.with_status(RowStatus.SCHEDULE)

    @property
    def unsent(self) -> tuple[ImportRow, ...]:
        """Every row YNAB does not have yet: the new ones and the ones to schedule."""
        return tuple(row for row in self.rows if row.status in (RowStatus.NEW, RowStatus.SCHEDULE))

    @property
    def already_imported_count(self) -> int:
        return sum(1 for row in self.rows if row.already_imported)

    def with_status(self, status: RowStatus) -> tuple[ImportRow, ...]:
        return tuple(row for row in self.rows if row.status is status)

    def include(self, import_ids: Collection[str]) -> ImportPlan:
        """The plan with these rows sent on commit again."""
        return self._change(import_ids, excluded=False)

    def exclude(self, import_ids: Collection[str]) -> ImportPlan:
        """The plan with these rows left out of the commit."""
        return self._change(import_ids, excluded=True)

    def send_anyway(self, import_ids: Collection[str]) -> ImportPlan:
        """The plan with these rows sent on commit although they may be in YNAB."""
        return self._change(import_ids, anyway=True)

    def _change(self, import_ids: Collection[str], **fields: bool) -> ImportPlan:
        return replace(
            self,
            rows=tuple(
                replace(row, **fields) if row.import_id in import_ids else row for row in self.rows
            ),
        )


@dataclass(frozen=True)
class Unscheduled:
    """A row that could not be scheduled, and why."""

    row: ImportRow
    error: Exception


@dataclass(frozen=True)
class ImportResult:
    created: int
    """How many transactions YNAB created, the scheduled ones aside."""
    refused: tuple[ImportRow, ...] = ()
    """The rows sent that YNAB did not take: it already had their import id.

    YNAB keeps the import id of every transaction it ever imported, deleted ones too, and
    refuses it for good. yul reads only live transactions, so a row whose transaction was
    deleted in YNAB is offered as new on every import and refused every time, until the
    user leaves it out (`Store.exclude`). Both frontends list these rows and offer that.
    """
    repeated: tuple[ImportRow, ...] = ()
    """The rows not sent: a file of the same import sent them to the account before this one
    (`rows_to_send`)."""
    scheduled: tuple[ImportRow, ...] = ()
    """The rows YNAB took as scheduled transactions."""
    unscheduled: tuple[Unscheduled, ...] = ()
    """The rows to schedule that failed. What the rest of the result says did happen."""


def rows_to_send(plan: ImportPlan, earlier: Sequence[ImportPlan] = ()) -> tuple[ImportRow, ...]:
    """The rows a commit of `plan` sends: its new rows and the ones to schedule, without the
    ones a file of the same import sent to the account before it. `earlier` are the plans of the import committed
    so far, or, before anything is sent, the ones that come before this one.

    Every plan of an import is built before anything is sent, so two exports that overlap
    (not two copies of one file: `unique_files`) both have the shared rows as new. Sent
    again, YNAB answers them as duplicates, since it holds them from the first file, and
    they would be reported as refused (`ImportResult.refused`) although nothing is wrong
    with them. A row to schedule would be scheduled twice: YNAB gives those no import id. A row
    the first file sent and YNAB did not take is reported once, by that file.
    """
    sent = {
        row.import_id
        for other in earlier
        if other.account_id == plan.account_id
        for row in other.unsent
    }
    return tuple(row for row in plan.unsent if row.import_id not in sent)


def send_count(rows: Sequence[ImportRow]) -> tuple[int, int]:
    """How many of the rows a commit sends it creates, and how many it schedules."""
    scheduled = sum(1 for row in rows if row.status is RowStatus.SCHEDULE)
    return len(rows) - scheduled, scheduled


def import_entry(
    loader: str, file: str, account_name: str, plan: ImportPlan, result: ImportResult
) -> tuple[str, dict[str, Any]]:
    """The message and details of the `import` activity entry of one committed file, the
    same from both frontends (ARCHITECTURE 3.4). `loader` is the config key of the bank."""
    excluded = len(plan.with_status(RowStatus.EXCLUDED))
    details: dict[str, Any] = {
        "loader": loader,
        "account_id": plan.account_id,
        "account_name": account_name,
        "file": file,
        "created": result.created,
        "duplicates": len(result.refused),
        "refused": _logged(result.refused),
        "scheduled": _logged(result.scheduled),
        "unscheduled": _logged([failed.row for failed in result.unscheduled]),
        "skipped": plan.already_imported_count,
        "already_scheduled": len(plan.with_status(RowStatus.SCHEDULED)),
        "repeated": len(result.repeated),
        "matched": len(plan.with_status(RowStatus.MATCHED)),
        "excluded": excluded,
        "held": len(plan.with_status(RowStatus.MAYBE_IN_YNAB)),
    }
    message = import_message(
        result.created,
        account_name,
        file,
        excluded,
        len(result.refused),
        scheduled=len(result.scheduled),
        unscheduled=len(result.unscheduled),
    )
    return message, details


def _logged(rows: Sequence[ImportRow]) -> list[dict[str, Any]]:
    """The rows as an activity entry keeps them."""
    return [
        {
            "import_id": row.import_id,
            "date": row.transaction.date.isoformat(),
            "amount": milliunits(row.transaction.amount),
            "payee": row.transaction.payee,
        }
        for row in rows
    ]


def file_digest(input_file: Path) -> str:
    """The SHA-256 of the file's bytes: two copies of one export have the same digest."""
    return hashlib.sha256(input_file.read_bytes()).hexdigest()


def unique_files(files: Sequence[Path]) -> tuple[list[Path], list[tuple[Path, Path]]]:
    """
    The files, each export once, and the (copy, first) pairs of the ones left out.

    A second copy would show every row as new again and only be turned away by YNAB, as
    duplicates, once the first copy is in.
    """
    seen: dict[str, Path] = {}
    unique: list[Path] = []
    copies: list[tuple[Path, Path]] = []
    for input_file in files:
        digest = file_digest(input_file)
        if (first := seen.get(digest)) is not None:
            copies.append((input_file, first))
            continue
        seen[digest] = input_file
        unique.append(input_file)
    return unique, copies


def build_import_plan(
    client: Client,
    budget_id: str,
    account_id: str,
    entity_name: str,
    input_file: Path,
    transactions: list[Transaction],
    buffer_days: int = IMPORT_BUFFER_DAYS,
    progress: Progress = NO_PROGRESS,
    store: Store | None = None,
) -> ImportPlan:
    """
    Pair every transaction with its import id and give each row its status.

    YNAB is read for the account from `buffer_days` before the earliest transaction, so a row
    YNAB dated a few days off from the export is still recognised.

    `store`, the budget copy, adds what the account listing cannot show:

    - Matches. When the user matches an imported transaction with one entered by hand, YNAB
      keeps the latter and copies the import id onto it, except onto a reconciled one: that
      one only points at the imported transaction (`matched_transaction_id`), which YNAB
      hides from the listing and answers 404 for. Only the copy, filled by the delta, still
      holds that transaction and its import id, so a row with that id is in YNAB.
    - The rows the user left out of imports to the account (`RowStatus.EXCLUDED`).

    A match the copy cannot name (it never saw the imported transaction, or there is no
    copy) leaves only the transaction entered by hand. A row YNAB does not hold with the
    same amount, dated within `MATCH_WINDOW_DAYS` of it, gets it as its `twin` and is held
    back (`RowStatus.MAYBE_IN_YNAB`); each such transaction is the twin of one row, the
    closest in date.

    A row dated after today is to be scheduled (`RowStatus.SCHEDULE`). YNAB gives scheduled
    transactions no import id, so the ones it has are told by account, date and amount
    (`_with_schedules`).
    """
    pending = assign_import_ids(transactions)
    if not pending:
        return ImportPlan(entity_name, account_id, input_file, rows=())

    earliest = min(t.date for t in transactions)

    progress.start("Reading transactions...")
    ynab_transactions = client.transactions(
        budget_id=budget_id,
        account_id=account_id,
        since_date=earliest - dt.timedelta(days=buffer_days),
    )
    progress.done("Transactions read")

    known_ids = frozenset(t.import_id for t in ynab_transactions if t.import_id is not None)
    # Survivors that did not take the import id of the transaction they were matched with
    pointers = {
        t.matched_transaction_id
        for t in ynab_transactions
        if not t.deleted and t.import_id is None and t.matched_transaction_id is not None
    } - {t.id for t in ynab_transactions}
    matched_ids: dict[str, str] = {}
    excluded: frozenset[str] = frozenset()
    if store is not None:
        matched_ids = store.import_ids(budget_id, pointers)
        excluded = frozenset(row.import_id for row in store.excluded(budget_id, account_id))

    unnamed = [
        t
        for t in ynab_transactions
        if not t.deleted
        and t.import_id is None
        and t.matched_transaction_id in pointers - matched_ids.keys()
    ]
    rows = _with_twins(_rows(pending, known_ids, frozenset(matched_ids.values())), unnamed)
    if not all(row.already_imported for row in rows):
        progress.start("Reading scheduled transactions...")
        waiting = _schedules(client.scheduled_transactions(budget_id), account_id)
        progress.done()
        rows = _with_schedules(rows, waiting)
    return ImportPlan(entity_name, account_id, input_file, rows).exclude(excluded)


def _rows(
    pending: Sequence[PendingImport], known_ids: frozenset[str], matched_ids: frozenset[str]
) -> tuple[ImportRow, ...]:
    today = clock.today()
    rows: list[ImportRow] = []
    for p in pending:
        held = p.import_id in known_ids or p.legacy_import_id in known_ids
        matched = not held and p.import_id in matched_ids
        rows.append(
            ImportRow(
                transaction=p.transaction,
                import_id=p.import_id,
                already_imported=held or matched,
                matched=matched,
                future=p.transaction.date > today,
            )
        )
    return tuple(rows)


def _with_twins(
    rows: tuple[ImportRow, ...], unnamed: Sequence[TransactionDetail]
) -> tuple[ImportRow, ...]:
    """The rows, each one YNAB does not hold paired with the transaction of `unnamed` it may be.

    Closest dates first, each side once: of two rows of the same amount only one is the
    import a transaction was matched with.
    """
    pairs = sorted(
        (abs((survivor.var_date - row.transaction.date).days), index, position)
        for index, row in enumerate(rows)
        if not row.already_imported
        for position, survivor in enumerate(unnamed)
        if survivor.amount == milliunits(row.transaction.amount)
        and abs((survivor.var_date - row.transaction.date).days) <= MATCH_WINDOW_DAYS
    )
    twins: dict[int, Twin] = {}
    taken: set[int] = set()
    for _, index, position in pairs:
        if index in twins or position in taken:
            continue
        taken.add(position)
        survivor = unnamed[position]
        twins[index] = Twin(date=survivor.var_date, payee=survivor.payee_name or "")
    return tuple(
        replace(row, twin=twins[index]) if index in twins else row for index, row in enumerate(rows)
    )


@dataclass(frozen=True)
class _Schedule:
    """A scheduled transaction of the account of an import, as that account will see it."""

    amount: int
    recurring: bool
    twin: Twin


def _schedules(scheduled: Sequence[ScheduledTransactionDetail], account_id: str) -> list[_Schedule]:
    """The ones of the account, transfers into it included: YNAB lists a transfer once, from
    the account the money leaves, so the payment of a card is there with the other sign."""
    found: list[_Schedule] = []
    for s in scheduled:
        if str(s.account_id) == account_id:
            amount, payee = s.amount, s.payee_name or ""
        elif str(s.transfer_account_id) == account_id:
            amount, payee = -s.amount, f"Transfer : {s.account_name}"
        else:
            continue
        found.append(
            _Schedule(
                amount=amount,
                recurring=s.frequency != ScheduledTransactionFrequency.NEVER.value,
                twin=Twin(date=s.date_next, payee=payee, scheduled=True),
            )
        )
    return found


def _with_schedules(
    rows: tuple[ImportRow, ...], waiting: Sequence[_Schedule]
) -> tuple[ImportRow, ...]:
    """The rows YNAB does not hold, each with the scheduled transaction it is or may be.

    The same amount on the same day is the row (`ImportRow.scheduled`), today and earlier
    too: YNAB enters a scheduled transaction when the budget is opened from its day on, not on
    its own, and does not match an import with one it has not entered. Sent then, the row would
    be there twice. Once entered it is a transaction as any entered by hand, and the next
    import of the row is matched with it by YNAB. Of two equal rows, one scheduled transaction
    is the first only.

    The same amount on another day may be the row (`ImportRow.twin`), and the user decides:

    - one left within `MATCH_WINDOW_DAYS`: the bank moved a payment a few days. A recurring
      one only for a row after today, since one of every week is always near last week's row;
    - a recurring one that comes before a row after today: the row may be a later time of it.
    """
    left = list(waiting)
    result: list[ImportRow] = []
    for row in rows:
        same = None if row.already_imported else _same_day(row, left)
        if same is not None:
            left.remove(same)
            row = replace(row, scheduled=same.twin)
        result.append(row)

    for index, row in enumerate(result):
        if row.already_imported or row.scheduled is not None or row.twin is not None:
            continue
        near = min(
            (s for s in waiting if _may_be(row, s, taken=s not in left)),
            key=lambda s: abs((s.twin.date - row.transaction.date).days),
            default=None,
        )
        if near is None:
            continue
        if near in left and not near.recurring:
            left.remove(near)
        result[index] = replace(row, twin=near.twin)
    return tuple(result)


def _same_day(row: ImportRow, waiting: Sequence[_Schedule]) -> _Schedule | None:
    return next(
        (
            s
            for s in waiting
            if s.amount == milliunits(row.transaction.amount)
            and s.twin.date == row.transaction.date
        ),
        None,
    )


def _may_be(row: ImportRow, schedule: _Schedule, *, taken: bool) -> bool:
    if schedule.amount != milliunits(row.transaction.amount):
        return False
    if schedule.recurring and not row.future:
        return False
    days = (row.transaction.date - schedule.twin.date).days
    if schedule.recurring and days > 0:
        return True
    return not taken and abs(days) <= MATCH_WINDOW_DAYS


def commit_import_plan(
    client: Client,
    budget_id: str,
    plan: ImportPlan,
    cleared: TransactionClearedStatus,
    progress: Progress = NO_PROGRESS,
    store: Store | None = None,
    earlier: Sequence[ImportPlan] = (),
) -> ImportResult:
    """Create the rows YNAB does not hold yet and report the ones it refused anyway
    (`ImportResult.refused`: most often imported before and deleted in YNAB since).

    `earlier` are the plans of the same import committed before this one: the rows they
    sent to the account are not sent again (`rows_to_send`, `ImportResult.repeated`).

    The transactions YNAB created go into `store`, the budget copy, at once. A match made in
    YNAB before the next sync hides the imported transaction from every later answer: saved
    here, the copy can still name it (`build_import_plan`) the next time the row is in a file.

    The rows after today are scheduled last, one by one. A failure to create the others raises
    and nothing was written; from then on nothing raises, since something may be in YNAB: a
    row that could not be scheduled is in `ImportResult.unscheduled`.
    """
    to_send = rows_to_send(plan, earlier)
    sending = {row.import_id for row in to_send}
    repeated = tuple(row for row in plan.unsent if row.import_id not in sending)
    # A review left open past midnight: a row planned for tomorrow may be today's by now
    today = clock.today()
    to_schedule = [
        row for row in to_send if row.status is RowStatus.SCHEDULE and row.transaction.date > today
    ]
    to_create = [row for row in to_send if row not in to_schedule]

    refused: tuple[ImportRow, ...] = ()
    if to_create:
        refused = _create(client, budget_id, plan.account_id, to_create, cleared, progress, store)
    scheduled, unscheduled = _schedule(client, budget_id, plan.account_id, to_schedule, progress)
    return ImportResult(
        created=len(to_create) - len(refused),
        refused=refused,
        repeated=repeated,
        scheduled=scheduled,
        unscheduled=unscheduled,
    )


def _create(
    client: Client,
    budget_id: str,
    account_id: str,
    rows: Sequence[ImportRow],
    cleared: TransactionClearedStatus,
    progress: Progress,
    store: Store | None,
) -> tuple[ImportRow, ...]:
    """Create the rows as transactions, all in one request. Returns the ones YNAB refused."""
    progress.start("Creating transactions...")
    created = client.create_transactions(
        budget_id=budget_id,
        account_id=account_id,
        # The legacy id only matters to recognise old imports, which the plan already did
        transactions=[PendingImport(row.transaction, row.import_id, "") for row in rows],
        cleared=cleared,
    )
    progress.done()

    if store is not None:
        try:
            store.save_transactions(budget_id, created.transactions)
        except Exception as error:
            # YNAB has them: the next sync brings them, unless they are matched before it
            progress.warn(f"The new transactions could not be saved on this computer: {error}")

    duplicates = frozenset(created.duplicate_import_ids)
    return tuple(row for row in rows if row.import_id in duplicates)


def _schedule(
    client: Client,
    budget_id: str,
    account_id: str,
    rows: Sequence[ImportRow],
    progress: Progress,
) -> tuple[tuple[ImportRow, ...], tuple[Unscheduled, ...]]:
    """Schedule each row on its date. Returns the ones YNAB took and the ones that failed.

    A row YNAB answers it does not want says nothing about the others, which are still tried.
    Without an answer (no connection, a timeout) they would all wait for the same failure.
    """
    if not rows:
        return (), ()
    done: list[ImportRow] = []
    failed: list[Unscheduled] = []
    stopped: Exception | None = None
    progress.start("Scheduling transactions...")
    for row in rows:
        if stopped is None:
            try:
                client.schedule_transaction(budget_id, account_id, row.transaction)
            except Exception as error:
                failed.append(Unscheduled(row, error))
                if classify(error).failure is not Failure.STATUS:
                    stopped = error
            else:
                done.append(row)
        else:
            failed.append(Unscheduled(row, stopped))
    progress.done()
    return tuple(done), tuple(failed)
