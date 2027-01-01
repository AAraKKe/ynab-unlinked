"""The Import flow's model, without NiceGUI: a file's state, why it cannot be imported, the
option choices, what is parsed and saved, and the words of the Done step and the log.
"""

from __future__ import annotations

import datetime as dt
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from enum import StrEnum
from pathlib import Path

from ynab_unlinked.config import LatestConfig, LoaderConfig
from ynab_unlinked.core.accounts import AccountState, account_state
from ynab_unlinked.core.detect import Candidate, Detection
from ynab_unlinked.core.imported_files import Imported, Removal, shown
from ynab_unlinked.core.importing import (
    ImportPlan,
    ImportRow,
    RowStatus,
    Twin,
    Unscheduled,
    rows_to_send,
    send_count,
)
from ynab_unlinked.entities.registry import AUTO, LoaderOption, LoaderSpec
from ynab_unlinked.formatter import Formatter
from ynab_unlinked.models import Transaction, milliunits
from ynab_unlinked.store import ExcludedRow, StoredAccount
from ynab_unlinked.text import name_list, refused_why
from ynab_unlinked.web.wording import plural, short_date, ynab_error_message

STEPS = ("Files", "Review", "Done")
FILE_COLORS = {
    "xlsx": "#1f8a5b",
    "xls": "#1f8a5b",
    "txt": "#5b63d6",
    "html": "#c2622a",
    "pdf": "#c2413a",
}
OTHER_FILE_COLOR = "#64748b"
YEARS_OFFERED = 3


class Status(StrEnum):
    DETECTING = "detecting"
    CHOOSE = "choose"
    """Several loaders read the file, the user picks one."""
    ACCOUNT = "account"
    """The loader has no account yet, or YNAB closed or deleted its saved one: the user picks
    one (`account_gone` says why when the saved one is gone)."""
    PLANNING = "planning"
    READY = "ready"
    ERROR = "error"
    """A loader was chosen but the file could not be read with it, or YNAB failed."""
    UNSUPPORTED = "unsupported"
    """No loader reads the file. Kept, greyed, and ignored."""


@dataclass(eq=False)
class ImportFile:
    key: int
    name: str
    size: int
    path: Path
    status: Status = Status.DETECTING
    detection: Detection | None = None
    candidate: Candidate | None = None
    account_id: str | None = None
    account_chosen: bool = False
    """Picked on the row: saved to the config when the import is confirmed."""
    account_gone: str | None = None
    """Why the saved account was dropped (closed or deleted in YNAB), shown until one is picked."""
    plan: ImportPlan | None = None
    problem: str | None = None
    digest: str = ""
    """SHA-256 of the bytes, to take a file dropped twice once."""
    open: bool = False
    version: int = 0
    """Bumped on every change, so an answer for an older state is dropped."""

    @property
    def suffix(self) -> str:
        return self.path.suffix[1:].lower()

    @property
    def blocking(self) -> bool:
        return self.status not in (Status.READY, Status.UNSUPPORTED)


def file_color(suffix: str) -> str:
    return FILE_COLORS.get(suffix, OTHER_FILE_COLOR)


def same_file(item: ImportFile, others: Sequence[ImportFile]) -> ImportFile | None:
    """The file already in the import with the same bytes as `item`, if any."""
    return next(
        (
            other
            for other in others
            if other is not item and other.digest and other.digest == item.digest
        ),
        None,
    )


def mark_repeated(item: ImportFile, others: Sequence[ImportFile]) -> None:
    """Grey out `item` when the same bytes are already in the import."""
    if (first := same_file(item, others)) is not None:
        item.status = Status.UNSUPPORTED
        item.problem = f"Already in this import as {first.name}"


def take_candidate(item: ImportFile, candidate: Candidate, saved: LoaderConfig | None) -> bool:
    """Read the file with `candidate` from now on, `saved` being its bank's settings.

    False when the bank is turned off: the file is then unsupported. Otherwise the plan is
    dropped, and the account comes from the settings unless one was picked on the row for
    this bank.
    """
    if saved is not None and not saved.enabled:
        item.candidate = candidate
        item.status = Status.UNSUPPORTED
        item.problem = f"{candidate.loader.title} is turned off in Settings › Banks"
        return False
    item.version += 1
    previous, item.candidate = item.candidate, candidate
    item.plan = None
    if previous is None or previous.loader != candidate.loader:
        item.account_chosen = False
    if not item.account_chosen:
        item.account_id = saved.account_id if saved else None
        item.account_gone = None
    return True


def forget_gone_account(item: ImportFile, accounts: Sequence[StoredAccount] | None) -> bool:
    """Drop the saved account of `item` when YNAB closed or deleted it, saying why in
    `account_gone`: the file then asks for another one, since YNAB would take the rows into
    a closed account and show them nowhere. Returns whether it dropped it.

    `accounts` are the budget's (closed ones included); None when they could not be read,
    and the saved account is kept: the plan then fails on YNAB's own error. An account
    picked on the row is never dropped, it was one of the open ones.
    """
    if item.candidate is None or item.account_id is None or item.account_chosen:
        return False
    if accounts is None:
        return False
    if (gone := account_state(item.account_id, accounts)) is AccountState.OPEN:
        return False
    item.account_id = None
    item.plan = None
    item.account_gone = (
        f"The account saved for {item.candidate.loader.title} {gone.reason}. Pick another one."
    )
    return True


def account_label(account_id: str, names: Mapping[str, str], config: LatestConfig) -> str:
    """The name of an account: from the budget, else from the settings, else its id."""
    if (name := names.get(account_id)) is not None:
        return name
    if (account := config.account(account_id)) is not None:
        return account.name
    return account_id


def problem_text(detection: Detection, specs: Sequence[LoaderSpec]) -> str:
    """Why a file without a usable loader cannot be imported."""
    if detection.candidates:
        errors = "; ".join(f"{c.loader.title}: {c.error}" for c in detection.candidates)
        return f"Could not be read. {errors}"
    if readers := [spec.title for spec in specs if spec.accepts(detection.input_file)]:
        return f"Does not look like a statement from {', '.join(readers)}"
    supported = sorted({str(t.value) for spec in specs for t in spec.input_types})
    return f"No bank exports this kind of file. Supported: {', '.join(supported)}"


def option_choices(option: LoaderOption, current: str, today: dt.date) -> list[str]:
    if option.choices:
        return [choice for choice in option.choices if choice != AUTO]
    if option.key == "year":
        years = [str(today.year - offset) for offset in range(YEARS_OFFERED)]
        return years if current in years else [current, *years]
    return [current]


def read_file(
    spec: LoaderSpec, path: Path, options: dict[str, str]
) -> tuple[tuple[Transaction, ...] | None, str | None]:
    """Read the file with the bank and these option values, as (transactions, None) or
    (None, why it failed). Blocking: run it through io_bound."""
    try:
        return tuple(spec.build(options).parse(path) or ()), None
    except Exception as error:
        return None, str(error)


def chosen_accounts(items: Sequence[ImportFile]) -> list[tuple[str, str]]:
    """(loader config key, account id) of the files whose account was picked on the row."""
    return [
        (item.candidate.loader.name, item.account_id)
        for item in items
        if item.candidate and item.account_chosen and item.account_id
    ]


STATUS_LABELS = {
    RowStatus.NEW: "new",
    RowStatus.SCHEDULE: "schedule",
    RowStatus.MAYBE_IN_YNAB: "may be in YNAB",
    RowStatus.SCHEDULED: "already scheduled",
    RowStatus.IN_YNAB: "already in YNAB",
    RowStatus.MATCHED: "matched in YNAB",
    RowStatus.EXCLUDED: "left out",
}
"""The tag of a row, in the order the legend lists them. In a table the one of a row to schedule
also says when (`status_tag`)."""

STATUS_MEANINGS = {
    RowStatus.NEW: "Sent to YNAB when you import.",
    RowStatus.SCHEDULE: (
        "Dated after today. YNAB gets it as a scheduled transaction on that date when you import."
    ),
    RowStatus.MAYBE_IN_YNAB: (
        "Has the same amount as a transaction you entered by hand and matched in YNAB, or "
        "scheduled there for another day, so it is probably there already. Not sent unless you "
        "say so."
    ),
    RowStatus.SCHEDULED: (
        "YNAB has it as a scheduled transaction, with the same date and amount. Never sent twice."
    ),
    RowStatus.IN_YNAB: "Imported before. Never sent twice.",
    RowStatus.MATCHED: (
        "YNAB matched it with a transaction you entered by hand. It is there, and never sent again."
    ),
    RowStatus.EXCLUDED: (
        "You left it out. Remembered on this computer until you include it again, here or in "
        "Settings › Data & privacy."
    ),
}
"""What each tag means, as the legend above the rows says it."""


def status_tag(row: ImportRow, today: dt.date) -> str:
    """The tag of a row in a table: "new", "schedule for 5 Jan"."""
    label = STATUS_LABELS[row.status]
    if row.status is RowStatus.SCHEDULE:
        return f"{label} for {short_date(row.transaction.date, today)}"
    return label


SETTLED = frozenset({RowStatus.SCHEDULED, RowStatus.IN_YNAB, RowStatus.MATCHED, RowStatus.EXCLUDED})
"""The rows an import never sends and that ask nothing of the user: `HIDE_SETTLED` hides them.
A row that may be in YNAB is not one of them, it waits for a choice."""

HIDE_SETTLED = "Hide rows already in YNAB or left out"
"""The switch over the tables, on until the user turns it off."""


def listed_rows(plan: ImportPlan, hide_settled: bool) -> list[tuple[int, ImportRow]]:
    """The rows of `plan` a table lists, each with its place in the plan (what its markers
    are numbered with, whatever is hidden): all of them, or without the `SETTLED` ones."""
    return [
        (index, row)
        for index, row in enumerate(plan.rows)
        if not (hide_settled and row.status in SETTLED)
    ]


def hidden_note(plan: ImportPlan) -> str | None:
    """What `HIDE_SETTLED` hides of `plan`: "Hidden: 12 already in YNAB, 1 left out". It starts
    with "Nothing to import." when that is every row. None when it hides nothing."""
    parts = [
        f"{count} {label}"
        for count, label in (
            (plan.already_imported_count, STATUS_LABELS[RowStatus.IN_YNAB]),
            (scheduled_count(plan), STATUS_LABELS[RowStatus.SCHEDULED]),
            (left_out_count(plan), STATUS_LABELS[RowStatus.EXCLUDED]),
        )
        if count
    ]
    if not parts:
        return None
    note = f"Hidden: {', '.join(parts)}"
    return note if listed_rows(plan, True) else f"Nothing to import. {note}"


def statuses_shown(plans: Sequence[ImportPlan], hide_settled: bool = False) -> list[RowStatus]:
    """The statuses of the rows of these plans that are listed, in the legend's order."""
    present = {row.status for plan in plans for _, row in listed_rows(plan, hide_settled)}
    return [status for status in STATUS_LABELS if status in present]


def left_out_count(plan: ImportPlan) -> int:
    """Rows the user left out of imports."""
    return len(plan.with_status(RowStatus.EXCLUDED))


def scheduled_count(plan: ImportPlan) -> int:
    """Rows not sent because YNAB has them as scheduled transactions."""
    return len(plan.with_status(RowStatus.SCHEDULED))


def held_count(plan: ImportPlan) -> int:
    """Rows not sent because they may be in YNAB, until the user decides."""
    return len(plan.with_status(RowStatus.MAYBE_IN_YNAB))


def send_counts(ready: Sequence[ImportFile]) -> list[tuple[int, int]]:
    """How many rows each of these files creates and schedules, in the order they are
    committed: a row two files share goes to an account with the first of them only
    (`core.importing.rows_to_send`)."""
    plans = [item.plan for item in ready if item.plan is not None]
    return [send_count(rows_to_send(plan, plans[:index])) for index, plan in enumerate(plans)]


def send_totals(ready: Sequence[ImportFile]) -> tuple[int, int]:
    """How many rows an import of these files creates and schedules."""
    counts = send_counts(ready)
    return sum(creates for creates, _ in counts), sum(schedules for _, schedules in counts)


def import_label(creates: int, schedules: int) -> str:
    """The button of Review: what it is about to do."""
    if not schedules:
        return f"Import {plural(creates, 'transaction')}"
    if not creates:
        return f"Schedule {plural(schedules, 'transaction')}"
    return f"Import {creates} and schedule {schedules}"


def twin_note(twin: Twin, formatter: Formatter) -> str:
    """Why a row may be in YNAB: the transaction there it looks like."""
    payee, date = twin.payee or "a transaction", formatter.format_date(twin.date)
    if twin.scheduled:
        return f"Same amount as {payee}, scheduled for {date} in YNAB"
    return f"Same amount as {payee} on {date} in YNAB"


def scheduled_note(row: ImportRow) -> str | None:
    """Which scheduled transaction in YNAB a row is, when its payee is not the bank's."""
    if row.scheduled is None or not row.scheduled.payee:
        return None
    if row.scheduled.payee.casefold() == row.transaction.payee.casefold():
        return None
    return f"Scheduled in YNAB as {row.scheduled.payee}"


def unscheduled_note(failed: Unscheduled, formatter: Formatter) -> str:
    """A row that could not be scheduled, and why, on its file's card in Done."""
    transaction = failed.row.transaction
    return (
        f"Could not schedule {transaction.payee} ({formatter.format_amount(transaction.amount)}) "
        f"for {formatter.format_date(transaction.date)}. {ynab_error_message(failed.error)}"
    )


def excluded_row(account_id: str, row: ImportRow) -> ExcludedRow:
    """What the store keeps of a row the user leaves out."""
    return ExcludedRow(
        account_id=account_id,
        import_id=row.import_id,
        date=row.transaction.date,
        amount=milliunits(row.transaction.amount),
        payee=row.transaction.payee,
    )


@dataclass
class Totals:
    """What an import of several files did, added up for the Done card."""

    created: int = 0
    scheduled: int = 0
    refused: int = 0
    """Rows YNAB did not take."""
    unscheduled: int = 0
    """Rows that could not be scheduled."""
    skipped: int = 0
    """Rows already in YNAB."""
    already_scheduled: int = 0
    left_out: int = 0
    held: int = 0
    """Rows that may be in YNAB."""
    failed: int = 0
    """Files of which nothing was sent."""

    @property
    def nothing_went_in(self) -> bool:
        """Something was sent, and nothing of it is in YNAB."""
        sent = self.refused or self.unscheduled or self.failed
        return bool(sent) and not (self.created or self.scheduled)


def done_summary(totals: Totals) -> str:
    """The line under the Done title: rows YNAB did not take, rows skipped, left out and
    held back, files failed."""

    def were(count: int) -> str:
        return f"{count} {'was' if count == 1 else 'were'}"

    skipped = totals.skipped
    lede = f"YNAB did not take {totals.refused}, see below. " if totals.refused else ""
    if totals.unscheduled:
        lede += f"{totals.unscheduled} could not be scheduled, see above. "
    if skipped or not totals.already_scheduled:
        lede += f"{were(skipped)} already there and {'was' if skipped == 1 else 'were'} skipped. "
    if totals.already_scheduled:
        lede += f"{were(totals.already_scheduled)} already scheduled and not sent again. "
    if totals.left_out:
        lede += f"{were(totals.left_out)} left out. "
    if totals.held:
        lede += (
            f"{totals.held} may be in YNAB and {'was' if totals.held == 1 else 'were'} not sent. "
        )
    if totals.failed:
        lede += f"{plural(totals.failed, 'file')} failed, see above."
    return lede.rstrip()


def refused_title(count: int) -> str:
    """The title of the warning under the Done card."""
    return f"YNAB did not take {plural(count, 'row')}"


def refused_lede(count: int) -> str:
    """Why YNAB did not take the rows, and what leaving them out does."""
    one = count == 1
    return (
        f"You asked for {'it' if one else 'them'} to be imported and yul sent "
        f"{'it' if one else 'them'}, but {refused_why(count)} Until you leave "
        f"{'it' if one else 'them'} out, every import of this statement offers "
        f"{'it' if one else 'them'} as new."
    )


def imported_files(done: Sequence[ImportFile], files: Sequence[ImportFile]) -> list[Imported]:
    """What to look for on this computer once `done` are imported: those files, and the
    ones of `files` greyed out as a second copy of one of them (the same bytes under
    another name are as imported as the first)."""
    digests = {item.digest for item in done if item.digest}
    found = (
        Imported(item.name, item.digest, item.size) for item in files if item.digest in digests
    )
    return list(dict.fromkeys(found))


REMOVE_COPIES = "Some of them are in more than one place, so yul asks before removing them."
REMOVE_REMEMBER = "Don't ask again"
SETTING_HINT = "Settings › Data & privacy changes it."
REMOVE_REMEMBER_HINT = f"yul does the same after every import from now on. {SETTING_HINT}"
REMOVE_FAILED = "The imported files could not be looked for on this computer."


def remove_title(count: int) -> str:
    return "Remove the imported file?" if count == 1 else "Remove the imported files?"


def remove_lede(count: int) -> str:
    """What removing means, under the title of the dialog that asks."""
    if count == 1:
        return (
            "It is in YNAB now. Removing deletes it from this computer for good: it does not "
            "go to the Trash."
        )
    return (
        "They are in YNAB now. Removing deletes them from this computer for good: they do not "
        "go to the Trash."
    )


def missing_line(names: Sequence[str]) -> str:
    """The files of the import that were not found, so not offered for removal."""
    one = len(names) == 1
    return (
        f"{name_list(names)} {'was' if one else 'were'} not found on this computer, so yul "
        f"could not remove {'it' if one else 'them'}."
    )


def removed_line(removal: Removal) -> str:
    names = name_list([original.path.name for original in removal.removed])
    return f"Removed {names} from this computer."


def not_removed_lines(removal: Removal) -> list[str]:
    return [f"Could not remove {shown(path)}: {why}." for path, why in removal.failed]
