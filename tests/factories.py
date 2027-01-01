# type: ignore
import datetime as dt
import uuid

import factory
from factory.base import Factory
from ynab import (
    Account,
    Category,
    CategoryGroupWithCategories,
    DateFormat,
    Payee,
    PayeeCategorization,
    PlanDetail,
    PlanSummary,
    ScheduledTransactionDetail,
    SubTransaction,
    TransactionClearedStatus,
    TransactionDetail,
)
from ynab import CurrencyFormat as SdkCurrencyFormat

from ynab_unlinked.buckets import Bucket
from ynab_unlinked.config.models.v2 import CurrencyFormat
from ynab_unlinked.core.balances import AccountBalance
from ynab_unlinked.core.importing import ImportRow
from ynab_unlinked.models import PendingImport, Transaction
from ynab_unlinked.store import StoredAccount, StoredTransaction

# Matches the `today` fixture so factory built objects line up with frozen time
DEFAULT_DATE = dt.date(2025, 5, 15)


class CurrencyFormatFactory(Factory):
    class Meta:
        model = CurrencyFormat

    iso_code = "EUR"
    decimal_digits = 2
    decimal_separator = "."
    symbol_first = False
    group_separator = ","
    currency_symbol = "€"
    display_symbol = True


class TransactionFactory(Factory):
    class Meta:
        model = Transaction

    date = DEFAULT_DATE
    payee = "Mercadona"
    amount = -10.0


class PendingImportFactory(Factory):
    """A transaction paired with the ids YNAB recognises it by.

    The ids are set literally so a test can pin what the client forwards without depending on
    how `assign_import_ids` derives them.
    """

    class Meta:
        model = PendingImport

    class Params:
        date = DEFAULT_DATE
        payee = "Mercadona"
        amount = -10.0

    transaction = factory.LazyAttribute(
        lambda o: TransactionFactory(date=o.date, payee=o.payee, amount=o.amount)
    )
    import_id = factory.LazyAttribute(
        lambda o: f"YNAB:{round(o.transaction.amount * 1000)}:{o.transaction.date:%Y-%m-%d}:1"
    )
    legacy_import_id = "0" * 30


class ImportRowFactory(Factory):
    """A row of an import plan, new to YNAB unless `already_imported` says otherwise."""

    class Meta:
        model = ImportRow

    class Params:
        date = DEFAULT_DATE
        payee = "Mercadona"
        amount = -10.0

    transaction = factory.LazyAttribute(
        lambda o: TransactionFactory(date=o.date, payee=o.payee, amount=o.amount)
    )
    import_id = factory.LazyAttribute(
        lambda o: f"YNAB:{round(o.transaction.amount * 1000)}:{o.transaction.date:%Y-%m-%d}:1"
    )
    already_imported = False


class TransactionDetailFactory(Factory):
    """A transaction as YNAB returns it. `amount` is in milliunits, not currency units."""

    class Meta:
        model = TransactionDetail

    id = "ynab-1"
    var_date = DEFAULT_DATE
    amount = -10000
    cleared = TransactionClearedStatus.CLEARED
    approved = True
    account_id = uuid.UUID(int=1)
    account_name = "Checking"
    deleted = False
    payee_name = "Mercadona"
    payee_id = None
    import_id = None
    subtransactions = factory.LazyFunction(list)


class ScheduledTransactionFactory(Factory):
    """A one-off scheduled transaction as YNAB lists it. `amount` in milliunits."""

    class Meta:
        model = ScheduledTransactionDetail

    id = factory.Sequence(lambda n: uuid.UUID(int=500 + n))
    date_next = DEFAULT_DATE
    date_first = factory.SelfAttribute("date_next")
    frequency = "never"
    amount = -10000
    account_id = uuid.UUID(int=10)
    account_name = "Checking"
    transfer_account_id = None
    payee_name = "Landlord"
    deleted = False
    subtransactions = factory.LazyFunction(list)


class PayeeFactory(Factory):
    """A payee as YNAB lists it."""

    class Meta:
        model = Payee

    id = factory.Sequence(lambda n: uuid.UUID(int=2000 + n))
    name = "Mercadona"
    deleted = False
    hidden = False
    categorization = PayeeCategorization.HISTORY
    default_category_id = None


class SubTransactionFactory(Factory):
    """One line of a split transaction as YNAB returns it, inside `TransactionDetailFactory`."""

    class Meta:
        model = SubTransaction

    id = factory.Sequence(lambda n: f"sub-{n}")
    transaction_id = "ynab-1"
    amount = -5000
    deleted = False
    category_id = None
    category_name = None


class CategoryFactory(Factory):
    """A category as YNAB lists it, without a goal."""

    class Meta:
        model = Category

    id = factory.Sequence(lambda n: uuid.UUID(int=1000 + n))
    category_group_id = uuid.UUID(int=900)
    name = factory.Sequence(lambda n: f"Category {n}")
    hidden = False
    internal = False
    budgeted = 0
    activity = 0
    balance = 0
    deleted = False


class CategoryGroupFactory(Factory):
    """A category group as GET /categories returns it, with its categories."""

    class Meta:
        model = CategoryGroupWithCategories

    id = uuid.UUID(int=900)
    name = "Everyday"
    hidden = False
    internal = False
    deleted = False
    categories = factory.LazyFunction(list)


class StoredTransactionFactory(Factory):
    """A transaction as the budget copy keeps it, in the ...00a account. `amount` in milliunits."""

    class Meta:
        model = StoredTransaction

    id = "t1"
    account_id = "00000000-0000-0000-0000-00000000000a"
    date = DEFAULT_DATE
    amount = -10000
    cleared = TransactionClearedStatus.CLEARED
    approved = False
    deleted = False
    payee_name = "Mercadona"
    category_name = None
    import_id = None
    memo = None
    transfer_account_id = None


class StoredAccountFactory(Factory):
    """An open account as the budget copy keeps it, the ...00a one."""

    class Meta:
        model = StoredAccount

    id = "00000000-0000-0000-0000-00000000000a"
    name = "Checking"
    type = "checking"
    closed = False
    on_budget = True
    balance = 0
    cleared_balance = 0
    uncleared_balance = 0


class AccountFactory(Factory):
    """An open on-budget account. Its id renders as ...00a."""

    class Meta:
        model = Account

    id = uuid.UUID(int=10)
    name = "Checking"
    type = "checking"
    on_budget = True
    closed = False
    balance = 0
    cleared_balance = 0
    uncleared_balance = 0
    transfer_payee_id = uuid.UUID(int=11)
    deleted = False


class SdkCurrencyFormatFactory(Factory):
    """The currency format as the YNAB SDK returns it, not the one stored in the config."""

    class Meta:
        model = SdkCurrencyFormat

    iso_code = "EUR"
    decimal_digits = 2
    decimal_separator = "."
    symbol_first = False
    group_separator = ","
    currency_symbol = "€"
    display_symbol = True
    example_format = "€1,234.56"


class PlanDetailFactory(Factory):
    """A budget with all its details, as YNAB returns it. Its id renders as ...001."""

    class Meta:
        model = PlanDetail

    id = uuid.UUID(int=1)
    name = "My Budget"
    date_format = factory.LazyFunction(lambda: DateFormat(format="DD/MM/YYYY"))
    currency_format = factory.SubFactory(SdkCurrencyFormatFactory)


class PlanSummaryFactory(Factory):
    """A budget as YNAB lists it, with its accounts. Its id matches `PlanDetailFactory`."""

    class Meta:
        model = PlanSummary

    id = uuid.UUID(int=1)
    name = "My Budget"
    currency_format = factory.SubFactory(SdkCurrencyFormatFactory)
    accounts = factory.LazyFunction(lambda: [AccountFactory()])


class AccountBalanceFactory(Factory):
    """A net worth balance in milliunits. Pass `bucket` for anything but a cash account."""

    class Meta:
        model = AccountBalance

    id = factory.Sequence(lambda n: f"account-{n}")
    name = factory.LazyAttribute(lambda o: o.id.title())
    bucket = Bucket.CASH
    balance = 0
