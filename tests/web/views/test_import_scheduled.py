"""Import with rows dated after today (`statement_day`): scheduled in YNAB on their date."""

import datetime as dt
from pathlib import Path

import pytest

from tests.factories import ScheduledTransactionFactory
from tests.helpers.statements import bbva_sheet, write_xls
from tests.helpers.web import User
from tests.helpers.ynab_api import FUTURE_DATE, YnabClientStub, ynab_error
from tests.web.views.test_import import (  # noqa: F401 (fixtures)
    BUDGET_ID,
    MAXIMA,
    accounts,
    created,
    drop,
    show_every_row,
    ynab,
)
from ynab_unlinked.config import ImportedFiles, update_config
from ynab_unlinked.web.state import state

pytestmark = [pytest.mark.version("V4"), pytest.mark.usefixtures("accounts")]

PAYMENT = ("05/06/2026", "Card payment", 250.0)
PAYMENT_DAY = dt.date(2026, 6, 5)
GROCERIES = ("30/05/2026", "Groceries", -42.5)
BOOKS = ("08/06/2026", "Books", -15.0)


@pytest.fixture(autouse=True)
def only_dates_up_to_today(ynab: YnabClientStub, statement_day: dt.date) -> None:  # noqa: F811
    ynab.refuse_future_dates(statement_day)


@pytest.fixture
def statement(downloads: Path) -> Path:
    return write_xls(downloads / "card.xlsx", bbva_sheet([PAYMENT, GROCERIES]))


async def review(user: User, *paths: Path) -> None:
    await drop(user, *paths)
    for index in range(1, len(paths) + 1):
        await user.should_see(marker=f"count-{index}", content="new /", retries=30)
    user.find(marker="review").click()
    await user.should_see(marker="review-summary")


async def test_a_row_after_today_is_reviewed_and_scheduled_with_the_rest_imported(
    ynab_api: YnabClientStub, user: User, statement: Path
):
    await drop(user, statement)
    await user.should_see("1 to schedule", marker="schedule-1", retries=30)
    await user.should_see("1 new / 2", marker="count-1")
    await user.should_see("1 to schedule", marker="files-schedule")
    user.find(marker="review").click()

    await user.should_see("schedule for 5 Jun", marker="row-status-1-0")
    await user.should_see("new", marker="row-status-1-1")
    await user.should_see("Dated after today.", marker="legend-schedule")
    await user.should_see("1 to schedule", marker="review-schedule")
    await user.should_see("Import 1 and schedule 1", marker="import")
    user.find(marker="import").click()

    await user.should_see("1 transaction imported, 1 scheduled", marker="done-title", retries=30)
    await user.should_see("1 scheduled", marker="commit-scheduled-1")
    assert [t.payee_name for t in created(ynab_api)[MAXIMA]] == ["Groceries"]
    assert ynab_api.scheduled_payees() == [(PAYMENT_DAY, "Card payment", 250_000)]
    [entry] = state().store.activity(BUDGET_ID, kind="import")
    assert entry.message == "Imported 1 transaction to 💳 Maxima from card.xlsx · 1 scheduled"


async def test_a_row_already_scheduled_is_skipped_and_named(
    ynab_api: YnabClientStub, user: User, statement: Path
):
    ynab_api.answer_scheduled(
        ScheduledTransactionFactory(
            account_id=MAXIMA, date_next=PAYMENT_DAY, amount=250_000, payee_name="Monthly bill"
        )
    )
    await review(user, statement)

    await user.should_see("Hidden: 1 already scheduled", marker="hidden-1")
    show_every_row(user)
    await user.should_see("already scheduled", marker="row-status-1-0", retries=20)
    await user.should_see("Scheduled in YNAB as Monthly bill", marker="row-scheduled-1-0")
    await user.should_see("Import 1 transaction", marker="import")
    user.find(marker="import").click()

    await user.should_see("1 transaction imported", marker="done-title", retries=30)
    await user.should_see("1 was already scheduled and not sent again.", marker="done-summary")
    assert ynab_api.scheduled_payees() == []


async def test_a_row_near_a_scheduled_one_waits_for_the_user(
    ynab_api: YnabClientStub, user: User, statement: Path
):
    ynab_api.answer_scheduled(
        ScheduledTransactionFactory(
            account_id=MAXIMA, date_next=dt.date(2026, 6, 4), amount=250_000, payee_name="Bill"
        )
    )
    await review(user, statement)

    await user.should_see(
        "Same amount as Bill, scheduled for 04/06/2026 in YNAB", marker="row-twin-1-0"
    )
    await user.should_see("Schedule anyway", marker="import-anyway-1-0")
    user.find(marker="import-anyway-1-0").click()

    await user.should_see("schedule for 5 Jun", marker="row-status-1-0", retries=20)


async def test_a_row_that_could_not_be_scheduled_is_told_apart_from_what_was_imported(
    ynab_api: YnabClientStub, user: User, statement: Path
):
    update_config(lambda saved: setattr(saved, "imported_files", ImportedFiles.REMOVE))
    state().reload()
    ynab_api.fail_scheduling(lambda _: ynab_error("no more today"))
    await review(user, statement)
    user.find(marker="import").click()

    await user.should_see("1 transaction imported", marker="done-title", retries=30)
    await user.should_see("1 could not be scheduled, see above.", marker="done-summary")
    await user.should_see(
        "Could not schedule Card payment (250.00€) for 05/06/2026. "
        "YNAB answered 400: no more today",
        marker="commit-unscheduled-1-0",
    )
    await user.should_not_see(marker="done-alert")
    [entry] = state().store.activity(BUDGET_ID, kind="import")
    assert [row["payee"] for row in entry.details["unscheduled"]] == ["Card payment"]
    # Its row is not in YNAB: the file is still needed
    await user.should_not_see(marker="removal-done")
    assert statement.exists()


async def test_two_files_with_the_same_row_schedule_it_once_and_report_its_failure_once(
    ynab_api: YnabClientStub, user: User, statement: Path, tmp_path: Path
):
    later = write_xls(tmp_path / "later.xlsx", bbva_sheet([PAYMENT, BOOKS]))
    ynab_api.fail_scheduling(
        lambda payee: ynab_error("no more today") if payee == "Card payment" else None
    )
    await review(user, statement, later)
    await user.should_see("2 to schedule", marker="review-schedule")
    user.find(marker="import").click()

    await user.should_see("1 transaction imported, 1 scheduled", marker="done-title", retries=30)
    await user.should_see(
        "1 could not be scheduled, see above. 0 were already there and were skipped.",
        marker="done-summary",
    )
    assert [payee for _, payee, _ in ynab_api.scheduled_payees()] == ["Card payment", "Books"]


async def test_a_refused_file_says_why_in_the_words_of_ynab_and_is_no_success(
    ynab_api: YnabClientStub, user: User, statement: Path
):
    ynab_api.api("transactions").create_transaction.side_effect = ynab_error(FUTURE_DATE)
    await review(user, statement)
    user.find(marker="import").click()

    await user.should_see(f"YNAB answered 400: {FUTURE_DATE}", marker="commit-error-1", retries=30)
    await user.should_see(marker="done-alert")
    assert ynab_api.scheduled_payees() == []
