import datetime as dt
import uuid
from dataclasses import replace
from pathlib import Path
from unittest.mock import MagicMock

import pytest
from nicegui import ui
from nicegui.testing.user import User
from pytest_mock import MockerFixture
from ynab import (
    AccountsResponse,
    AccountsResponseData,
    CategoriesResponse,
    CategoriesResponseData,
    MonthSummariesResponse,
    MonthSummariesResponseData,
    MonthSummary,
    TransactionsResponse,
    TransactionsResponseData,
)

from tests.factories import (
    AccountFactory,
    CategoryFactory,
    CategoryGroupFactory,
    TransactionDetailFactory,
)
from tests.helpers.web import eventually
from tests.helpers.ynab_api import YnabClientStub, month_response
from tests.web.views.test_networth import texts
from ynab_unlinked.config import LatestConfig
from ynab_unlinked.config.models.v2 import CurrencyFormat
from ynab_unlinked.core.plan import Assumptions, Fit, Goal, Position, Return, project
from ynab_unlinked.formatter import Formatter
from ynab_unlinked.store import Store
from ynab_unlinked.web import shell
from ynab_unlinked.web.components.plan_chart import MEASURED, PLAN, SO_FAR
from ynab_unlinked.web.state import AppState
from ynab_unlinked.web.storage import user_storage
from ynab_unlinked.web.views.plan import data as plan
from ynab_unlinked.web.views.plan import figures
from ynab_unlinked.ynab_api import Client

pytestmark = pytest.mark.version("V4")

BUDGET_ID = "00000000-0000-0000-0000-000000000001"
CHECKING = uuid.UUID(int=24)
FUND = uuid.UUID(int=21)
RENT, GOAL = uuid.UUID(int=1101), uuid.UUID(int=1102)
TODAY = dt.date(2026, 11, 11)
FORMATTER = Formatter(
    "YYYY-MM-DD",
    CurrencyFormat(
        iso_code="EUR",
        decimal_digits=2,
        decimal_separator=".",
        symbol_first=False,
        group_separator=",",
        currency_symbol="€",
        display_symbol=True,
    ),
)


def month_ago(months: int, day: int = 1) -> dt.date:
    today = dt.date.today()
    index = today.year * 12 + today.month - 1 - months
    return dt.date(index // 12, index % 12 + 1, day)


@pytest.fixture
def no_sync(mocker: MockerFixture) -> MagicMock:
    return mocker.patch.object(AppState, "sync_in_background")


def serve(ynab_api: YnabClientStub, rows: list[tuple], *, goal: bool = True) -> None:
    """A budget with a checking account, a fund and, when `goal`, a category with a target
    that grew 200 a month."""
    balances = {CHECKING: 0, FUND: 0}
    for _, account, amount, *_ in rows:
        balances[account] += amount
    ynab_api.api("transactions").get_transactions.return_value = TransactionsResponse(
        data=TransactionsResponseData(
            transactions=[
                TransactionDetailFactory(
                    id=f"t{n}",
                    account_id=account,
                    var_date=day,
                    amount=amount,
                    payee_name=payee,
                    category_id=RENT if amount < 0 and transfer is None else None,
                    transfer_account_id=transfer,
                )
                for n, (day, account, amount, payee, transfer) in enumerate(rows)
            ],
            server_knowledge=1,
        )
    )
    ynab_api.api("accounts").get_accounts.return_value = AccountsResponse(
        data=AccountsResponseData(
            accounts=[
                AccountFactory(id=CHECKING, name="💶 Checking", balance=balances[CHECKING]),
                AccountFactory(
                    id=FUND,
                    name="📈 Fund",
                    type="otherAsset",
                    on_budget=False,
                    balance=balances[FUND],
                ),
            ],
            server_knowledge=1,
        )
    )
    target = {"goal_type": "TB", "goal_target": 10_000_000} if goal else {}
    ynab_api.api("categories").get_categories.return_value = CategoriesResponse(
        data=CategoriesResponseData(
            category_groups=[
                CategoryGroupFactory(
                    id=uuid.UUID(int=901),
                    name="Bills",
                    categories=[
                        CategoryFactory(id=RENT, name="🏠 Rent"),
                        CategoryFactory(id=GOAL, name="🏝 Trip", balance=4_000_000, **target),
                    ],
                ),
            ],
            server_knowledge=1,
        )
    )
    ynab_api.api("months").get_plan_months.return_value = MonthSummariesResponse(
        data=MonthSummariesResponseData(
            months=[
                MonthSummary(
                    month=month_ago(months),
                    income=0,
                    budgeted=0,
                    activity=0,
                    to_be_budgeted=0,
                    deleted=False,
                )
                for months in range(14)
            ],
            server_knowledge=1,
        )
    )
    this_month = month_ago(0)

    def held(_: str, month: dt.date):
        ago = (this_month.year - month.year) * 12 + this_month.month - month.month
        return month_response(
            month, [CategoryFactory(id=GOAL, balance=4_000_000 - 200_000 * ago, **target)]
        )

    ynab_api.api("months").get_plan_month.side_effect = held


def a_year(complete: int = 12) -> list[tuple]:
    """`complete` months alike: 3,000 in, 1,300 spent, 500 moved to the fund, which started
    with 10,000 the month before them and gained 600 on its own six months ago."""
    rows: list[tuple] = [
        (month_ago(complete + 1), FUND, 10_000_000, "Starting Balance", None),
        (month_ago(6, 20), FUND, 600_000, "Market", None),
    ]
    for months in range(1, complete + 1):
        rows += [
            (month_ago(months, 1), CHECKING, 3_000_000, "Employer", None),
            (month_ago(months, 3), CHECKING, -1_300_000, "Landlord", None),
            (month_ago(months, 5), CHECKING, -500_000, "Transfer : Fund", FUND),
            (month_ago(months, 5), FUND, 500_000, "Transfer : Checking", CHECKING),
        ]
    return rows


@pytest.fixture
def synced(config_v4: LatestConfig, ynab_api: YnabClientStub, store_file: Path) -> Store:
    serve(ynab_api, a_year())
    store = Store(store_file)
    store.sync(Client("api-key"), BUDGET_ID)
    return store


def slide(user: User, key: str, value: float) -> None:
    (slider,) = [e for e in user.find(marker=f"plan-{key}").elements if isinstance(e, ui.slider)]
    with user.client:
        slider.value = value


def slider_value(user: User, key: str) -> float:
    (slider,) = [e for e in user.find(marker=f"plan-{key}").elements if isinstance(e, ui.slider)]
    return slider.value


def series(user: User, marker: str = "plan-chart") -> dict[str, dict]:
    chart = user.find(marker=marker).elements.pop()
    return {item["name"]: item for item in chart.options["series"] if item["name"]}


# ---- the page --------------------------------------------------------------------------------


async def test_the_plan_starts_from_what_the_last_year_measured(synced: Store, no_sync, user: User):
    await user.open("/plan")
    await user.should_see(marker="plan-left_over", retries=20)

    assert texts(user, "plan-left_over") == "Left over a month 1,700.00€ 57% of what comes in"
    assert texts(user, "plan-end").startswith("Net worth in 10 years")
    assert texts(user, "plan-end").endswith("31,000.00€ today")
    assert texts(user, "knob-income") == "Income 3,000.00€ measured 3,000.00€ a month"
    # 1,700 a month is left over: 500 of it went to the fund, the other 1,200 stayed
    assert texts(user, "plan-left") == "1,700.00€ a month"
    assert texts(user, "knob-investing") == (
        "Investing 500.00€ · 29% measured 500.00€ into assets a month"
    )
    assert texts(user, "knob-saving") == "Saving 1,200.00€ · 71% measured 1,200.00€ a month"
    # With all 1,200 going to it, the trip's 6,000 to go take five months, six with prices
    # rising
    line = texts(user, "plan-goal-line")
    assert line.startswith("🏝 Trip gets to 10,000.00€ in ")
    assert line.endswith(" if all you save goes to it")
    await user.should_not_see(marker="knob-net_assets")
    await user.should_not_see(marker="knob-to_goal")
    # How far it looks is always there; the returns only once their section is opened
    await user.should_see(marker="knob-years")
    await user.should_not_see(marker="knob-assets_return")
    assert texts(user, "plan-returns-summary") == "assets 5.0% · inflation 2.0%"
    # A year ago there was one month to go by: too little to check the plan against
    await user.should_not_see(marker="plan-check")
    assert texts(user, "plan-months").startswith("12 complete months")
    assert texts(user, "plan-goal").startswith("Goal reached")
    assert "🏝 Trip · 10,000.00€" in texts(user, "plan-goal")
    await user.should_not_see(marker="plan-reset")

    lines = series(user)
    assert lines[MEASURED]["lineStyle"]["opacity"] == 0
    # A year of month ends and today, then today and 120 months
    assert (len(lines[SO_FAR]["data"]), len(lines[PLAN]["data"])) == (13, 121)
    assert lines[SO_FAR]["data"][-1][1] == lines[PLAN]["data"][0][1] == 31_000.0


async def test_a_slider_draws_another_plan_against_what_was_measured(
    synced: Store, no_sync, user: User
):
    await user.open("/plan")
    await user.should_see(marker="plan-left_over", retries=20)
    before = series(user)[PLAN]["data"][-1][1]

    slide(user, "income", 10)

    await user.should_see("2,000.00€", marker="plan-left_over")
    assert texts(user, "knob-income").startswith("Income 3,300.00€ · +10%")
    assert "against what was measured" in texts(user, "plan-end")
    lines = series(user)
    assert lines[MEASURED]["lineStyle"]["opacity"] == 1
    assert lines[MEASURED]["data"][-1][1] == before < lines[PLAN]["data"][-1][1]

    user.find(marker="plan-reset").click()

    await user.should_see("1,700.00€", marker="plan-left_over")
    await user.should_not_see(marker="plan-reset")
    assert user.find(marker="plan-income").elements.pop().value == 0
    assert series(user)[MEASURED]["lineStyle"]["opacity"] == 0


async def test_what_was_moved_is_still_there_on_the_next_visit(synced: Store, no_sync, user: User):
    await user.open("/plan")
    await user.should_see(marker="plan-left_over", retries=20)
    slide(user, "spending", -10)
    slide(user, "years", 5)
    await user.should_see("The next 5 years", marker="plan-title")

    await user.open("/plan")

    await user.should_see("The next 5 years", marker="plan-title", retries=20)
    assert texts(user, "knob-spending").startswith("Spending 1,170.00€ · −10%")
    assert len(series(user)[PLAN]["data"]) == 61


async def test_inflation_is_taken_out_of_todays_money(synced: Store, no_sync, user: User):
    await user.open("/plan")
    await user.should_see(marker="plan-left_over", retries=20)
    today = series(user)[PLAN]["data"][-1][1]

    user.find(marker="money-future").click()

    await eventually(lambda: series(user)[PLAN]["data"][-1][1] != today)
    future = series(user)[PLAN]["data"][-1][1]
    # Ten years of prices rising 2% a year
    assert future / today == pytest.approx(1.02**10, rel=1e-4)


async def test_by_type_stacks_the_plan_in_assets_savings_and_cash(
    synced: Store, no_sync, user: User
):
    await user.open("/plan")
    await user.should_see(marker="plan-left_over", retries=20)

    user.find(marker="grouping-type").click()

    await eventually(lambda: list(series(user)) == ["Assets", "Savings", "Cash"])
    stacked = series(user)
    # What was and what is planned in one run: 12 month ends, today and 120 months
    assert len(stacked["Assets"]["data"]) == 133
    assert stacked["Assets"]["data"][12][1] == 16_600.0
    assert stacked["Cash"]["data"][12][1] == 14_400.0


async def test_fewer_months_measured_draw_the_plan_again(synced: Store, no_sync, user: User):
    await user.open("/plan")
    await user.should_see(marker="plan-left_over", retries=20)

    user.find(marker="window-6M").click()

    await user.should_see("6 complete months", marker="plan-months", retries=20)
    assert len(series(user)[SO_FAR]["data"]) == 7


async def test_the_goal_is_drawn_to_its_target_and_a_year_past_it(
    synced: Store, no_sync, user: User
):
    await user.open("/plan")
    await user.should_see(marker="plan-goal-card", retries=20)

    # It grew 200 a month: the 6,000 to go take 30 months at that pace
    at_that_pace = f"{plan.date_after(dt.date.today(), 30):%b %Y}"
    assert texts(user, "plan-goal-card") == (
        "🏝 Trip 4,000.00€ of 10,000.00€ · 40% "
        f"It grew by 200.00€ a month: at that pace, {at_that_pace}"
    )
    lines = series(user, "plan-goal-chart")
    # Twelve months ago, at 200 a month
    assert lines[SO_FAR]["data"][0][1] == 1_600.0
    assert lines[PLAN]["data"][-1][1] == 10_000.0
    assert lines[PLAN]["markLine"]["data"] == [{"yAxis": 10_000.0}]
    assert len(lines[PLAN]["data"]) < 121


async def test_the_returns_open_on_a_click_and_say_where_the_figure_comes_from(
    synced: Store, no_sync, user: User
):
    await user.open("/plan")
    await user.should_see(marker="plan-returns", retries=20)

    user.find(marker="plan-returns").click()

    await user.should_see(marker="knob-assets_return")
    # A year of months is too short to go by what the fund did in it
    assert texts(user, "knob-assets_return").endswith("5.0% a default: too little measured")
    assert "A return needs at least 3 years" in texts(user, "plan-assets_return-info-note")
    await user.should_see(marker="knob-inflation")

    # Open is how it is found on the next visit
    await user.open("/plan")
    await user.should_see(marker="knob-assets_return", retries=20)


async def test_what_comes_after_the_goal_is_two_switches_off_until_flipped(
    synced: Store, no_sync, user: User
):
    await user.open("/plan")
    await user.should_see(marker="plan-after", retries=20)
    assert texts(user, "plan-after-summary") == "nothing changes"
    await user.should_not_see(marker="plan-goal_spent")
    before = series(user)[PLAN]["data"][-1][1]

    user.find(marker="plan-after").click()
    await user.should_see(marker="plan-goal_spent")
    user.find(marker="plan-goal_spent").click()

    await eventually(lambda: texts(user, "plan-after-summary") == "spent")
    assert "10,000.00€ leaves net worth. What you save stays" in texts(user, "plan-after-note")
    # The 10,000 it was saved for are gone, in the money of ten years of prices at 2%
    assert before - series(user)[PLAN]["data"][-1][1] == pytest.approx(10_000 / 1.02**10, rel=1e-3)
    # Its line ends where it is reached: after that there is nothing to hold
    assert series(user, "plan-goal-chart")[PLAN]["data"][-1][1] == 10_000.0

    assert texts(user, "plan-goal_to_assets") == "What you save is invested"
    user.find(marker="plan-goal_to_assets").click()

    await eventually(lambda: texts(user, "plan-after-summary") == "spent · then invested")
    assert "1,200.00€ a month goes to assets" in texts(user, "plan-after-note")

    # Putting everything back turns both off again
    user.find(marker="plan-reset").click()

    await eventually(lambda: texts(user, "plan-after-summary") == "nothing changes")
    assert user.find(marker="plan-goal_spent").elements.pop().props["aria-checked"] == "false"
    assert series(user)[PLAN]["data"][-1][1] == before


async def test_a_budget_without_a_target_plans_net_worth_alone(
    config_v4: LatestConfig, ynab_api: YnabClientStub, store_file: Path, no_sync, user: User
):
    serve(ynab_api, a_year(), goal=False)
    Store(store_file).sync(Client("api-key"), BUDGET_ID)

    await user.open("/plan")
    await user.should_see(marker="plan-left_over", retries=20)

    assert texts(user, "plan-goal") == ("Goal reached — add a balance target to a category in YNAB")
    await user.should_see(marker="knob-saving")
    await user.should_not_see(marker="plan-goal-line")
    await user.should_not_see(marker="plan-after")
    await user.should_not_see(marker="plan-goal-card")
    # No savings account either: its interest has nothing to grow
    await user.should_not_see(marker="knob-savings_return")


async def test_a_budget_in_its_first_month_has_nothing_to_measure(
    config_v4: LatestConfig, ynab_api: YnabClientStub, store_file: Path, no_sync, user: User
):
    serve(ynab_api, [(dt.date.today(), CHECKING, 3_000_000, "Employer", None)])
    Store(store_file).sync(Client("api-key"), BUDGET_ID)

    await user.open("/plan")

    await user.should_see(marker="plan-empty", retries=20)
    await user.should_not_see(marker="plan-knobs")


async def test_a_slider_goes_back_alone_and_shows_where_it_started(
    synced: Store, no_sync, user: User
):
    await user.open("/plan")
    await user.should_see(marker="plan-left_over", retries=20)
    await user.should_not_see(marker="plan-income-reset")
    # Income starts in the middle of its slider: the mark its track is drawn around
    assert user.find(marker="plan-income").elements.pop().style["--mark"] == "50.00"

    slide(user, "income", 10)
    slide(user, "years", 5)

    await user.should_see(marker="plan-income-reset")
    await user.should_see(marker="plan-years-reset")
    await user.should_not_see(marker="plan-spending-reset")

    user.find(marker="plan-income-reset").click()

    await user.should_not_see(marker="plan-income-reset")
    await user.should_see("1,700.00€", marker="plan-left_over")
    assert user.find(marker="plan-income").elements.pop().value == 0
    # The other one stays where it was put
    await user.should_see("The next 5 years", marker="plan-title")
    await user.should_see(marker="plan-years-reset")


def type_figure(user: User, key: str, unit: str, text: str) -> None:
    """Click a figure next to a slider and type `text` in its field."""
    user.find(marker=f"plan-{key}-{unit}").click()
    user.find(marker=f"plan-{key}-input").clear().type(text)


async def test_a_figure_is_typed_in_place_of_dragging_its_slider(
    synced: Store, no_sync, user: User
):
    await user.open("/plan")
    await user.should_see(marker="plan-left_over", retries=20)

    user.find(marker="plan-income-money").click()

    # The field starts on the figure clicked, without the currency
    field = user.find(marker="plan-income-input").elements.pop()
    assert isinstance(field, ui.input)
    assert field.value == "3,000.00"
    await user.should_not_see(marker="plan-income-value")

    user.find(marker="plan-income-input").clear().type("3,500")
    user.find(marker="plan-income-input").trigger("keydown.enter")

    # A round amount, not the nearest step of the slider
    await eventually(lambda: texts(user, "plan-income-value") == "3,500.00€ · +17%")
    await user.should_not_see(marker="plan-income-input")
    await user.should_see(marker="plan-income-reset")
    assert texts(user, "plan-left_over").startswith("Left over a month 2,200.00€")
    assert user.find(marker="plan-income").elements.pop().value == pytest.approx(50 / 3)

    # A percentage, in the field of the amount: the % says which one it is
    type_figure(user, "spending", "money", "-10%")
    user.find(marker="plan-spending-accept").click()

    await eventually(lambda: texts(user, "plan-spending-value") == "1,170.00€ · −10%")

    # Accepted as it opened, a rounded figure leaves the slider where it is
    user.find(marker="plan-income-percent").click()
    user.find(marker="plan-income-input").trigger("keydown.enter")

    await user.should_not_see(marker="plan-income-input")
    assert user.find(marker="plan-income").elements.pop().value == pytest.approx(50 / 3)

    # Still there on the next visit
    await user.open("/plan")
    await user.should_see(marker="plan-left_over", retries=20)
    assert texts(user, "plan-income-value") == "3,500.00€ · +17%"


async def test_a_typed_figure_keeps_to_what_its_slider_can_be(synced: Store, no_sync, user: User):
    await user.open("/plan")
    await user.should_see(marker="plan-left_over", retries=20)

    # No more can be invested than is left over: 1,700.00€ a month
    type_figure(user, "investing", "money", "2,000")

    # Said as it is typed, before it is set, and the check is off meanwhile
    await user.should_see(marker="plan-investing-hint", content="Between 0.00€ and 1,700.00€")
    accept = user.find(marker="plan-investing-accept").elements.pop()
    assert not accept.enabled

    user.find(marker="plan-investing-input").clear().type("lots")
    user.find(marker="plan-investing-input").trigger("keydown.enter")

    await user.should_see(marker="plan-investing-hint", content="Not a number")

    # Escape leaves the slider where it was
    user.find(marker="plan-investing-input").trigger("keydown.escape")

    await user.should_not_see(marker="plan-investing-input")
    await user.should_not_see(marker="plan-investing-reset")
    assert texts(user, "plan-investing-value") == "500.00€ · 29%"

    # All of what is left over, typed as its share: nothing is saved
    type_figure(user, "investing", "percent", "100%")
    user.find(marker="plan-investing-input").trigger("keydown.enter")

    await eventually(lambda: texts(user, "plan-investing-value") == "1,700.00€ · 100%")
    assert texts(user, "plan-saving-value") == "0.00€ · 0%"
    assert texts(user, "plan-goal-line") == "Nothing is saved: 🏝 Trip stays at 4,000.00€"

    # Short of the near end, more digits can still put it right: nothing said yet
    type_figure(user, "income", "money", "4")

    await user.should_not_see(marker="plan-income-hint")


async def test_saving_is_set_on_its_own_and_investing_takes_the_rest(
    synced: Store, no_sync, user: User
):
    await user.open("/plan")
    await user.should_see(marker="plan-left_over", retries=20)

    # 40% of the 1,700.00€ left over saved: the other 60% is invested
    type_figure(user, "saving", "percent", "40")
    user.find(marker="plan-saving-input").trigger("keydown.enter")

    await eventually(lambda: texts(user, "plan-saving-value") == "680.00€ · 40%")
    assert texts(user, "plan-investing-value") == "1,020.00€ · 60%"
    assert slider_value(user, "investing") == 60
    assert slider_value(user, "saving") == 40
    # Both moved, so both can go back
    await user.should_see(marker="plan-investing-reset")
    await user.should_see(marker="plan-saving-reset")

    # A minus is wrong at once: no more digits bring it back
    type_figure(user, "saving", "money", "-5")

    await user.should_see(marker="plan-saving-hint", content="Between 0.00€ and 1,700.00€")
    assert not user.find(marker="plan-saving-accept").elements.pop().enabled
    user.find(marker="plan-saving-input").trigger("keydown.escape")

    # Dragging saving moves investing the other way
    slide(user, "saving", 30)

    await eventually(lambda: texts(user, "plan-investing-value") == "1,190.00€ · 70%")
    assert texts(user, "plan-saving-value") == "510.00€ · 30%"

    # Saving back to what was measured takes investing back with it
    user.find(marker="plan-saving-reset").click()

    await eventually(lambda: texts(user, "plan-investing-value") == "500.00€ · 29%")
    await user.should_not_see(marker="plan-investing-reset")
    await user.should_not_see(marker="plan-saving-reset")
    await user.should_not_see(marker="plan-reset")


async def test_sliders_of_an_earlier_plan_kept_in_the_browser_are_left_behind(
    synced: Store, no_sync, user: User
):
    await user.open("/plan")
    await user.should_see(marker="plan-left_over", retries=20)
    with user:
        # What an earlier yul kept: the assets' share of income and the goal's share
        user_storage()["yul.plan"] = {"changes": {"net_assets": 40, "to_goal": 50, "years": 5}}

    await user.open("/plan")

    await user.should_see("The next 5 years", marker="plan-title", retries=20)
    assert texts(user, "plan-investing-value") == "500.00€ · 29%"
    await user.should_not_see(marker="plan-investing-reset")
    # Reset all is there for the years only
    await user.should_see(marker="plan-reset")
    user.find(marker="plan-reset").click()

    await user.should_not_see(marker="plan-reset")


async def test_one_figure_is_typed_at_a_time(synced: Store, no_sync, user: User):
    await user.open("/plan")
    await user.should_see(marker="plan-left_over", retries=20)

    type_figure(user, "income", "money", "4,000")
    user.find(marker="plan-years-years").click()

    # Opening another one closes the first without setting it
    await user.should_not_see(marker="plan-income-input")
    await user.should_see(marker="plan-years-input")
    assert texts(user, "plan-income-value") == "3,000.00€"

    user.find(marker="plan-years-input").clear().type("25")
    user.find(marker="plan-years-cancel").click()

    await user.should_not_see(marker="plan-years-input")
    await user.should_see("The next 10 years", marker="plan-title")


async def test_a_figure_being_typed_survives_a_sync(synced: Store, no_sync, user: User):
    await user.open("/plan")
    await user.should_see(marker="plan-left_over", retries=20)
    type_figure(user, "spending", "money", "1,000")
    before = user.find(marker="plan-spending-input").elements.pop()

    # A sync landing draws the page again
    with user.client:
        shell.refresh_view(automatic=True)

    await eventually(lambda: user.find(marker="plan-spending-input").elements.pop() is not before)
    assert user.find(marker="plan-spending-input").elements.pop().value == "1,000"
    user.find(marker="plan-spending-input").trigger("keydown.enter")

    await eventually(lambda: texts(user, "plan-spending-value") == "1,000.00€ · −23%")


async def test_what_is_invested_is_what_went_into_assets_less_what_came_out(
    config_v4: LatestConfig, ynab_api: YnabClientStub, store_file: Path, no_sync, user: User
):
    sale = [
        (month_ago(3, 12), FUND, -1_200_000, "Transfer : Checking", CHECKING),
        (month_ago(3, 12), CHECKING, 1_200_000, "Transfer : Fund", FUND),
    ]
    serve(ynab_api, a_year() + sale)
    Store(store_file).sync(Client("api-key"), BUDGET_ID)

    await user.open("/plan")
    await user.should_see(marker="plan-left_over", retries=20)

    # 500 a month went in and 100 came out: 400 ended up there, of the 1,700 left over
    assert texts(user, "knob-investing") == (
        "Investing 400.00€ · 24% measured 500.00€ in, 100.00€ out of assets a month"
    )
    assert texts(user, "knob-saving").startswith("Saving 1,300.00€ · 76%")

    # Spending more leaves less over: investing keeps its share of it
    slide(user, "spending", 50)

    await eventually(lambda: texts(user, "plan-left") == "1,050.00€ a month")
    assert texts(user, "plan-investing-value") == "247.06€ · 24%"

    # Half the income on that spending: less than nothing is left over, nothing invested
    slide(user, "income", -50)

    await eventually(lambda: texts(user, "plan-left") == "-450.00€ a month, made up from cash")
    assert texts(user, "plan-investing-value") == "0.00€ · 24%"


async def test_a_budget_that_repeats_itself_is_checked_against_its_last_year(
    config_v4: LatestConfig, ynab_api: YnabClientStub, store_file: Path, no_sync, user: User
):
    serve(ynab_api, a_year(26))
    store = Store(store_file)
    store.sync(Client("api-key"), BUDGET_ID)

    check = plan.load(store, config_v4, "1Y", dt.date.today()).check

    assert check is not None
    assert (check.since, check.until) == (
        month_ago(12) - dt.timedelta(days=1),
        month_ago(0) - dt.timedelta(days=1),
    )
    # 26 months of 1,200 in checking; the fund's 10,000, 26 of 500 and the 600 it gained
    assert check.was == 54_800_000
    # Twelve months alike were measured: only what the fund did and a year of prices
    # are off
    assert check.off is not None and abs(check.off) < 0.02

    await user.open("/plan")
    await user.should_see(marker="plan-check", retries=20)
    assert texts(user, "plan-check").endswith("It was 54,800.00€, 1.1% less.")


# ---- the data --------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("window", "earliest", "expected"),
    [
        ("1Y", dt.date(2022, 1, 3), (dt.date(2025, 11, 1), dt.date(2026, 10, 31))),
        ("6M", dt.date(2022, 1, 3), (dt.date(2026, 5, 1), dt.date(2026, 10, 31))),
        ("All", dt.date(2022, 1, 3), (dt.date(2022, 1, 1), dt.date(2026, 10, 31))),
        ("3Y", dt.date(2026, 8, 20), (dt.date(2026, 8, 1), dt.date(2026, 10, 31))),
        ("1Y", dt.date(2026, 11, 2), None),
        ("nonsense", dt.date(2022, 1, 3), (dt.date(2025, 11, 1), dt.date(2026, 10, 31))),
    ],
    ids=["a year", "six months", "all", "a young budget", "its first month", "an unknown window"],
)
def test_a_window_is_whole_months_before_the_one_running(
    window: str, earliest: dt.date, expected: tuple[dt.date, dt.date] | None
):
    assert plan.window_months(window, TODAY, earliest) == expected


def found(*, assets_return: float | None = 0.061, months: int = 36, **changes: float) -> Fit:
    """`months` that earned 4,000 and spent 3,000 a month: of the 1,000 left over, 600 into
    assets (15% of what came in), the 400 saved."""
    measured = None if assets_return is None else Return(assets_return, months / 12)
    base = Assumptions(
        income=4_000_000,
        spending=3_000_000,
        to_assets=0.15,
        to_savings=0.3,
        to_goal=1,
        assets_return=assets_return if assets_return is not None and months >= 36 else 0.05,
    )
    return Fit(
        start=dt.date(2025, 11, 1),
        end=dt.date(2026, 10, 31),
        months=months,
        assumptions=replace(base, **changes),
        assets_return=measured,
        savings_return=None,
        goal_pace=400_000,
        put_in=600_000,
        taken_out=changes.get("from_assets", 0),
    )


def page(fit: Fit | None = None, goal: Goal | None = None) -> plan.PlanPage:
    return plan.PlanPage(TODAY, Position(10_000_000, 20_000_000, 30_000_000), fit or found(), goal)


def test_the_sliders_start_exactly_on_what_was_measured_and_keep_a_typed_figure():
    start = plan.measured(found(to_assets=0.1049, assets_return=0.0614))

    assert (start.income, start.spending) == (0, 0)
    # 419.60 of the 1,000 left over went into assets
    assert (start.investing, start.saving) == pytest.approx((41.96, 58.04))
    assert (start.assets_return, start.inflation, start.years) == pytest.approx((6.14, 2, 10))

    # A figure typed next to a slider is kept as it reads, not moved to the slider's steps;
    # past the slider's end, it stops there
    moved = plan.with_changes(start, {"investing": 13.333, "assets_return": 7.26, "years": 41})

    assert (moved.investing, moved.assets_return, moved.years) == (13.333, 7.26, 40)
    assert plan.with_changes(start, {"investing": 140}).investing == 100


@pytest.mark.parametrize(
    ("changes", "investing"),
    [
        ({}, 60),
        # 600 went in and 200 came out: 400 of the 1,000 left over
        ({"from_assets": 200_000}, 40),
        # More came out than went in: nothing is invested, it does not go below
        ({"to_assets": 0, "from_assets": 400_000}, 0),
        # Savings moved into assets: more went in than was left over
        ({"to_assets": 0.6}, 100),
        # Nothing left over: nothing to split
        ({"spending": 4_500_000}, 0),
    ],
    ids=["a share", "in less out", "more out than in", "more in than left over", "none left"],
)
def test_investing_starts_at_what_went_into_assets_of_what_was_left_over(
    changes: dict[str, float], investing: float
):
    start = plan.measured(found(**changes))

    assert start.investing == pytest.approx(investing)
    assert start.saving == pytest.approx(100 - investing)


@pytest.mark.parametrize(
    ("measured", "months", "start", "hint", "note"),
    [
        (
            0.061,
            36,
            6.1,
            "measured over the last 3.0 years",
            "Your assets returned 6.1% a year over the 3.0 years measured",
        ),
        (
            0.256,
            58,
            15,
            "measured over the last 4.8 years",
            "The slider ends at 15%, so the plan starts there.",
        ),
        (
            0.25,
            12,
            5,
            "a default: too little measured",
            "A return needs at least 3 years to say something, and the months measured cover "
            "1 year.",
        ),
        (
            None,
            36,
            5,
            "a default: too little measured",
            "5% a year is a default: none of your assets moved on its own",
        ),
    ],
    ids=["three years", "years too good to last", "one good year", "nothing moved"],
)
def test_the_assets_return_is_the_measured_one_over_enough_months_or_a_default(
    measured: float | None, months: int, start: float, hint: str, note: str
):
    fit = found(assets_return=measured, months=months)
    built = plan.build(page(fit), fit, {})

    assert built.knobs.assets_return == pytest.approx(start)
    assert plan.knob_hint("assets_return", page(fit), fit, built, FORMATTER) == hint
    assert note in " ".join(plan.return_note(fit))


@pytest.mark.parametrize(
    ("key", "value", "expected"),
    [
        ("income", 0, 50),
        ("investing", 54, 54),
        ("saving", 46, 46),
        ("years", 10, 23.08),
        ("assets_return", 40, 100),
    ],
    ids=["no change is the middle", "a share", "the other share", "years", "past the end"],
)
def test_where_a_value_sits_along_its_slider(key: str, value: float, expected: float):
    assert plan.mark(plan.knob(key), value) == pytest.approx(expected, abs=0.01)


def test_saving_is_kept_as_investing():
    assert plan.setting("saving", 40) == {"investing": 60}
    assert plan.setting("income", 5) == {"income": 5}
    assert (plan.stored("saving"), plan.stored("years")) == ("investing", "years")
    assert plan.knob("saving") == plan.SAVING


def test_only_sliders_that_were_moved_are_kept_and_junk_is_ignored():
    start = plan.measured(found())

    knobs = plan.with_changes(
        start,
        {
            "income": 12.4,
            "years": 400,
            "inflation": "3",
            "savings_return": float("nan"),
            "nonsense": 1,
            "spending": True,
            "goal_spent": True,
            "goal_to_assets": "yes",
            # Sliders of an earlier plan
            "net_assets": 40,
            "to_goal": 50,
        },
    )

    # A switch is on or off, a slider a number: anything else is left where it started
    assert plan.moved(knobs, start) == {"income": 12.4, "years": 40, "goal_spent": True}
    assert knobs.changed(start)


@pytest.mark.parametrize(
    ("goal", "changes", "summary", "note"),
    [
        (
            Goal("Trip", 7_000_000, 9_000_000),
            {},
            "nothing changes",
            "Its money stays where it is, and what you save stays in savings and cash.",
        ),
        (
            Goal("Trip", 7_000_000, 9_000_000),
            {"goal_spent": True},
            "spent",
            "Once it is reached in Apr 2027: 9,000.00€ leaves net worth. What you save stays "
            "in savings and cash.",
        ),
        (
            Goal("Trip", 7_000_000, 9_000_000),
            {"goal_to_assets": True},
            "then invested",
            "Once it is reached in Apr 2027: 400.00€ a month goes to assets. Its money stays "
            "where it is.",
        ),
        (
            Goal("Trip", 9_500_000, 9_000_000),
            {"goal_spent": True, "goal_to_assets": True},
            "spent · then invested",
            "Now that it is reached: 9,500.00€ leaves net worth, and 400.00€ a month goes to "
            "assets.",
        ),
        (
            Goal("Trip", 0, 900_000_000),
            {"years": 3, "goal_spent": True},
            "spent",
            "Not reached in 3 years: nothing happens yet.",
        ),
    ],
    ids=["both off", "spent", "what you save invested", "both, already reached", "too far"],
)
def test_what_comes_after_the_goal_is_said_in_the_plans_own_figures(
    goal: Goal, changes: dict[str, object], summary: str, note: str
):
    where = page(goal=goal)
    built = plan.build(where, found(), changes)

    assert plan.after_summary(built) == summary
    assert plan.after_note(where, built, FORMATTER) == note


def test_the_sliders_change_what_a_month_looks_like():
    fit = found()

    yours = plan.assumptions(fit, replace(plan.measured(fit), investing=50, income=10))

    # 4,400 in and 3,000 out leave 1,400: half of it is invested, 700 of what comes in
    assert (yours.income, yours.into_assets, yours.from_assets) == (
        4_400_000,
        pytest.approx(700_000),
        0,
    )
    # The rest goes to savings and cash as it was measured, and the goal fills from all of it
    assert yours.stays == pytest.approx(700_000)
    assert (yours.to_savings, yours.to_goal) == (0.3, 1)

    short = plan.assumptions(fit, replace(plan.measured(fit), spending=50))

    # 4,500 spent of 4,000: nothing is left over to invest, the 500 short come out of cash
    assert (short.to_assets, short.from_assets) == (0, 0)
    assert short.stays == pytest.approx(-500_000)


def test_what_is_left_over_is_said_next_to_its_split():
    fit = found()

    assert plan.left_note(plan.build(page(fit), fit, {}), FORMATTER) == "1,000.00€ a month"
    assert plan.left_note(plan.build(page(fit), fit, {"spending": 50}), FORMATTER) == (
        "-500.00€ a month, made up from cash"
    )


@pytest.mark.parametrize(
    ("said", "was", "verdict"),
    [
        (100_000_000, 104_900_000, "It was 104,900.00€, 4.9% more."),
        (100_000_000, 88_000_000, "It was 88,000.00€, 12.0% less."),
        (100_000_000, 100_300_000, "It was 100,300.00€, about that."),
    ],
    ids=["it did better", "it did worse", "close enough"],
)
def test_the_check_says_what_the_plan_of_a_year_ago_said_and_what_happened(
    said: int, was: int, verdict: str
):
    check = plan.Check(dt.date(2025, 10, 31), dt.date(2026, 10, 31), said, was)

    assert plan.check_note(check, FORMATTER) == (
        "Checked against your past: measured up to Oct 2025, this plan said 100,000.00€ "
        f"for Oct 2026. {verdict}"
    )


def test_inflation_and_how_far_it_looks_do_not_make_another_plan():
    start = plan.measured(found())

    assert not replace(start, inflation=4, years=30).changed(start)
    assert replace(start, spending=-5).changed(start)


@pytest.mark.parametrize(
    ("goal", "changes", "value", "hint"),
    [
        (None, {}, "—", "add a balance target to a category in YNAB"),
        (Goal("Trip", 9_000_000, 9_000_000), {}, "reached", "Trip · 9,000.00€"),
        # All of the 400 saved a month for 2,000: five months at the soonest, a little
        # faster with prices rising. YNAB's date is weighed against its pace, in its card
        (
            Goal("Trip", 7_000_000, 9_000_000, dt.date(2027, 1, 31)),
            {},
            "Apr 2027",
            "Trip · 9,000.00€ · at the soonest",
        ),
        (Goal("Trip", 0, 900_000_000), {"years": 3}, "not in 3 years", "Trip · 900,000.00€"),
    ],
    ids=["no goal", "it holds its target", "at the soonest", "too far"],
)
def test_the_goals_tile_says_when_at_the_soonest(
    goal: Goal | None, changes: dict[str, object], value: str, hint: str
):
    where = page(goal=goal)
    built = plan.build(where, found(), changes)

    assert plan.goal_value(where, built) == value
    assert plan.goal_hint(where, built, FORMATTER) == hint


def test_the_goals_chart_looks_a_year_past_the_slower_plan():
    where = page(goal=Goal("Trip", 7_000_000, 9_000_000))
    fit = found()

    # Five months as measured, saving 400 a month; saving 100, twenty
    assert plan.goal_months(plan.build(where, fit, {})) == 17
    assert plan.goal_months(plan.build(where, fit, {"investing": 90})) == 32
    # A plan that never gets there shows all of it
    assert plan.goal_months(plan.build(where, fit, {"investing": 100})) == 120


@pytest.mark.parametrize(
    ("goal", "changes", "line"),
    [
        (None, {}, ""),
        (Goal("Trip", 9_000_000, 9_000_000), {}, "Trip holds its 9,000.00€"),
        # 400 saved a month for 2,000: five months, a little faster with prices rising
        (
            Goal("Trip", 7_000_000, 9_000_000),
            {},
            "Trip gets to 9,000.00€ in Apr 2027 if all you save goes to it",
        ),
        (
            Goal("Trip", 7_000_000, 9_000_000),
            {"investing": 100},
            "Nothing is saved: Trip stays at 7,000.00€",
        ),
        (
            Goal("Trip", 0, 900_000_000),
            {"years": 3},
            "Trip does not get to 900,000.00€ in 3 years",
        ),
    ],
    ids=["no goal", "reached", "on its way", "nothing saved", "too far"],
)
def test_under_saving_the_goal_says_when_all_that_is_saved_fills_it(
    goal: Goal | None, changes: dict[str, object], line: str
):
    where = page(goal=goal)

    assert plan.goal_line(where, plan.build(where, found(), changes), FORMATTER) == line


@pytest.mark.parametrize(
    ("goal", "pace", "changes", "note"),
    [
        (None, 400_000, {}, ""),
        (Goal("Trip", 9_000_000, 9_000_000), 400_000, {}, ""),
        # 2,000 to go at 400 a month: five months
        (
            Goal("Trip", 7_000_000, 9_000_000),
            400_000,
            {},
            "It grew by 400.00€ a month: at that pace, Apr 2027",
        ),
        # 2,100 to go: a sixth month for the last 100
        (
            Goal("Trip", 7_000_000, 9_100_000),
            400_000,
            {},
            "It grew by 400.00€ a month: at that pace, May 2027",
        ),
        (
            Goal("Trip", 0, 900_000_000),
            400_000,
            {"years": 3},
            "It grew by 400.00€ a month: at that pace, not in 3 years",
        ),
        # Against YNAB's date for its target, at that pace
        (
            Goal("Trip", 7_000_000, 9_000_000, dt.date(2027, 6, 1)),
            400_000,
            {},
            "It grew by 400.00€ a month: at that pace, Apr 2027, 2 months early",
        ),
        (
            Goal("Trip", 7_000_000, 9_000_000, dt.date(2027, 1, 31)),
            400_000,
            {},
            "It grew by 400.00€ a month: at that pace, Apr 2027, 3 months late",
        ),
        (
            Goal("Trip", 7_000_000, 9_000_000, dt.date(2027, 4, 30)),
            400_000,
            {},
            "It grew by 400.00€ a month: at that pace, Apr 2027, on its date",
        ),
        (Goal("Trip", 7_000_000, 9_000_000), None, {}, "How fast it grows is not measured yet"),
        (Goal("Trip", 7_000_000, 9_000_000), 0, {}, "It did not grow over the months measured"),
        (
            Goal("Trip", 7_000_000, 9_000_000),
            -50_000,
            {},
            "It did not grow over the months measured",
        ),
    ],
    ids=[
        "no goal",
        "reached",
        "five months",
        "rounded up",
        "too far",
        "before its date",
        "after its date",
        "on its date",
        "not yet",
        "flat",
        "down",
    ],
)
def test_the_goals_card_says_when_it_gets_there_at_the_pace_it_grew(
    goal: Goal | None, pace: float | None, changes: dict[str, object], note: str
):
    fit = replace(found(), goal_pace=pace)
    where = page(fit, goal)

    assert plan.pace_note(where, fit, plan.build(where, fit, changes), FORMATTER) == note


def test_the_check_is_the_plan_the_page_draws_not_the_months_as_measured():
    # 300 a month came out of assets: the page plans none taken out, and so does the check
    fit = found(to_assets=0, from_assets=300_000)
    position = Position(10_000_000, 20_000_000, 30_000_000)
    drawn = plan.assumptions(fit, plan.measured(fit))

    said = plan.said(position, fit)

    assert said == project(position, drawn, plan.CHECK_MONTHS).end.total
    assert said != project(position, fit.assumptions, plan.CHECK_MONTHS).end.total


def test_investing_and_saving_add_up_to_what_is_left_over_as_it_reads():
    # 1,000.01 left over, half invested: 500.005 each would both read 500.01
    fit = found(spending=2_999_990)
    built = plan.build(page(fit), fit, {"investing": 50})

    amounts = {
        key: next(f for f in figures.figures(key, built, fit, FORMATTER) if f.unit == "money")
        for key in ("investing", "saving")
    }

    assert plan.left_note(built, FORMATTER) == "1,000.01€ a month"
    assert (amounts["investing"].text, amounts["saving"].text) == ("500.01€", "500.00€")
    # Its field starts on the figure as it reads
    assert figures.draft(amounts["saving"], FORMATTER.currency_format) == "500.00"


def test_less_than_a_cent_left_over_is_nothing_to_split():
    fit = found(spending=3_999_999.7)
    built = plan.build(page(fit), fit, {})

    money = next(
        f for f in figures.figures("investing", built, fit, FORMATTER) if f.unit == "money"
    )

    assert built.start.investing == 0
    assert plan.left_note(built, FORMATTER) == "0.00€ a month"
    assert not money.editable


def test_a_timeline_joins_what_was_with_what_is_planned():
    where = replace(
        page(),
        past=(plan.Past(dt.date(2026, 9, 30), 1, 2, 3), plan.Past(dt.date(2026, 10, 31), 1, 2, 4)),
    )
    line = plan.timeline(where, plan.build(where, found(), {"years": 1}).plan)

    assert line.days[:4] == (
        dt.date(2026, 9, 30),
        dt.date(2026, 10, 31),
        TODAY,
        dt.date(2026, 12, 11),
    )
    assert line.behind([6, 7, 8])[:4] == [6, 7, 8, None]
    assert line.ahead([8, 9])[:4] == [None, None, 8, 9]
    short = line.until(1)
    assert short.days[-1] == dt.date(2026, 12, 11)
    assert short.ahead([8, 9, 10]) == [None, None, 8, 9]


def test_the_end_is_compared_with_what_was_measured_once_the_plan_differs():
    where = page()
    same = plan.build(where, found(), {"years": 20})
    other = plan.build(where, found(), {"spending": -10})

    assert plan.end_hint(where, same, True, FORMATTER) == "60,000.00€ today"
    hint = plan.end_hint(where, other, True, FORMATTER)
    assert hint.startswith("+") and hint.endswith("against what was measured")


# ---- typed figures ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("key", "unit", "text", "expected"),
    [
        ("income", "money", "4,400", 10),
        ("income", "money", "4,400.00€", 10),
        ("income", "percent", "+10%", 10),
        ("income", "money", "10 %", 10),
        ("income", "money", "1,000", "Between 2,000.00€ and 6,000.00€"),
        ("spending", "percent", "−5%", -5),
        # 1,000 is left over of the 4,000 that come in
        ("investing", "money", "500", 50),
        ("investing", "percent", "50", 50),
        ("investing", "money", "1,000", 100),
        ("investing", "money", "1,100", "Between 0.00€ and 1,000.00€"),
        ("investing", "money", "-500", "Between 0.00€ and 1,000.00€"),
        ("investing", "percent", "150%", "Between 0% and 100%"),
        # What was measured, typed again, is where the slider started
        ("investing", "money", "600.00", 60),
        # Saving is kept as investing: what it leaves of the 1,000
        ("saving", "percent", "40%", 60),
        ("saving", "money", "300", 70),
        ("saving", "money", "1,000", 0),
        ("saving", "money", "1,100", "Between 0.00€ and 1,000.00€"),
        ("assets_return", "percent", "7.25", 7.3),
        # Commas are not the decimals of this budget
        ("assets_return", "percent", "7,25", "Not a number"),
        ("investing", "money", "−500", "Between 0.00€ and 1,000.00€"),
        ("investing", "percent", "-0.4", 0),
        ("assets_return", "percent", "20", "Between −5.0% and 15.0%"),
        ("years", "years", "25.6", 26),
        ("years", "years", "10%", "Type it without %"),
        ("years", "years", "5²", "Not a number"),
        ("years", "years", "1" * 30, "Between 1 year and 40 years"),
        ("years", "years", "1" * 400, "Not a number"),
        ("income", "percent", "1" * 400, "Not a number"),
        ("income", "money", "1" * 30, "Not a number"),
        ("income", "money", "lots", "Not a number"),
        ("income", "percent", "1.2.3", "Not a number"),
    ],
)
def test_a_typed_figure_puts_its_slider_where_it_makes_that_figure(
    key: str, unit: figures.Unit, text: str, expected: float | str
):
    fit = found()
    built = plan.build(page(fit), fit, {})

    read = figures.read(key, unit, text, built, fit, FORMATTER)

    assert read == (
        expected if isinstance(expected, str) else {plan.stored(key): pytest.approx(expected)}
    )


@pytest.mark.parametrize(
    ("key", "unit", "text", "expected"),
    [
        # Past the end farthest from zero, no more digits bring it back
        ("income", "money", "7,000", "Between 2,000.00€ and 6,000.00€"),
        ("investing", "money", "1,100", "Between 0.00€ and 1,000.00€"),
        # Nothing below nothing: a minus is wrong at once
        ("investing", "money", "-5", "Between 0.00€ and 1,000.00€"),
        ("saving", "percent", "-1", "Between 0% and 100%"),
        ("assets_return", "percent", "20", "Between −5.0% and 15.0%"),
        ("years", "years", "10%", "Type it without %"),
        ("income", "money", "lots", "Not a number"),
        ("income", "percent", "5²", "Not a number"),
        # On the way to 4,400 or to 12: not wrong yet
        ("income", "money", "4", ""),
        ("years", "years", "0", ""),
        ("income", "money", "", ""),
        ("income", "money", "−", ""),
        ("saving", "money", "-", ""),
        ("income", "money", "4,", ""),
        ("income", "money", "€", ""),
        ("income", "money", "4,400", ""),
    ],
)
def test_what_no_more_typing_can_put_right_is_said_at_once(
    key: str, unit: figures.Unit, text: str, expected: str
):
    fit = found()
    built = plan.build(page(fit), fit, {})

    assert figures.check(key, unit, text, built, fit, FORMATTER) == expected


def test_what_was_measured_typed_again_is_no_change():
    fit = found(to_assets=0.1049)
    built = plan.build(page(fit), fit, {})

    # 419.60€ and 580.40€ show next to the sliders; typed, either is the start, not a
    # slider moved
    assert [f.text for f in figures.figures("investing", built, fit, FORMATTER)] == [
        "419.60€",
        "42%",
    ]
    assert [f.text for f in figures.figures("saving", built, fit, FORMATTER)] == [
        "580.40€",
        "58%",
    ]
    start = {"investing": built.start.investing}
    assert figures.read("investing", "money", "419.60", built, fit, FORMATTER) == start
    assert figures.read("saving", "money", "580.40", built, fit, FORMATTER) == start


def test_with_nothing_left_over_the_split_is_typed_as_shares_alone():
    # All that comes in is spent: the amounts are nothing whatever the split
    fit = found(spending=4_000_000)
    built = plan.build(page(fit), fit, {})

    shown = {f.unit: f for f in figures.figures("investing", built, fit, FORMATTER)}

    assert shown["money"].text == "0.00€"
    assert not shown["money"].editable
    assert figures.read("investing", "money", "100", built, fit, FORMATTER) == "Not a number"
    # The split is still there for when something is left over
    assert shown["percent"].editable
    assert figures.read("investing", "percent", "30", built, fit, FORMATTER) == {"investing": 30}


def test_less_than_half_a_point_off_reads_as_the_amount_alone():
    fit = found()
    built = plan.build(page(fit), fit, {"income": 0.3})

    assert [f.text for f in figures.figures("income", built, fit, FORMATTER)] == ["4,012.00€", ""]


def test_a_budget_with_comma_decimals_reads_them_in_percentages_and_amounts():
    euros = Formatter(
        "DD/MM/YYYY",
        FORMATTER.currency_format.model_copy(
            update={"decimal_separator": ",", "group_separator": "."}
        ),
    )
    fit = found()
    built = plan.build(page(fit), fit, {})

    assert figures.read("assets_return", "percent", "7,25", built, fit, euros) == {
        "assets_return": pytest.approx(7.3)
    }
    assert figures.read("income", "money", "4.400,00", built, fit, euros) == {
        "income": pytest.approx(10)
    }
