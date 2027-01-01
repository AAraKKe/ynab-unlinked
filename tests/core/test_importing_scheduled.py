"""Rows of a statement dated after today: YNAB refuses them as transactions, so they are
scheduled, and told from the ones it has by account, date and amount (no import id)."""

import datetime as dt
import uuid
from pathlib import Path

import pytest
from freezegun import freeze_time
from urllib3.exceptions import ConnectTimeoutError
from ynab import TransactionClearedStatus

from tests.core.conftest import BUDGET_ID
from tests.factories import (
    ScheduledTransactionFactory,
    TransactionDetailFactory,
    TransactionFactory,
)
from tests.helpers.ynab_api import YnabClientStub, ynab_error
from ynab_unlinked.core.importing import (
    ImportPlan,
    ImportResult,
    RowStatus,
    build_import_plan,
    commit_import_plan,
    import_entry,
)
from ynab_unlinked.models import Transaction
from ynab_unlinked.ynab_api import Client

pytestmark = pytest.mark.usefixtures("today")  # 2025-05-15

ACCOUNT_ID = str(uuid.UUID(int=10))
OTHER_ACCOUNT = uuid.UUID(int=99)
TODAY = dt.date(2025, 5, 15)
COFFEE = TransactionFactory(date=TODAY, payee="Coffee Shop", amount=-2.5)
RENT = TransactionFactory(date=dt.date(2025, 5, 19), payee="Rent", amount=-700.0)
GYM = TransactionFactory(date=dt.date(2025, 5, 20), payee="Gym", amount=-30.0)

NEW, SCHEDULE, SCHEDULED, MAYBE = (
    RowStatus.NEW,
    RowStatus.SCHEDULE,
    RowStatus.SCHEDULED,
    RowStatus.MAYBE_IN_YNAB,
)


@pytest.fixture(autouse=True)
def ynab(ynab_api: YnabClientStub) -> YnabClientStub:
    """YNAB with an empty account, which refuses a request with a date after today."""
    ynab_api.api("transactions").get_transactions_by_account.return_value.data.transactions = []
    ynab_api.refuse_future_dates(TODAY)
    return ynab_api


def plan_for(client: Client, *transactions: Transaction) -> ImportPlan:
    return build_import_plan(
        client, BUDGET_ID, ACCOUNT_ID, "test", Path("export.xlsx"), list(transactions)
    )


def commit(client: Client, plan: ImportPlan, *earlier: ImportPlan) -> ImportResult:
    return commit_import_plan(
        client, BUDGET_ID, plan, TransactionClearedStatus.CLEARED, earlier=earlier
    )


def statuses(plan: ImportPlan) -> list[RowStatus]:
    return [row.status for row in plan.rows]


def payees_created(ynab: YnabClientStub) -> list[str]:
    calls = ynab.api("transactions").create_transaction.call_args_list
    return [t.payee_name for call in calls for t in call.kwargs["data"].transactions]


def test_a_row_after_today_is_scheduled_and_the_others_are_created(
    client: Client, ynab: YnabClientStub
):
    plan = plan_for(client, RENT, COFFEE)

    result = commit(client, plan)

    assert statuses(plan) == [SCHEDULE, NEW]
    assert payees_created(ynab) == ["Coffee Shop"]
    assert ynab.scheduled_payees() == [(RENT.date, "Rent", -700_000)]
    assert (result.created, result.scheduled) == (1, (plan.rows[0],))
    [call] = ynab.api("scheduled").create_scheduled_transaction.call_args_list
    sent = call.kwargs["data"].scheduled_transaction
    assert (str(sent.account_id), sent.frequency) == (ACCOUNT_ID, "never")


def scheduled(date: dt.date = RENT.date, amount: int = -700_000, **fields):
    return ScheduledTransactionFactory(date_next=date, amount=amount, **fields)


@pytest.mark.parametrize(
    ("row", "waiting", "expected"),
    [
        pytest.param(RENT, scheduled(), SCHEDULED, id="same-day-and-amount"),
        pytest.param(RENT, scheduled(frequency="monthly"), SCHEDULED, id="recurring-next-date"),
        pytest.param(RENT, scheduled(amount=-700_010), SCHEDULE, id="another-amount"),
        pytest.param(RENT, scheduled(account_id=OTHER_ACCOUNT), SCHEDULE, id="another-account"),
        pytest.param(RENT, scheduled(dt.date(2025, 5, 20)), MAYBE, id="a-day-off-is-asked-about"),
        pytest.param(RENT, scheduled(dt.date(2025, 5, 30)), SCHEDULE, id="too-far-to-be-the-same"),
        pytest.param(
            RENT,
            scheduled(dt.date(2025, 5, 16), frequency="daily"),
            MAYBE,
            id="maybe-a-later-time-of-a-recurring-one",
        ),
        # YNAB lists a transfer once, from the account the money leaves
        pytest.param(
            TransactionFactory(date=RENT.date, payee="Card payment", amount=700.0),
            scheduled(account_id=OTHER_ACCOUNT, transfer_account_id=uuid.UUID(int=10)),
            SCHEDULED,
            id="transfer-into-the-account",
        ),
        pytest.param(
            RENT,
            scheduled(account_id=OTHER_ACCOUNT, transfer_account_id=uuid.UUID(int=10)),
            SCHEDULE,
            id="transfer-the-other-way",
        ),
        # YNAB enters one when the budget is opened, and matches no import with it before
        pytest.param(
            COFFEE, scheduled(TODAY, -2_500), SCHEDULED, id="due-today-and-not-entered-yet"
        ),
        pytest.param(
            COFFEE,
            scheduled(dt.date(2025, 5, 17), -2_500),
            MAYBE,
            id="charged-before-the-day-it-was-scheduled-for",
        ),
        # Last week's row of a weekly payment is always near the next one
        pytest.param(
            COFFEE,
            scheduled(dt.date(2025, 5, 22), -2_500, frequency="weekly"),
            NEW,
            id="past-row-near-a-recurring-one",
        ),
    ],
)
def test_a_row_is_told_from_the_scheduled_transactions_of_ynab(
    client: Client, ynab: YnabClientStub, row: Transaction, waiting, expected: RowStatus
):
    ynab.answer_scheduled(waiting)

    assert statuses(plan_for(client, row)) == [expected]


def test_of_two_equal_rows_one_scheduled_transaction_is_only_the_first(
    client: Client, ynab: YnabClientStub
):
    ynab.answer_scheduled(scheduled())

    plan = plan_for(client, RENT, RENT)
    commit(client, plan)

    assert statuses(plan) == [SCHEDULED, SCHEDULE]
    assert len(ynab.scheduled_payees()) == 1


def test_a_scheduled_transaction_that_is_a_row_is_not_near_another_one(
    client: Client, ynab: YnabClientStub
):
    ynab.answer_scheduled(scheduled())
    day_after = TransactionFactory(date=dt.date(2025, 5, 20), payee="Rent", amount=-700.0)

    assert statuses(plan_for(client, day_after, RENT)) == [SCHEDULE, SCHEDULED]


def test_a_row_scheduled_once_is_recognised_until_ynab_enters_it_and_matched_by_it_after(
    client: Client, ynab: YnabClientStub
):
    commit(client, plan_for(client, RENT))
    [(date, _, amount)] = ynab.scheduled_payees()
    ynab.answer_scheduled(scheduled(date, amount))

    # Imported again before its date, and on it while YNAB has not entered it
    assert statuses(plan_for(client, RENT)) == [SCHEDULED]
    with freeze_time(RENT.date):
        assert statuses(plan_for(client, RENT)) == [SCHEDULED]

        # Entered, it is a transaction without import id: the row is sent and YNAB matches it
        ynab.answer_scheduled()
        ynab.api("transactions").get_transactions_by_account.return_value.data.transactions = [
            TransactionDetailFactory(var_date=date, amount=amount)
        ]
        ynab.refuse_future_dates(RENT.date)
        plan = plan_for(client, RENT)
        commit(client, plan)

    assert statuses(plan) == [NEW]
    assert payees_created(ynab) == ["Rent"]
    assert len(ynab.scheduled_payees()) == 1


def test_a_review_left_open_past_midnight_creates_the_row_that_is_of_today_by_then(
    client: Client, ynab: YnabClientStub
):
    plan = plan_for(client, RENT, GYM)

    ynab.refuse_future_dates(RENT.date)
    with freeze_time(RENT.date):
        result = commit(client, plan)

    assert payees_created(ynab) == ["Rent"]
    assert [payee for _, payee, _ in ynab.scheduled_payees()] == ["Gym"]
    assert (result.created, len(result.scheduled)) == (1, 1)


def test_a_row_two_files_share_is_scheduled_once(client: Client, ynab: YnabClientStub):
    first, second = plan_for(client, RENT), plan_for(client, RENT, GYM)

    commit(client, first)
    result = commit(client, second, first)

    assert [payee for _, payee, _ in ynab.scheduled_payees()] == ["Rent", "Gym"]
    assert [row.transaction.payee for row in result.repeated] == ["Rent"]


def test_a_row_near_a_scheduled_one_is_scheduled_only_when_the_user_says_so(
    client: Client, ynab: YnabClientStub
):
    ynab.answer_scheduled(scheduled(dt.date(2025, 5, 20)))
    plan = plan_for(client, RENT)

    commit(client, plan)
    assert ynab.scheduled_payees() == []

    commit(client, plan.send_anyway({plan.rows[0].import_id}))
    assert ynab.scheduled_payees() == [(RENT.date, "Rent", -700_000)]


def test_a_row_ynab_refuses_to_schedule_does_not_stop_the_others(
    client: Client, ynab: YnabClientStub
):
    refusal = ynab_error("date is wrong")
    ynab.fail_scheduling(lambda payee: refusal if payee == "Rent" else None)
    plan = plan_for(client, COFFEE, RENT, GYM)

    result = commit(client, plan)

    assert result.created == 1
    assert [row.transaction.payee for row in result.scheduled] == ["Gym"]
    [failed] = result.unscheduled
    assert (failed.row.transaction.payee, failed.error) == ("Rent", refusal)
    message, details = import_entry("test", "export.xlsx", "Checking", plan, result)
    assert message == (
        "Imported 1 transaction to Checking from export.xlsx · 1 scheduled"
        " · 1 could not be scheduled"
    )
    assert [row["payee"] for row in details["scheduled"]] == ["Gym"]
    assert details["unscheduled"] == [
        {
            "import_id": "YNAB:-700000:2025-05-19:1",
            "date": "2025-05-19",
            "amount": -700_000,
            "payee": "Rent",
        }
    ]


def test_without_an_answer_the_rest_of_the_rows_are_not_tried(client: Client, ynab: YnabClientStub):
    ynab.fail_scheduling(lambda _: ConnectTimeoutError())

    result = commit(client, plan_for(client, COFFEE, RENT, GYM))

    assert result.created == 1
    assert [failed.row.transaction.payee for failed in result.unscheduled] == ["Rent", "Gym"]
    assert ynab.api("scheduled").create_scheduled_transaction.call_count == 1


def test_nothing_is_scheduled_when_the_transactions_could_not_be_created(
    client: Client, ynab: YnabClientStub
):
    failure = ynab_error("no", status=500)
    ynab.api("transactions").create_transaction.side_effect = failure

    with pytest.raises(type(failure)):
        commit(client, plan_for(client, COFFEE, RENT))

    assert ynab.scheduled_payees() == []
