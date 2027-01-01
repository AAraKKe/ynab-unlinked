"""`yul load` with rows dated after today (the `today` fixture is TODAY, 2025-05-15)."""

import datetime as dt
from pathlib import Path

import pytest

from tests.cli.process.builders import ACCOUNT_ID, BUDGET_ID, TODAY, YESTERDAY
from tests.factories import ScheduledTransactionFactory, TransactionFactory
from tests.helpers.types import CliRunner, LoadEntityCallback
from tests.helpers.ynab_api import YnabClientStub, ynab_error
from ynab_unlinked.store import Store

pytestmark = [pytest.mark.version("V4"), pytest.mark.usefixtures("config_file", "today")]

WIDE = {"COLUMNS": "200"}
COFFEE = TransactionFactory(date=YESTERDAY, payee="Coffee Shop", amount=-12.34)
RENT = TransactionFactory(date=dt.date(2025, 5, 19), payee="Rent [flat]", amount=-700.0)
GYM = TransactionFactory(date=dt.date(2025, 5, 20), payee="Gym", amount=-30.0)


def test_rows_after_today_are_shown_scheduled_and_noted(
    yul: CliRunner, load_entity: LoadEntityCallback, ynab: YnabClientStub, store_file: Path
):
    ynab.refuse_future_dates(TODAY.date())
    ynab.answer_scheduled(ScheduledTransactionFactory(date_next=GYM.date, amount=-30_000))
    load_entity(TODAY, [RENT, COFFEE, GYM])

    result = yul("load test", input="y\n", env=WIDE)

    assert result.exit_code == 0, result.output
    assert "schedule for 19 May" in result.output
    assert "already scheduled" in result.output
    assert "To schedule on their date:    1" in result.output
    assert "All done! 1 transaction imported, 1 scheduled." in result.output
    assert ynab.scheduled_payees() == [(RENT.date, "Rent [flat]", -700_000)]
    [entry] = Store(store_file).activity(BUDGET_ID)
    assert entry.message == f"Imported 1 transaction to {ACCOUNT_ID} from  · 1 scheduled"
    assert entry.details["already_scheduled"] == 1


def test_a_file_with_only_rows_after_today_is_still_sent(
    yul: CliRunner, load_entity: LoadEntityCallback, ynab: YnabClientStub
):
    load_entity(TODAY, [RENT])

    result = yul("load --yes test", env=WIDE)

    assert result.exit_code == 0, result.output
    assert "0 transactions imported, 1 scheduled." in result.output
    ynab.api("transactions").create_transaction.assert_not_called()


def test_a_row_that_could_not_be_scheduled_is_named_with_the_reason_ynab_gives(
    yul: CliRunner, load_entity: LoadEntityCallback, ynab: YnabClientStub, store_file: Path
):
    ynab.fail_scheduling(lambda _: ynab_error("payee_name [x] is not valid"))
    load_entity(TODAY, [RENT, COFFEE])

    result = yul("load --yes test", env=WIDE)

    assert result.exit_code == 1
    assert "1 row could not be scheduled:" in result.output
    assert (
        "19/05/2025 Rent [flat] -700.00€: YNAB answered 400: payee_name [x] is not valid"
        in result.output
    )
    assert "All done" not in result.output
    assert "1 transaction imported." in result.output
    [entry] = Store(store_file).activity(BUDGET_ID)
    assert (entry.details["created"], len(entry.details["unscheduled"])) == (1, 1)


def test_a_refused_import_says_why_in_the_words_of_ynab(
    yul: CliRunner, load_entity: LoadEntityCallback, ynab: YnabClientStub
):
    ynab.api("transactions").create_transaction.side_effect = ynab_error("amount [0] is wrong")
    load_entity(TODAY, [COFFEE])

    result = yul("load --yes test", env=WIDE)

    assert result.exit_code == 1
    assert "YNAB answered 400: amount [0] is wrong" in result.output
