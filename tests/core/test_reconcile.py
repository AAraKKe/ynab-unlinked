import datetime as dt
import uuid
from pathlib import Path

import pytest
from pytest_mock import MockerFixture
from ynab import Account, TransactionClearedStatus, TransactionDetail

from tests.core.conftest import BUDGET_ID
from tests.factories import AccountFactory, TransactionDetailFactory
from tests.helpers.ynab_api import YnabClientStub
from ynab_unlinked.core.progress import Progress
from ynab_unlinked.core.reconcile import (
    reconcile,
    reconciliation_overview,
)
from ynab_unlinked.store import Store, StoreError
from ynab_unlinked.ynab_api import FULL_SYNC_SINCE, Client

CHECKING_ID = uuid.UUID(int=10)
SAVINGS_ID = uuid.UUID(int=11)
OLD_CARD_ID = uuid.UUID(int=12)

CHECKING = AccountFactory(id=CHECKING_ID, name="Checking")
SAVINGS = AccountFactory(id=SAVINGS_ID, name="Savings")
OLD_CARD = AccountFactory(id=OLD_CARD_ID, name="Old card", closed=True)

RECONCILED = TransactionClearedStatus.RECONCILED
UNCLEARED = TransactionClearedStatus.UNCLEARED


def ynab_holds(
    ynab_api: YnabClientStub, transactions: list[TransactionDetail], accounts: list[Account]
) -> None:
    ynab_api.api("transactions").get_transactions.return_value.data.transactions = transactions
    ynab_api.api("accounts").get_accounts.return_value.data.accounts = accounts


def on(account_id: uuid.UUID, id: str, day: int, **kwargs) -> TransactionDetail:
    return TransactionDetailFactory(
        id=id, account_id=account_id, var_date=dt.date(2025, 5, day), **kwargs
    )


@pytest.mark.parametrize(
    ("transactions", "accounts", "expected"),
    [
        pytest.param(
            [on(SAVINGS_ID, "s1", 3), on(CHECKING_ID, "c1", 1), on(CHECKING_ID, "c2", 9)],
            [CHECKING, SAVINGS],
            [("Checking", ["c2", "c1"]), ("Savings", ["s1"])],
            id="accounts-in-ynab-order-transactions-newest-first",
        ),
        pytest.param(
            [
                on(CHECKING_ID, "c1", 1, cleared=RECONCILED),
                on(CHECKING_ID, "c2", 2, deleted=True),
                on(CHECKING_ID, "c3", 3, cleared=UNCLEARED),
            ],
            [CHECKING],
            [("Checking", ["c3"])],
            id="reconciled-and-deleted-transactions-are-left-out",
        ),
        pytest.param(
            [on(CHECKING_ID, "c1", 1)],
            [CHECKING, SAVINGS],
            [("Checking", ["c1"])],
            id="an-account-with-nothing-to-reconcile-is-omitted",
        ),
        pytest.param(
            [on(OLD_CARD_ID, "o1", 1), on(CHECKING_ID, "c1", 1)],
            [OLD_CARD, CHECKING],
            [("Checking", ["c1"])],
            id="a-closed-account-is-omitted",
        ),
        pytest.param(
            [on(CHECKING_ID, "c1", 1, cleared=RECONCILED)],
            [CHECKING],
            [],
            id="everything-reconciled",
        ),
    ],
)
def test_reconciliation_overview_groups_what_is_left_per_account(
    client: Client,
    ynab_api: YnabClientStub,
    transactions: list[TransactionDetail],
    accounts: list[Account],
    expected: list[tuple[str, list[str]]],
):
    ynab_holds(ynab_api, transactions, accounts)

    overview = reconciliation_overview(client, BUDGET_ID)

    assert [
        (group.account.name, [t.id for t in group.transactions]) for group in overview
    ] == expected


def test_reconciliation_overview_asks_ynab_for_every_transaction(
    client: Client, ynab_api: YnabClientStub
):
    ynab_holds(ynab_api, [], [CHECKING])

    reconciliation_overview(client, BUDGET_ID)

    # Without a since_date YNAB only answers about one year
    call = ynab_api.api("transactions").get_transactions.call_args
    assert call.kwargs == {"plan_id": BUDGET_ID, "since_date": FULL_SYNC_SINCE}


def test_reconcile_patches_every_transaction_as_reconciled(
    client: Client, ynab_api: YnabClientStub
):
    transactions = [
        on(CHECKING_ID, "c1", 20),
        on(SAVINGS_ID, "s1", 2, cleared=UNCLEARED),
    ]

    reconcile(client, BUDGET_ID, [t.id for t in transactions], store=None)

    call = ynab_api.api("transactions").update_transactions.call_args
    assert call.kwargs["plan_id"] == BUDGET_ID
    assert [(t.id, t.account_id, t.cleared) for t in call.kwargs["data"].transactions] == [
        ("c1", None, RECONCILED),
        ("s1", None, RECONCILED),
    ]
    # The caller still holds the transactions as YNAB returned them
    assert transactions[1].cleared is UNCLEARED


def test_reconcile_with_nothing_selected_never_reaches_ynab(
    client: Client, ynab_api: YnabClientStub
):
    reconcile(client, BUDGET_ID, [], store=None)

    ynab_api.api("transactions").update_transactions.assert_not_called()


def test_reconcile_keeps_what_ynab_answered_in_the_budget_copy(
    client: Client, ynab_api: YnabClientStub, tmp_path: Path
):
    zero_split = on(CHECKING_ID, "vest", 1, amount=0)
    store = Store(tmp_path / "store.sqlite")
    store.save_transactions(BUDGET_ID, [zero_split, on(CHECKING_ID, "other", 2)])
    ynab_api.update_silently([zero_split])

    reconcile(client, BUDGET_ID, ["vest"], store=store)

    assert [t.id for t in store.unreconciled(BUDGET_ID)] == ["other"]


def test_a_budget_copy_that_cannot_be_written_does_not_fail_the_reconcile(
    client: Client, ynab_api: YnabClientStub, tmp_path: Path, mocker: MockerFixture
):
    ynab_api.update_silently([on(CHECKING_ID, "c1", 1)])
    mocker.patch.object(Store, "save_transactions", side_effect=StoreError("disk full"))
    progress = mocker.Mock(spec=Progress)

    reconcile(client, BUDGET_ID, ["c1"], Store(tmp_path / "store.sqlite"), progress)

    ynab_api.api("transactions").update_transactions.assert_called_once()
    assert "disk full" in progress.warn.call_args.args[0]
