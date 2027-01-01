import datetime as dt
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any, Literal, Protocol, TypedDict, overload
from uuid import UUID

from ynab import (
    Account,
    AccountsApi,
    ApiClient,
    ApiException,
    CategoriesApi,
    CategoryGroupWithCategories,
    Configuration,
    MonthDetail,
    MonthsApi,
    MonthSummary,
    NewTransaction,
    PatchTransactionsWrapper,
    Payee,
    PayeesApi,
    PlanDetail,
    PlansApi,
    PlanSummary,
    PostScheduledTransactionWrapper,
    PostTransactionsWrapper,
    SaveScheduledTransaction,
    SaveTransactionWithIdOrImportId,
    ScheduledTransactionDetail,
    ScheduledTransactionFrequency,
    ScheduledTransactionsApi,
    TransactionClearedStatus,
    TransactionDetail,
    TransactionsApi,
)
from ynab.rest import RESTResponse

from ynab_unlinked.models import PendingImport, Transaction, milliunits

from .errors import api_status

NOT_FOUND_STATUS = 404

PAYEE_NAME_LIMIT = 200
"""The longest payee name YNAB accepts. A longer one would fail the whole file's import."""

FULL_SYNC_SINCE = dt.date(1900, 1, 1)
"""The `since_date` that asks for every transaction. YNAB's get_transactions defaults to about
one year ago when none is given."""


REQUEST_TIMEOUT: tuple[float, float] = (10, 60)
"""Seconds to connect to YNAB and to wait for each part of its answer. Without one, a stalled
connection would hang `yul load` and the app's sync forever."""


@dataclass(frozen=True)
class Created:
    """YNAB's answer to `Client.create_transactions`."""

    transactions: tuple[TransactionDetail, ...] = ()
    """The transactions it created, with their ids."""
    duplicate_import_ids: tuple[str, ...] = ()
    """The import ids it already had: those rows were not created."""


class _TimedApiClient(ApiClient):
    """The SDK's client with `REQUEST_TIMEOUT` on every request that names none.

    Every endpoint method of the SDK goes through `call_api`, so no call of `Client` can be
    made without a timeout.
    """

    def call_api(
        self,
        method: Any,
        url: Any,
        header_params: Any = None,
        body: Any = None,
        post_params: Any = None,
        _request_timeout: Any = None,
    ) -> RESTResponse:
        # The SDK leaves the parameters of `call_api` untyped
        return super().call_api(
            method,
            url,
            header_params,
            body,
            post_params,
            REQUEST_TIMEOUT if _request_timeout is None else _request_timeout,
        )


class ApisType(TypedDict):
    budget: type[PlansApi]
    accounts: type[AccountsApi]
    categories: type[CategoriesApi]
    months: type[MonthsApi]
    payees: type[PayeesApi]
    transactions: type[TransactionsApi]
    scheduled: type[ScheduledTransactionsApi]


SupportedApisType = (
    PlansApi
    | AccountsApi
    | CategoriesApi
    | MonthsApi
    | PayeesApi
    | TransactionsApi
    | ScheduledTransactionsApi
)
SupportedApisNames = Literal[
    "budget", "accounts", "categories", "months", "payees", "transactions", "scheduled"
]


class BalanceAdjustment(Protocol):
    """What the client needs from `core.balances.Adjustment`, without importing core."""

    @property
    def account_id(self) -> str: ...

    @property
    def amount(self) -> int: ...


class Client:
    def __init__(self, api_key: str):
        self.api_key = api_key
        self.__client = _TimedApiClient(Configuration(access_token=api_key))
        self._apis: ApisType = {
            "budget": PlansApi,
            "accounts": AccountsApi,
            "categories": CategoriesApi,
            "months": MonthsApi,
            "payees": PayeesApi,
            "transactions": TransactionsApi,
            "scheduled": ScheduledTransactionsApi,
        }

    @overload
    def api(self, api_name: Literal["budget"]) -> PlansApi: ...

    @overload
    def api(self, api_name: Literal["accounts"]) -> AccountsApi: ...

    @overload
    def api(self, api_name: Literal["categories"]) -> CategoriesApi: ...

    @overload
    def api(self, api_name: Literal["months"]) -> MonthsApi: ...

    @overload
    def api(self, api_name: Literal["payees"]) -> PayeesApi: ...

    @overload
    def api(self, api_name: Literal["transactions"]) -> TransactionsApi: ...

    @overload
    def api(self, api_name: Literal["scheduled"]) -> ScheduledTransactionsApi: ...

    def api(self, api_name: SupportedApisNames) -> SupportedApisType:
        if (api := self._apis.get(api_name)) is None:
            raise ValueError(f"The api {api_name!r} is not supported")

        return api(self.__client)

    def budgets(self, include_accounts: bool = False) -> list[PlanSummary]:
        api = self.api("budget")
        response = api.get_plans(include_accounts=include_accounts)
        return response.data.plans

    def budget(self, budget_id: str) -> PlanDetail:
        api = self.api("budget")
        response = api.get_plan_by_id(plan_id=budget_id)
        return response.data.plan

    def accounts(self, budget_id: str) -> list[Account]:
        api = self.api("accounts")
        response = api.get_accounts(budget_id)
        return response.data.accounts

    def categories(self, budget_id: str) -> list[CategoryGroupWithCategories]:
        """Every category group of the budget with its categories, in the budget's order.

        Balances are those of the current month. Deleted groups and categories are only sent
        by delta requests, so none come back here.
        """
        api = self.api("categories")
        response = api.get_categories(budget_id)
        return response.data.category_groups

    def payees(self, budget_id: str) -> list[Payee]:
        """Every payee of the budget, the ones of transfers ("Transfer : Savings") included."""
        api = self.api("payees")
        response = api.get_payees(budget_id)
        return response.data.payees

    def months(self, budget_id: str) -> list[MonthSummary]:
        """Every month of the budget with its note and YNAB's totals; deleted ones left out."""
        api = self.api("months")
        response = api.get_plan_months(budget_id)
        return [month for month in response.data.months if not month.deleted]

    def month(self, budget_id: str, month: dt.date) -> MonthDetail:
        """One month of the budget (its first day) with every category as it stood in it:
        what was assigned, its activity and what it held at the end."""
        api = self.api("months")
        response = api.get_plan_month(budget_id, month)
        return response.data.month

    def transactions(
        self,
        budget_id: str,
        account_id: str | None = None,
        since_date: dt.datetime | dt.date | None = None,
    ) -> list[TransactionDetail]:
        api = self.api("transactions")

        if since_date is not None and isinstance(since_date, dt.datetime):
            since_date = since_date.replace(hour=0, minute=0, second=0, microsecond=0)

        if account_id:
            response = api.get_transactions_by_account(
                plan_id=budget_id,
                account_id=account_id,
                since_date=since_date,
            )
        else:
            response = api.get_transactions(
                plan_id=budget_id,
                since_date=since_date,
            )

        return response.data.transactions

    def create_transactions(
        self,
        budget_id: str,
        account_id: str,
        transactions: list[PendingImport],
        cleared: TransactionClearedStatus = TransactionClearedStatus.CLEARED,
    ) -> Created:
        """Import the transactions: the ones YNAB created and the import ids it rejected."""
        if not transactions:
            return Created()

        api = self.api("transactions")

        account_uuid = UUID(account_id)
        transactions_to_create = [
            NewTransaction(
                account_id=account_uuid,
                date=pending.transaction.date,
                payee_name=pending.transaction.payee[:PAYEE_NAME_LIMIT],
                cleared=cleared,
                amount=milliunits(pending.transaction.amount),
                approved=False,
                import_id=pending.import_id,
            )
            for pending in transactions
        ]

        response = api.create_transaction(
            budget_id,
            data=PostTransactionsWrapper(transactions=transactions_to_create),
        )

        return Created(
            transactions=tuple(response.data.transactions or ()),
            duplicate_import_ids=tuple(response.data.duplicate_import_ids or ()),
        )

    def scheduled_transactions(self, budget_id: str) -> list[ScheduledTransactionDetail]:
        """The scheduled transactions of the budget YNAB has not entered yet, recurring ones
        on their next date. A transfer is listed once, from the account it leaves."""
        api = self.api("scheduled")
        response = api.get_scheduled_transactions(budget_id)
        return [s for s in response.data.scheduled_transactions if not s.deleted]

    def schedule_transaction(
        self, budget_id: str, account_id: str, transaction: Transaction
    ) -> None:
        """Create a one-off scheduled transaction on the transaction's own date.

        It takes one per request and no import id: YNAB ignores one sent here.
        """
        self.api("scheduled").create_scheduled_transaction(
            budget_id,
            data=PostScheduledTransactionWrapper(
                scheduled_transaction=SaveScheduledTransaction(
                    account_id=UUID(account_id),
                    date=transaction.date,
                    amount=milliunits(transaction.amount),
                    payee_name=transaction.payee[:PAYEE_NAME_LIMIT],
                    frequency=ScheduledTransactionFrequency.NEVER,
                )
            ),
        )

    def update_transactions(
        self, budget_id: str, transaction_ids: Sequence[str], cleared: TransactionClearedStatus
    ) -> list[TransactionDetail]:
        """Set the cleared status of the transactions, and nothing else.

        Returns the transactions as YNAB saved them. A later delta is not sure to bring them:
        YNAB leaves every change to a split adding up to zero out of them.

        Only the id and the status are sent: an account id read earlier could be stale and
        would move a transaction the user moved in YNAB meanwhile back where it was.
        """
        if not transaction_ids:
            return []

        api = self.api("transactions")

        to_update = [
            SaveTransactionWithIdOrImportId(id=transaction_id, cleared=cleared)
            for transaction_id in transaction_ids
        ]
        response = api.update_transactions(
            plan_id=budget_id,
            data=PatchTransactionsWrapper(transactions=to_update),
        )
        return list(response.data.transactions or ())

    def account(self, budget_id: str, account_id: str) -> Account:
        api = self.api("accounts")
        response = api.get_account_by_id(plan_id=budget_id, account_id=UUID(account_id))
        return response.data.account

    def create_adjustments(
        self,
        budget_id: str,
        adjustments: Sequence[BalanceAdjustment],
        memo: str,
        payee: str,
        cleared: TransactionClearedStatus,
        date: dt.date,
    ) -> int:
        """Create one approved transaction per adjustment and return how many YNAB saved."""
        if not adjustments:
            return 0

        api = self.api("transactions")

        # No import id: an adjustment is a user entered transaction
        transactions = [
            NewTransaction(
                account_id=UUID(adjustment.account_id),
                date=date,
                amount=adjustment.amount,
                payee_name=payee,
                memo=memo,
                cleared=cleared,
                approved=True,
            )
            for adjustment in adjustments
        ]

        response = api.create_transaction(
            budget_id,
            data=PostTransactionsWrapper(transactions=transactions),
        )

        return len(response.data.transaction_ids)

    def transactions_with_knowledge(
        self,
        budget_id: str,
        since_date: dt.date | None = None,
    ) -> tuple[list[TransactionDetail], int]:
        """Every transaction of the budget plus the server knowledge to ask for deltas later."""
        api = self.api("transactions")
        response = api.get_transactions(plan_id=budget_id, since_date=since_date)
        return response.data.transactions, response.data.server_knowledge

    def transactions_delta(
        self,
        budget_id: str,
        server_knowledge: int,
    ) -> tuple[list[TransactionDetail], int]:
        """Transactions changed since `server_knowledge`, deleted ones included, and the new knowledge."""
        api = self.api("transactions")
        response = api.get_transactions(
            plan_id=budget_id,
            last_knowledge_of_server=server_knowledge,
        )
        return response.data.transactions, response.data.server_knowledge

    def transaction_exists(self, budget_id: str, transaction_id: str) -> bool:
        """Whether YNAB still has the transaction. Errors other than a 404 propagate."""
        api = self.api("transactions")
        try:
            api.get_transaction_by_id(plan_id=budget_id, transaction_id=transaction_id)
        except ApiException as error:
            if api_status(error) == NOT_FOUND_STATUS:
                return False
            raise
        return True
