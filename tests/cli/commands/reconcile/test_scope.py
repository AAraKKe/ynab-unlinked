from __future__ import annotations

import datetime as dt

import pytest
from ynab import TransactionDetail

from tests.factories import AccountFactory, TransactionDetailFactory
from tests.helpers.types import CliRunner
from tests.helpers.ynab_api import YnabClientStub
from ynab_unlinked.config import LatestConfig
from ynab_unlinked.ynab_api import FULL_SYNC_SINCE

from .harness import CHECKING_ID, RECONCILED, TuiStub, given_ynab_data

pytestmark = pytest.mark.version("V4")

CHECKING = AccountFactory(id=CHECKING_ID, name="Checking")


@pytest.mark.parametrize(
    "transactions",
    [
        pytest.param([], id="ynab-returned-no-transactions"),
        pytest.param(
            [TransactionDetailFactory(id="t1", account_id=CHECKING_ID, cleared=RECONCILED)],
            id="every-transaction-is-already-reconciled",
        ),
    ],
)
def test_reconcile_stops_when_there_is_nothing_left_to_reconcile(
    transactions: list[TransactionDetail],
    yul: CliRunner,
    ynab: YnabClientStub,
    stored_config: LatestConfig,
    tui: TuiStub,
):
    given_ynab_data(ynab, transactions, [CHECKING])

    result = yul("reconcile")

    assert result.exit_code == 0, result.output
    assert "already reconciled" in result.output
    tui.app_class.assert_not_called()
    ynab.transactions().update_transactions.assert_not_called()


def test_reconcile_lists_transactions_older_than_the_last_reconciliation_an_older_yul_saved(
    yul: CliRunner, ynab: YnabClientStub, stored_config: LatestConfig, tui: TuiStub
):
    stored_config.last_reconciliation_date = dt.date(2025, 5, 10)
    stored_config.save()
    given_ynab_data(
        ynab,
        [TransactionDetailFactory(id="t1", account_id=CHECKING_ID, var_date=dt.date(2024, 1, 2))],
        [CHECKING],
    )

    result = yul("reconcile")

    assert result.exit_code == 0, result.output
    assert ynab.transactions().get_transactions.call_args.kwargs["since_date"] == FULL_SYNC_SINCE
    assert [child.transaction.id for choice in tui.choices for child in choice.choices] == ["t1"]


@pytest.mark.parametrize(
    ("command", "warned"),
    [
        pytest.param("reconcile", False, id="plain"),
        pytest.param("reconcile --all", True, id="all"),
        pytest.param("reconcile -b 0", True, id="a-zero-buffer"),
    ],
)
def test_the_options_that_set_how_far_back_to_look_still_work_and_say_they_do_nothing(
    command: str,
    warned: bool,
    yul: CliRunner,
    ynab: YnabClientStub,
    stored_config: LatestConfig,
    tui: TuiStub,
):
    given_ynab_data(ynab, [], [CHECKING])

    result = yul(command)

    assert result.exit_code == 0, result.output
    assert ("do nothing anymore" in result.output) is warned
    assert ynab.transactions().get_transactions.call_args.kwargs["since_date"] == FULL_SYNC_SINCE
