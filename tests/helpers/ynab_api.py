import datetime as dt
import json
from collections.abc import Callable, Sequence
from unittest.mock import MagicMock

from ynab import (
    Account,
    ApiException,
    CategoriesResponse,
    CategoriesResponseData,
    Category,
    MonthDetail,
    MonthDetailResponse,
    MonthDetailResponseData,
    MonthSummariesResponse,
    MonthSummariesResponseData,
    PatchTransactionsWrapper,
    Payee,
    PayeesResponse,
    PayeesResponseData,
    PostScheduledTransactionWrapper,
    PostTransactionsWrapper,
    SaveTransactionsResponse,
    SaveTransactionsResponseData,
    ScheduledTransactionDetail,
    TransactionDetail,
    TransactionsResponse,
    TransactionsResponseData,
)

from tests.factories import TransactionDetailFactory
from ynab_unlinked.ynab_api.client import Client, SupportedApisNames


def month_response(month: dt.date, categories: list[Category] | None = None) -> MonthDetailResponse:
    """What YNAB answers for one month: its categories as they stood in it."""
    detail = MonthDetail(
        month=month,
        income=0,
        budgeted=0,
        activity=0,
        to_be_budgeted=0,
        deleted=False,
        categories=categories or [],
    )
    return MonthDetailResponse(data=MonthDetailResponseData(month=detail))


FUTURE_DATE = "date must not be in the future or over 5 years ago"
"""What YNAB says of a transaction dated after today."""


def ynab_error(detail: str, status: int = 400, reason: str = "Bad Request") -> ApiException:
    """YNAB refusing a request, with the body it explains itself in."""
    body = {"error": {"id": str(status), "name": "bad_request", "detail": detail}}
    return ApiException(status=status, reason=reason, body=json.dumps(body))


class YnabClientStub(Client):
    def __init__(self, *args, **kwargs):
        self.registry: dict[SupportedApisNames, MagicMock] = {}
        super().__init__(*args, **kwargs)

    def api(self, api_name: SupportedApisNames) -> MagicMock:
        registered_mock = self.registry.get(api_name)

        if registered_mock is None:
            registered_mock = MagicMock(spec=self._apis.get(api_name))
            if api_name == "categories":
                # Every sync reads the categories: a budget without any unless a test says so
                registered_mock.get_categories.return_value = CategoriesResponse(
                    data=CategoriesResponseData(category_groups=[], server_knowledge=0)
                )
            if api_name == "payees":
                registered_mock.get_payees.return_value = PayeesResponse(
                    data=PayeesResponseData(payees=[], server_knowledge=0)
                )
            if api_name == "months":
                registered_mock.get_plan_months.return_value = MonthSummariesResponse(
                    data=MonthSummariesResponseData(months=[], server_knowledge=0)
                )
                # A sync asks for each past month it lists: without categories unless a test
                # says so
                registered_mock.get_plan_month.side_effect = lambda _, month: month_response(month)
            if api_name == "scheduled":
                # Every import reads them: none unless a test says so (`answer_scheduled`)
                listing = registered_mock.get_scheduled_transactions.return_value
                listing.data.scheduled_transactions = []
            self.registry[api_name] = registered_mock

        return registered_mock

    def budget(self) -> MagicMock:
        return self.registry.get("budget")

    def answer_accounts(self, *accounts: Account) -> None:
        """The accounts of the budget YNAB lists. `yul load` checks the saved one is open."""
        self.api("accounts").get_accounts.return_value.data.accounts = list(accounts)

    def answer_scheduled(self, *scheduled: ScheduledTransactionDetail) -> None:
        """The scheduled transactions of the budget that YNAB lists."""
        listing = self.api("scheduled").get_scheduled_transactions.return_value
        listing.data.scheduled_transactions = list(scheduled)

    def refuse_future_dates(self, today: dt.date) -> None:
        """Answer creating transactions as YNAB does when one is dated after `today`: it
        refuses the whole request. Scheduling keeps working, unless `fail_scheduling` is used."""

        def create(budget_id: str, data: PostTransactionsWrapper) -> MagicMock:
            for index, transaction in enumerate(data.transactions or []):
                if transaction.var_date > today:
                    raise ynab_error(f"{FUTURE_DATE} (index: {index})")
            return MagicMock(data=MagicMock(duplicate_import_ids=[], transactions=[]))

        self.api("transactions").create_transaction.side_effect = create

    def fail_scheduling(self, fail: Callable[[str], Exception | None]) -> None:
        """Scheduling a transaction raises what `fail` gives for its payee, if anything."""

        def create(budget_id: str, data: PostScheduledTransactionWrapper) -> MagicMock:
            if (error := fail(data.scheduled_transaction.payee_name or "")) is not None:
                raise error
            return MagicMock()

        self.api("scheduled").create_scheduled_transaction.side_effect = create

    def scheduled_payees(self) -> Sequence[tuple[dt.date, str, int]]:
        """(date, payee, milliunits) of every scheduled transaction sent to YNAB."""
        calls = self.api("scheduled").create_scheduled_transaction.call_args_list
        sent = [call.kwargs["data"].scheduled_transaction for call in calls]
        return [(s.var_date, s.payee_name, s.amount) for s in sent]

    def refuse_import_ids(self, *import_ids: str) -> None:
        """Answer creating transactions as YNAB does, which never takes an import id twice.

        A sent row is not created, and comes back in `duplicate_import_ids`, when YNAB had
        its import id before:

        - one of `import_ids`, in any account: a transaction imported once and deleted in
          YNAB since, whose id YNAB keeps for good;
        - an id an earlier request of the test created in the same account: YNAB holds that
          transaction, as when two files of one import share a row.

        The other rows are created, and remembered. Only ids that were sent come back.
        """
        refused = frozenset(import_ids)
        held: dict[str, set[str | None]] = {}

        def create(budget_id: str, data: PostTransactionsWrapper) -> SaveTransactionsResponse:
            created: list[TransactionDetail] = []
            duplicates: list[str] = []
            for t in data.transactions or []:
                in_account = held.setdefault(str(t.account_id), set())
                if t.import_id in refused or t.import_id in in_account:
                    duplicates.append(t.import_id)
                    continue
                if t.import_id is not None:
                    in_account.add(t.import_id)
                created.append(
                    TransactionDetailFactory(
                        id=f"created-{t.import_id}",
                        import_id=t.import_id,
                        account_id=t.account_id,
                        var_date=t.var_date,
                        amount=t.amount,
                        payee_name=t.payee_name,
                        cleared=t.cleared,
                        approved=t.approved,
                    )
                )
            return SaveTransactionsResponse(
                data=SaveTransactionsResponseData(
                    transaction_ids=[t.id for t in created],
                    transactions=created,
                    duplicate_import_ids=duplicates,
                    server_knowledge=0,
                )
            )

        self.api("transactions").create_transaction.side_effect = create

    def update_silently(self, transactions: Sequence[TransactionDetail]) -> None:
        """Answer updating `transactions` as YNAB does for a split adding up to zero.

        The update applies, its answer says so and listing the budget since a date has it, but
        no delta ever brings the transaction again: from now on every delta is empty. To
        change one as if in YNAB itself, update it through a `Client`, not through yul.
        """
        held = {t.id: t for t in transactions}
        api = self.api("transactions")

        def listing(
            plan_id: str,
            since_date: dt.date | None = None,
            last_knowledge_of_server: int | None = None,
        ) -> TransactionsResponse:
            found = [] if since_date is None else held.values()
            return TransactionsResponse(
                data=TransactionsResponseData(
                    transactions=[t for t in found if t.var_date >= since_date], server_knowledge=2
                )
            )

        def update(plan_id: str, data: PatchTransactionsWrapper) -> SaveTransactionsResponse:
            ids = [sent.id for sent in data.transactions if sent.id is not None]
            for sent in data.transactions:
                held[sent.id] = held[sent.id].model_copy(update={"cleared": sent.cleared})
            return SaveTransactionsResponse(
                data=SaveTransactionsResponseData(
                    transaction_ids=ids,
                    transactions=[held[id_] for id_ in ids],
                    server_knowledge=2,
                )
            )

        api.get_transactions.side_effect = listing
        api.update_transactions.side_effect = update

    def answer_payees(self, *payees: Payee) -> None:
        """The payees of the budget YNAB lists: none unless a test says so."""
        self.api("payees").get_payees.return_value = PayeesResponse(
            data=PayeesResponseData(payees=list(payees), server_knowledge=0)
        )

    def accounts(self) -> MagicMock:
        return self.registry.get("accounts")

    def transactions(self) -> MagicMock:
        return self.registry.get("transactions")
