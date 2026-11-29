import datetime as dt
import threading
import uuid
from collections.abc import Callable
from pathlib import Path

import pytest
from nicegui import ui
from nicegui.testing.user import User
from pytest_mock import MockerFixture

from tests.factories import (
    AccountFactory,
    PlanDetailFactory,
    PlanSummaryFactory,
    StoredAccountFactory,
    TransactionDetailFactory,
)
from tests.helpers.config import ConfigFiles
from tests.helpers.store import upsert
from tests.helpers.web import eventually
from tests.helpers.ynab_api import YnabClientStub
from tests.web.test_theme import palette_classes
from ynab_unlinked.__about__ import __version__
from ynab_unlinked.buckets import Bucket
from ynab_unlinked.config import (
    ClearedStatus,
    DebtMapping,
    ImportedFiles,
    LatestConfig,
    TrackedAccount,
)
from ynab_unlinked.core.update import UpdateError
from ynab_unlinked.keychain import mask_token
from ynab_unlinked.store import ExcludedRow, Store
from ynab_unlinked.web import shell, theme
from ynab_unlinked.web import update as web_update
from ynab_unlinked.web.state import AppState, state
from ynab_unlinked.web.update import updates
from ynab_unlinked.web.views.settings import tab_from_slug
from ynab_unlinked.web.wording import SAVE_FAILED

pytestmark = pytest.mark.version("V4")


CHECKING_ID = str(uuid.UUID(int=10))
CARD_ID = str(uuid.UUID(int=20))
SAVINGS_ID = str(uuid.UUID(int=40))


@pytest.fixture
def tracked(config_v4: LatestConfig, ynab_api: YnabClientStub) -> LatestConfig:
    """Three open accounts with one debt. Request it before `user`, which reads the config."""
    ynab_api.api("accounts").get_accounts.return_value.data.accounts = [
        AccountFactory(id=uuid.UUID(int=10), name="💶 Checking", type="checking"),
        AccountFactory(id=uuid.UUID(int=40), name="💰 Savings", type="savings"),
        AccountFactory(id=uuid.UUID(int=20), name="💳 Oro", type="creditCard"),
    ]
    config_v4.accounts = [
        TrackedAccount(id=CHECKING_ID, name="💶 Checking", type="checking", bucket=Bucket.CASH),
    ]
    config_v4.save()
    return config_v4


async def _open_tab(user: User, tab: str) -> None:
    await user.open("/settings")
    user.find(marker=f"tab-{tab}").click()


async def test_net_worth_saves_the_adjustment_memo_and_a_debt_mapping(
    tracked: LatestConfig, user: User
):
    await _open_tab(user, "net-worth")
    await user.should_see(marker=f"mapping-{CARD_ID}", retries=20)
    await user.should_see("not netted")

    add = user.find(marker=f"map-{CARD_ID}").elements.pop()
    assert isinstance(add, ui.select)
    assert set(add.options) == {CHECKING_ID, SAVINGS_ID}
    add.set_value(CHECKING_ID)
    await user.should_not_see("not netted")
    user.find(marker="memo").clear().type("Adjusted by hand")
    cleared = user.find(marker="cleared").elements.pop()
    assert isinstance(cleared, ui.select)
    cleared.set_value("reconciled")
    user.find(marker="save-networth").click()

    await user.should_see("Net worth settings saved")
    saved = LatestConfig.load()
    assert saved.adjustments.memo == "Adjusted by hand"
    assert saved.adjustments.cleared is ClearedStatus.RECONCILED
    assert [(m.debt_account_id, m.mapped_to) for m in saved.debt_mappings] == [
        (CARD_ID, [CHECKING_ID])
    ]


async def test_net_worth_keeps_the_mappings_of_debts_it_does_not_list(
    tracked: LatestConfig, user: User
):
    tracked.accounts.append(
        TrackedAccount(
            id=CARD_ID, name="💳 Oro", type="creditCard", bucket=Bucket.DEBT, counted=False
        )
    )
    tracked.debt_mappings = [DebtMapping(debt_account_id=CARD_ID, mapped_to=[CHECKING_ID])]
    tracked.save()
    state().reload()
    await _open_tab(user, "net-worth")
    await user.should_see("Count a credit card or a loan in Accounts to map it here.", retries=20)

    user.find(marker="save-networth").click()

    await user.should_see("Net worth settings saved")
    assert LatestConfig.load().debt_mappings == tracked.debt_mappings


async def test_an_empty_adjustment_payee_is_not_saved(tracked: LatestConfig, user: User):
    await _open_tab(user, "net-worth")
    await user.should_see(marker="payee", retries=20)

    user.find(marker="payee").clear()
    user.find(marker="save-networth").click()

    await user.should_see("The adjustment payee cannot be empty")
    assert LatestConfig.load().adjustments.payee == "Balance Adjustment"


@pytest.mark.parametrize(
    ("query", "shown", "hidden"),
    [
        ("?tab=net-worth", "memo", "token-value"),
        ("?tab=nonsense", "token-value", "memo"),
    ],
    ids=["named-tab", "unknown-tab-falls-back-to-connection"],
)
async def test_a_deep_link_opens_the_tab_it_names(
    tracked: LatestConfig, user: User, query: str, shown: str, hidden: str
):
    await user.open(f"/settings{query}")

    await user.should_see(marker=shown, retries=20)
    await user.should_not_see(marker=hidden)


async def test_the_token_is_masked_until_revealed(user: User, config_v4: LatestConfig):
    await user.open("/settings")
    await user.should_see(mask_token("my-api-key"))
    await user.should_not_see("my-api-key")

    user.find(marker="reveal-token").click()

    await user.should_see("my-api-key")


@pytest.mark.parametrize(
    ("budget_id", "saved_token", "message"),
    [
        (uuid.UUID(int=1), "a-new-token", "Token updated"),
        (uuid.UUID(int=99), "my-api-key", "This token cannot see the budget"),
    ],
    ids=["same-budget", "other-account"],
)
async def test_a_new_token_is_saved_only_if_it_sees_the_budget(
    user: User,
    config_v4: LatestConfig,
    ynab_api: YnabClientStub,
    budget_id: uuid.UUID,
    saved_token: str,
    message: str,
):
    ynab_api.api("budget").get_plans.return_value.data.plans = [PlanSummaryFactory(id=budget_id)]
    await user.open("/settings")

    user.find(marker="change-token").click()
    user.find(marker="new-token").type("a-new-token")
    user.find(marker="save-token").click()

    await user.should_see(message, retries=20)
    assert LatestConfig.load().api_key == saved_token


@pytest.fixture
def budget_settings(tracked: LatestConfig) -> LatestConfig:
    """Every setting a budget switch decides on. Request it before `user`."""
    tracked.debt_mappings = [DebtMapping(debt_account_id=CARD_ID, mapped_to=[CHECKING_ID])]
    tracked.last_reconciliation_date = dt.date(2025, 5, 10)
    tracked.adjustments.memo = "Adjusted by hand"
    tracked.save()
    return tracked


async def test_switching_budget_clears_what_belonged_to_the_old_one(
    budget_settings: LatestConfig, user: User, ynab_api: YnabClientStub
):
    mapped = budget_settings
    other = uuid.UUID(int=77)
    budget_api = ynab_api.api("budget")
    budget_api.get_plans.return_value.data.plans = [
        PlanSummaryFactory(id=uuid.UUID(mapped.budget.id), name="My Budget"),
        PlanSummaryFactory(id=other, name="Other Budget"),
    ]
    budget_api.get_plan_by_id.return_value.data.plan = PlanDetailFactory(
        id=other, name="Other Budget"
    )
    await user.open("/settings")

    user.find(marker="change-budget").click()
    await user.should_see(marker=f"budget-{other}", retries=20)
    user.find(marker=f"budget-{other}").click()
    await user.should_see("Switch to Other Budget?", retries=20)
    user.find(marker="confirm-action").click()

    await user.should_see("Budget switched to Other Budget", retries=20)
    saved = LatestConfig.load()
    assert saved.budget.id == str(other)
    assert (saved.loaders, saved.accounts, saved.debt_mappings) == ({}, [], [])
    assert saved.last_reconciliation_date is None
    assert saved.api_key == mapped.api_key
    assert saved.adjustments == mapped.adjustments
    budget_api.get_plan_by_id.assert_called_once_with(plan_id=str(other))


async def test_picking_the_current_budget_changes_nothing(
    mapped: LatestConfig, user: User, ynab_api: YnabClientStub
):
    current = uuid.UUID(mapped.budget.id)
    ynab_api.api("budget").get_plans.return_value.data.plans = [
        PlanSummaryFactory(id=current, name="My Budget")
    ]
    await user.open("/settings")

    user.find(marker="change-budget").click()
    await user.should_see(marker=f"budget-{current}", retries=20)
    user.find(marker=f"budget-{current}").click()

    await user.should_not_see("Switch to My Budget?", retries=20)
    assert LatestConfig.load() == mapped
    ynab_api.api("budget").get_plan_by_id.assert_not_called()


async def test_the_data_tab_says_where_the_token_is_in_plain_words(
    user: User, config_v4: LatestConfig
):
    await _open_tab(user, "data-privacy")
    await user.should_see(marker="token-location", retries=20)

    [label] = user.find(marker="token-location").elements
    assert isinstance(label, ui.label)
    assert label.text == "In the settings file, since no keychain was found on this computer."


async def _status_line(user: User) -> str:
    await user.should_see(marker="update-status")
    [label] = user.find(marker="update-status").elements
    assert isinstance(label, ui.label)
    return label.text


async def test_turning_the_look_for_new_versions_off_is_saved_and_stops_it(
    user: User, config_v4: LatestConfig
):
    await _open_tab(user, "data-privacy")
    await user.should_see(marker="check-updates")
    await eventually(lambda: updates().latest is not None)

    user.find(marker="check-updates").click()

    await user.should_see("yul no longer looks for new versions")
    assert not LatestConfig.load().check_for_updates
    # Even a day later: nothing asks PyPI again
    assert not updates().due(dt.datetime.now(dt.UTC) + dt.timedelta(days=2))


async def test_what_becomes_of_imported_files_is_picked_and_saved(
    user: User, config_v4: LatestConfig
):
    await _open_tab(user, "data-privacy")
    await user.should_see(marker="imported-files-ask")
    assert "on" in user.find(marker="imported-files-ask").elements.pop().classes

    user.find(marker="imported-files-remove").click()

    await user.should_see("yul removes imported files from now on", retries=20)
    assert LatestConfig.load().imported_files is ImportedFiles.REMOVE

    user.find(marker="imported-files-keep").click()

    await user.should_see("yul keeps imported files and no longer asks", retries=20)
    assert LatestConfig.load().imported_files is ImportedFiles.KEEP


@pytest.mark.parametrize(
    ("latest", "line", "offered"),
    [
        ("99.0.0", f"yul 99.0.0 is out. You have {__version__}.", True),
        (__version__, f"yul {__version__} is the latest version.", False),
    ],
    ids=["newer", "latest"],
)
async def test_check_now_says_what_pypi_has_and_offers_a_newer_yul(
    user: User,
    config_v4: LatestConfig,
    mocker: MockerFixture,
    latest: str,
    line: str,
    offered: bool,
):
    await _open_tab(user, "data-privacy")
    await eventually(lambda: updates().latest is not None)
    await user.should_see(marker="check-now")
    asked = mocker.patch.object(web_update, "latest_version", return_value=latest)

    user.find(marker="check-now").click()

    await eventually(lambda: asked.called)
    await user.should_see(line)
    if offered:
        await user.should_see(marker="settings-update")
    else:
        await user.should_not_see(marker="settings-update")


async def test_check_now_says_when_pypi_cannot_be_reached(
    user: User, config_v4: LatestConfig, mocker: MockerFixture
):
    await _open_tab(user, "data-privacy")
    await eventually(lambda: updates().latest is not None)
    await user.should_see(marker="check-now")
    mocker.patch.object(web_update, "latest_version", side_effect=UpdateError("offline"))

    user.find(marker="check-now").click()

    await user.should_see("pypi.org could not be reached.")


async def test_resync_rebuilds_the_budget_copy_and_keeps_the_activity(
    user: User, config_v4: LatestConfig, ynab_api: YnabClientStub, store_file: Path
):
    response = ynab_api.api("transactions").get_transactions.return_value
    response.data.transactions = [TransactionDetailFactory(id="t1")]
    response.data.server_knowledge = 7
    ynab_api.api("accounts").get_accounts.return_value.data.accounts = []
    store = Store(store_file)
    store.log(config_v4.budget.id, "import", "Imported 3 transactions")
    await _open_tab(user, "data-privacy")
    await user.should_see(marker="resync", retries=20)

    user.find(marker="resync").click()

    await user.should_see("1 transaction loaded from YNAB", retries=20)
    assert [t.id for t in store.transactions(config_v4.budget.id)] == ["t1"]
    assert "Imported 3 transactions" in [a.message for a in store.activity(config_v4.budget.id)]


def left_out(account_id: str, payee: str, day: int, amount: int = -18_380) -> ExcludedRow:
    return ExcludedRow(
        account_id=account_id,
        import_id=f"YNAB:{amount}:2025-05-{day:02d}:1",
        date=dt.date(2025, 5, day),
        amount=amount,
        payee=payee,
    )


async def test_the_data_tab_lists_the_rows_left_out_and_includes_one_again(
    config_v4: LatestConfig, store_file: Path, user: User
):
    store = Store(store_file)
    upsert(
        store, config_v4.budget.id, accounts=[StoredAccountFactory(id=CARD_ID, name="💳 Maxima")]
    )
    store.exclude(config_v4.budget.id, left_out(CARD_ID, "Maya mobile ltd", 12))
    store.exclude(config_v4.budget.id, left_out(CARD_ID, "Glovo", 2))
    await _open_tab(user, "data-privacy")

    await user.should_see(marker="left-out-0", retries=20)
    await user.should_see("Maya mobile ltd")
    await user.should_see("💳 Maxima")
    user.find(marker="include-again-0").click()

    await user.should_see("Maya mobile ltd included in imports again", retries=20)
    assert [row.payee for row in store.excluded(config_v4.budget.id)] == ["Glovo"]
    [entry] = store.activity(config_v4.budget.id, kind="include")
    assert entry.message.startswith("Included Maya mobile ltd")


async def test_the_rows_left_out_show_money_in_with_a_plus_in_the_good_tone(
    config_v4: LatestConfig, store_file: Path, user: User
):
    store = Store(store_file)
    upsert(
        store, config_v4.budget.id, accounts=[StoredAccountFactory(id=CARD_ID, name="💳 Maxima")]
    )
    store.exclude(config_v4.budget.id, left_out(CARD_ID, "Zara refund", 12, amount=39_950))
    store.exclude(config_v4.budget.id, left_out(CARD_ID, "Glovo", 2))
    await _open_tab(user, "data-privacy")

    await user.should_see("+39.95€", marker="left-out-amount-0", retries=20)
    await user.should_see("-18.38€", marker="left-out-amount-1")
    assert "in" in user.find(marker="left-out-amount-0").elements.pop().classes
    assert "in" not in user.find(marker="left-out-amount-1").elements.pop().classes


async def test_the_data_tab_says_when_no_row_is_left_out(user: User, config_v4: LatestConfig):
    await _open_tab(user, "data-privacy")

    await user.should_see(marker="left-out-empty", retries=20)


async def test_reset_all_data_deletes_everything_and_starts_onboarding(
    user: User, config_v4: LatestConfig, config_files: ConfigFiles, store_file: Path
):
    Store(store_file).exclude(config_v4.budget.id, left_out(CARD_ID, "Maya mobile ltd", 12))
    await _open_tab(user, "data-privacy")
    await user.should_see(str(store_file), retries=20)

    user.find(marker="reset-data").click()
    await user.should_see("Reset all data?", retries=20)
    user.find(marker="confirm-action").click()

    await user.should_see("Connect to YNAB", retries=20)
    assert not config_files.v2.exists()
    assert not store_file.exists()
    # Nothing of the rows left out survives in a new copy
    assert Store(store_file).excluded(config_v4.budget.id) == []


@pytest.fixture
def budget_accounts(ynab_api: YnabClientStub) -> YnabClientStub:
    ynab_api.api("accounts").get_accounts.return_value.data.accounts = [
        AccountFactory(id=uuid.UUID(int=10), name="💶 Checking", type="checking"),
        AccountFactory(id=uuid.UUID(int=20), name="💳 Oro", type="creditCard"),
        AccountFactory(id=uuid.UUID(int=30), name="Closed", type="checking", closed=True),
    ]
    return ynab_api


async def test_bank_settings_save_the_account_and_only_non_default_options(
    user: User, config_v4: LatestConfig, budget_accounts: YnabClientStub
):
    await _open_tab(user, "banks")
    await user.should_see(marker="bank-settings-bbva", retries=20)
    await user.should_see("Pick the YNAB account its statements go to.", marker="bank-summary-bbva")

    user.find(marker="bank-settings-bbva").click()
    await user.should_see(marker="loader-bbva")
    bbva = user.find(marker="loader-bbva").elements.pop()
    assert isinstance(bbva, ui.select)
    assert "Closed" not in bbva.options.values()
    bbva.set_value(CARD_ID)
    user.find(marker="save-bank-bbva").click()
    await user.should_see("BBVA Credit Card saved")

    user.find(marker="bank-settings-cobee").click()
    await user.should_see(marker="option-cobee-language")
    # The account the config asset saves for Cobee is not in this budget
    cobee = user.find(marker="loader-cobee").elements.pop()
    assert isinstance(cobee, ui.select)
    cobee.set_value(CHECKING_ID)
    language = user.find(marker="option-cobee-language").elements.pop()
    assert isinstance(language, ui.select)
    language.set_value("pt")
    user.find(marker="save-bank-cobee").click()
    await user.should_see("Cobee saved")
    await user.should_see("language of the saved page: pt", marker="bank-summary-cobee")

    loaders = LatestConfig.load().loaders
    assert loaders["BBVA Credit Card"].account_id == CARD_ID
    assert loaders["BBVA Credit Card"].enabled
    assert loaders["cobee"].options == {"language": "pt"}
    assert loaders["sabadell"].options == {}
    # Loaders yul does not ship (the test entity) are left alone
    assert loaders["test"].account_id == "TestAccountID"


async def test_a_bank_whose_account_is_gone_from_ynab_asks_for_another_one(
    config_v4: LatestConfig, budget_accounts: YnabClientStub, user: User
):
    config_v4.loaders["cobee"].account_id = str(uuid.UUID(int=30))  # closed in YNAB
    config_v4.save()  # sabadell keeps an account this budget does not have
    state().reload()
    await _open_tab(user, "banks")

    await user.should_see(
        "Its account is closed in YNAB. Pick another one.", marker="bank-summary-cobee", retries=20
    )
    await user.should_see(
        "Its account is no longer in the budget. Pick another one.", marker="bank-summary-sabadell"
    )
    for key in ("cobee", "sabadell"):
        [summary] = user.find(marker=f"bank-summary-{key}").elements
        assert "yul-warn" in summary.classes

    user.find(marker="bank-settings-cobee").click()
    await user.should_see(marker="loader-cobee")
    cobee = user.find(marker="loader-cobee").elements.pop()
    assert isinstance(cobee, ui.select)
    assert cobee.value is None
    assert "Closed" not in cobee.options.values()
    cobee.set_value(CARD_ID)
    user.find(marker="save-bank-cobee").click()

    await user.should_see("→ 💳 Oro", marker="bank-summary-cobee")
    assert LatestConfig.load().loaders["cobee"].account_id == CARD_ID


async def test_a_bank_is_turned_off_and_on_from_its_card(
    user: User, config_v4: LatestConfig, budget_accounts: YnabClientStub
):
    before = config_v4.loaders["sabadell"].account_id
    await _open_tab(user, "banks")
    await user.should_see(marker="bank-toggle-sabadell", retries=20)
    toggle = user.find(marker="bank-toggle-sabadell").elements.pop()
    assert isinstance(toggle, ui.switch)
    assert toggle.value is True

    toggle.set_value(False)

    await user.should_see("Sabadell turned off")
    saved = LatestConfig.load().loaders["sabadell"]
    assert saved.enabled is False
    assert saved.account_id == before

    await user.should_see(marker="bank-toggle-sabadell")
    toggle = user.find(marker="bank-toggle-sabadell").elements.pop()
    assert isinstance(toggle, ui.switch)
    toggle.set_value(True)

    await user.should_see("Sabadell turned on")
    assert LatestConfig.load().loaders["sabadell"].enabled is True


async def test_a_save_from_the_app_keeps_what_the_cli_saved_meanwhile(
    user: User, config_v4: LatestConfig, budget_accounts: YnabClientStub
):
    await _open_tab(user, "banks")
    await user.should_see(marker="bank-toggle-sabadell", retries=20)
    # `yul reconcile` and `yul load` in a terminal while the page is open
    cli = LatestConfig.load()
    cli.last_reconciliation_date = dt.date(2025, 5, 10)
    cli.set_entity_account("cobee", "account-saved-by-the-cli")
    cli.save()

    toggle = user.find(marker="bank-toggle-sabadell").elements.pop()
    assert isinstance(toggle, ui.switch)
    toggle.set_value(False)

    await user.should_see("Sabadell turned off")
    saved = LatestConfig.load()
    assert saved.loaders["sabadell"].enabled is False
    assert saved.last_reconciliation_date == dt.date(2025, 5, 10)
    assert saved.loaders["cobee"].account_id == "account-saved-by-the-cli"
    assert state().config == saved


async def test_a_bank_dialog_warns_when_another_bank_sends_to_the_same_account(
    user: User, config_v4: LatestConfig, budget_accounts: YnabClientStub
):
    # One of the accounts the dialog offers: a select drops a value it does not offer
    config_v4.set_entity_account("sabadell", CARD_ID)
    config_v4.save()
    state().reload()
    await _open_tab(user, "banks")
    await user.should_see(marker="bank-settings-bbva", retries=20)
    user.find(marker="bank-settings-bbva").click()
    await user.should_see(marker="loader-bbva")
    await user.should_not_see(marker="bank-shared-bbva")

    bbva = user.find(marker="loader-bbva").elements.pop()
    assert isinstance(bbva, ui.select)
    bbva.set_value(CARD_ID)

    await user.should_see(
        "Sabadell also sends statements here; a same day, same amount row from both can be "
        "taken for one",
        marker="bank-shared-bbva",
    )
    bbva.set_value(CHECKING_ID)
    await user.should_not_see(marker="bank-shared-bbva")

    # A hint, not a block: the user may still save it
    bbva.set_value(CARD_ID)
    user.find(marker="save-bank-bbva").click()
    await user.should_see("BBVA Credit Card saved", retries=20)
    assert LatestConfig.load().loaders["BBVA Credit Card"].account_id == CARD_ID


async def test_a_bank_dialog_names_every_bank_sharing_the_account(
    user: User, config_v4: LatestConfig, budget_accounts: YnabClientStub
):
    config_v4.set_entity_account("sabadell", CARD_ID)
    config_v4.set_entity_account("cobee", CARD_ID)
    config_v4.save()
    state().reload()
    await _open_tab(user, "banks")
    await user.should_see(marker="bank-settings-bbva", retries=20)
    user.find(marker="bank-settings-bbva").click()
    await user.should_see(marker="loader-bbva")

    bbva = user.find(marker="loader-bbva").elements.pop()
    assert isinstance(bbva, ui.select)
    bbva.set_value(CARD_ID)

    await user.should_see("Sabadell and Cobee also send statements here", marker="bank-shared-bbva")


async def test_turning_on_a_bank_without_an_account_asks_for_one(
    user: User, config_v4: LatestConfig, budget_accounts: YnabClientStub
):
    await _open_tab(user, "banks")
    await user.should_see(marker="bank-toggle-bbva", retries=20)
    toggle = user.find(marker="bank-toggle-bbva").elements.pop()
    assert isinstance(toggle, ui.switch)

    toggle.set_value(True)

    await user.should_see(marker="save-bank-bbva")
    user.find(marker="save-bank-bbva").click()
    await user.should_see("Pick the account its statements go to.")
    assert "BBVA Credit Card" not in LatestConfig.load().loaders


@pytest.fixture
def mapped(config_v4: LatestConfig) -> LatestConfig:
    """No account settings and the card netted from checking. Request it before `user`."""
    config_v4.debt_mappings = [DebtMapping(debt_account_id=CARD_ID, mapped_to=[CHECKING_ID])]
    config_v4.save()
    return config_v4


def _switch(user: User, account_id: str) -> ui.switch:
    switch = user.find(marker=f"account-{account_id}").elements.pop()
    assert isinstance(switch, ui.switch)
    return switch


def _card(user: User, account_id: str) -> ui.element:
    return user.find(marker=f"account-card-{account_id}").elements.pop()


async def test_every_account_has_a_card_and_counts_by_default_closed_ones_too(
    mapped: LatestConfig, user: User, budget_accounts: YnabClientStub
):
    closed_id = str(uuid.UUID(int=30))
    await _open_tab(user, "accounts")
    await user.should_see(marker=f"account-{CHECKING_ID}", retries=20)

    await user.should_see("closed ones too", marker="accounts-lede")
    await user.should_see(marker=f"account-{CARD_ID}")
    await user.should_see(marker=f"bucket-section-{Bucket.DEBT}")
    # Closed: last in its section, tagged, nothing to enter by hand
    await user.should_see(marker=f"closed-{closed_id}")
    assert "closed" in _card(user, closed_id).classes
    await user.should_not_see(marker=f"by-hand-{closed_id}")
    for account_id in (CHECKING_ID, CARD_ID, closed_id):
        assert _switch(user, account_id).value is True
        assert "live" in _card(user, account_id).classes
    assert LatestConfig.load().accounts == []


async def test_accounts_save_every_change_and_drop_entries_back_at_their_defaults(
    mapped: LatestConfig, user: User, budget_accounts: YnabClientStub
):
    await _open_tab(user, "accounts")
    await user.should_see(marker=f"account-{CHECKING_ID}", retries=20)

    user.find(marker=f"bucket-{CHECKING_ID}-savings").click()
    await user.should_see(marker="bucket-section-savings")
    await user.should_see("Accounts saved")
    saved = LatestConfig.load()
    assert [(a.id, a.bucket, a.track_balance, a.counted) for a in saved.accounts] == [
        (CHECKING_ID, Bucket.SAVINGS, False, True)
    ]

    user.find(marker=f"by-hand-{CHECKING_ID}").click()
    # The toast of the first save may still be on screen: wait for the file itself
    await eventually(lambda: LatestConfig.load().accounts[0].track_balance)

    user.find(marker=f"bucket-{CHECKING_ID}-cash").click()
    await user.should_not_see(marker="bucket-section-savings")
    assert LatestConfig.load().accounts[0].bucket is Bucket.CASH

    user.find(marker=f"by-hand-{CHECKING_ID}").click()
    # Everything is back at its default, so no entry is needed
    await eventually(lambda: LatestConfig.load().accounts == [])
    assert LatestConfig.load().debt_mappings == mapped.debt_mappings


async def test_switching_an_account_off_leaves_it_out_of_net_worth(
    mapped: LatestConfig, user: User, budget_accounts: YnabClientStub
):
    await _open_tab(user, "accounts")
    await user.should_see(marker=f"account-{CARD_ID}", retries=20)

    user.find(marker=f"account-{CARD_ID}").click()

    await user.should_see("Left out of net worth")
    saved = LatestConfig.load()
    assert [(a.id, a.bucket, a.counted) for a in saved.accounts] == [(CARD_ID, Bucket.DEBT, False)]
    # The mapping stays, ready for when the card counts again
    assert saved.debt_mappings == mapped.debt_mappings
    assert "off" in _card(user, CARD_ID).classes
    assert _switch(user, CARD_ID).value is False

    user.find(marker=f"account-{CARD_ID}").click()

    await user.should_see("Counted in net worth")
    assert LatestConfig.load().accounts == []
    assert "live" in _card(user, CARD_ID).classes


@pytest.mark.parametrize(
    ("slug", "tab"),
    [
        ("connection", "Connection"),
        ("banks", "Banks"),
        ("Accounts", "Accounts"),
        ("networth", "Net worth"),
        ("net-worth", "Net worth"),
        ("Appearance", "Appearance"),
        ("privacy", "Data & privacy"),
        ("DATA", "Data & privacy"),
        ("data-privacy", "Data & privacy"),
        ("nonsense", "Connection"),
        (None, "Connection"),
    ],
)
def test_deep_link_slugs_name_their_tab(slug: str | None, tab: str):
    assert tab_from_slug(slug) == tab


@pytest.fixture
def slow_save(mocker: MockerFixture) -> threading.Event:
    """Saves wait until the returned event is set."""
    release = threading.Event()
    original = AppState.update_config

    def slow(self: AppState, change: Callable[[LatestConfig], None]) -> LatestConfig:
        release.wait(5)
        return original(self, change)

    mocker.patch.object(AppState, "update_config", slow)
    return release


@pytest.mark.parametrize(
    ("tab", "marker", "toast"),
    [
        ("banks", "bank-toggle-sabadell", "Sabadell turned off"),
        ("accounts", f"account-{CHECKING_ID}", "Left out of net worth"),
    ],
)
async def test_a_card_switch_waits_for_its_save_before_it_can_be_flipped_again(
    mapped: LatestConfig,
    user: User,
    budget_accounts: YnabClientStub,
    slow_save: threading.Event,
    tab: str,
    marker: str,
    toast: str,
):
    await _open_tab(user, tab)
    await user.should_see(marker=marker, retries=20)
    toggle = user.find(marker=marker).elements.pop()
    assert isinstance(toggle, ui.switch)

    toggle.set_value(False)

    await eventually(lambda: not toggle.enabled)
    slow_save.set()
    await user.should_see(toast, retries=20)
    await eventually(lambda: all(switch.enabled for switch in user.find(marker=marker).elements))


@pytest.mark.parametrize(
    ("tab", "marker"),
    [("banks", "bank-toggle-sabadell"), ("accounts", f"account-{CHECKING_ID}")],
)
async def test_a_switch_whose_save_fails_says_so_and_flips_back(
    mapped: LatestConfig,
    user: User,
    budget_accounts: YnabClientStub,
    mocker: MockerFixture,
    tab: str,
    marker: str,
):
    await _open_tab(user, tab)
    await user.should_see(marker=marker, retries=20)
    before = LatestConfig.load()
    mocker.patch.object(LatestConfig, "save", side_effect=OSError("Read-only file system"))
    toggle = user.find(marker=marker).elements.pop()
    assert isinstance(toggle, ui.switch)

    toggle.set_value(False)

    await user.should_see(SAVE_FAILED, retries=20)
    await eventually(lambda: all(switch.value for switch in user.find(marker=marker).elements))
    assert LatestConfig.load() == before


def _live_themes(user: User) -> list[str]:
    return [
        name
        for name in theme.THEMES
        if "live" in user.find(marker=f"theme-{name}").elements.pop().classes
    ]


async def test_appearance_shows_every_palette_with_the_chosen_one_live(config_v4, user: User):
    await _open_tab(user, "appearance")
    await user.should_see(marker="themes")

    for option in theme.THEMES.values():
        await user.should_see(option.title, marker=f"theme-{option.name}")
    assert _live_themes(user) == ["midnight"]


async def test_picking_a_palette_saves_it_and_restyles_the_open_page(
    config_v4, mocker: MockerFixture, user: User
):
    notify = mocker.spy(shell, "notify")
    await _open_tab(user, "appearance")
    await user.should_see(marker="themes")

    user.find(marker="theme-graphite").click()

    assert _live_themes(user) == ["graphite"]
    assert palette_classes(user) == ["yul-theme-graphite"]
    with user:
        assert theme.current_theme() is theme.THEMES["graphite"]
    # Nothing to confirm: the page changed under the click
    notify.assert_not_called()

    await user.open("/settings?tab=appearance")
    await user.should_see(marker="themes")
    assert _live_themes(user) == ["graphite"]
    assert palette_classes(user) == ["yul-theme-graphite"]


async def test_a_tab_names_itself_and_is_kept_in_the_address(
    tracked: LatestConfig, user: User, mocker: MockerFixture
):
    address = mocker.spy(ui.navigate.history, "replace")
    await user.open("/settings")
    await user.should_see(marker="settings-title")
    [title] = user.find(marker="settings-title").elements
    assert isinstance(title, ui.label)
    assert title.text == "Connection"

    user.find(marker="tab-data-privacy").click()

    await eventually(lambda: address.call_count == 1)
    address.assert_called_with("/settings?tab=data-privacy")
    await user.should_see("What yul keeps on this computer, and how to remove it.")
