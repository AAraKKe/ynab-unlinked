"""What Reconcile shows and writes, worked out without NiceGUI.

The unreconciled transactions of the open accounts, whatever their date, the rows that could
explain a difference with the bank, the words of the card and of a reconcile, and its log entry.
The view (`view`) keeps the selection and draws it.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass, field
from typing import Any

from ynab import TransactionClearedStatus

from ynab_unlinked.config.models.v2 import CurrencyFormat
from ynab_unlinked.core.balances import parse_amount_to_milliunits
from ynab_unlinked.store import Store, StoredAccount, StoredTransaction
from ynab_unlinked.web.wording import plural

LOCK_TIMED_OUT = (
    "YNAB did not answer in time and may have reconciled them anyway. Checking with YNAB now."
)
"""A reconcile that timed out: YNAB may have applied it before the answer was lost."""
UNCLEARED_SKIPPED = "Uncleared rows are skipped. Turn on “include uncleared” to reconcile them too."
RECONCILED_NOTE = "already reconciled"


def gap_candidates(transactions: Sequence[StoredTransaction], difference: int) -> set[str]:
    """Ids of the transactions that would explain `difference` (bank minus cleared balance).

    An uncleared transaction the bank already took moves the cleared balance by its amount; a
    cleared one the bank has not seen yet accounts for minus its amount. Single transactions
    first; only when none matches, every pair whose effects add up to the difference.
    """
    if difference == 0:
        return set()
    effects = [
        (t.id, t.amount if t.cleared is TransactionClearedStatus.UNCLEARED else -t.amount)
        for t in transactions
    ]
    if singles := {id_ for id_, effect in effects if effect == difference}:
        return singles

    pairs: set[str] = set()
    seen: dict[int, list[str]] = {}
    for id_, effect in effects:
        for other in seen.get(difference - effect, []):
            pairs.update((id_, other))
        seen.setdefault(effect, []).append(id_)
    return pairs


@dataclass
class ReconcileData:
    """The budget's accounts and its unreconciled transactions, as the store has them."""

    accounts: list[StoredAccount] = field(default_factory=list[StoredAccount])
    unreconciled: list[StoredTransaction] = field(default_factory=list[StoredTransaction])

    @classmethod
    def read(cls, store: Store, budget_id: str) -> ReconcileData:
        """Blocking: run it through `run.io_bound`."""
        return cls(accounts=store.accounts(budget_id), unreconciled=store.unreconciled(budget_id))

    def open_transactions(self) -> list[tuple[StoredAccount, list[StoredTransaction]]]:
        """Unreconciled transactions of open accounts, newest first."""
        per_account: dict[str, list[StoredTransaction]] = {}
        for transaction in reversed(self.unreconciled):
            per_account.setdefault(transaction.account_id, []).append(transaction)
        return [
            (account, per_account[account.id])
            for account in self.accounts
            if not account.closed and account.id in per_account
        ]


def parse_bank_balance(text: str, currency_format: CurrencyFormat) -> int | None:
    """The balance typed as "your bank says", None when it is empty or not an amount."""
    if not text.strip():
        return None
    try:
        return parse_amount_to_milliunits(
            text,
            decimal_separator=currency_format.decimal_separator,
            group_separator=currency_format.group_separator,
        )
    except ValueError:
        return None


def cleared_note(count: int) -> str:
    """What the Cleared section of a card means and how many of it are left to reconcile."""
    return f"the bank shows these · {f'{count} to reconcile' if count else 'none'}"


def uncleared_note(count: int, *, included: bool) -> str:
    """What the Uncleared section means and what a reconcile does with it."""
    tail = "none" if not count else "reconcile them too" if included else "skipped"
    return f"the bank has not taken these yet · {tail}"


def show_label(count: int) -> str:
    """The bar of a collapsed card: every row it would list."""
    return f"Show {plural(count, 'transaction')}"


def reconcile_label(count: int) -> str:
    """The account's own button: the rows selected in it."""
    return f"Reconcile {plural(count, 'transaction')}" if count else "Nothing to reconcile"


LockBatch = tuple[StoredAccount, Sequence[StoredTransaction]]
"""One account and the transactions of it to reconcile."""


def lock_confirmation(batches: Sequence[LockBatch]) -> tuple[str, list[str], str]:
    """The confirmation of a reconcile: its title, what will change, and the action's label."""
    count = sum(len(transactions) for _, transactions in batches)
    lines = [
        f"{account.name} · {plural(len(transactions), 'transaction')}"
        for account, transactions in batches
    ]
    uncleared = sum(
        t.cleared is TransactionClearedStatus.UNCLEARED
        for _, transactions in batches
        for t in transactions
    )
    if uncleared:
        lines.append(f"{uncleared} of them {'is' if uncleared == 1 else 'are'} still uncleared")
    title = f"Reconcile {plural(count, 'transaction')} in {plural(len(batches), 'account')}?"
    return title, [*lines, "They are marked reconciled in YNAB."], f"Reconcile {count}"


def lock_log(batches: Sequence[LockBatch]) -> tuple[str, dict[str, Any]]:
    """The activity log message and details of a reconcile (ARCHITECTURE 3.4)."""
    count = sum(len(transactions) for _, transactions in batches)
    message = f"Reconciled {plural(count, 'transaction')} in {plural(len(batches), 'account')}"
    details: dict[str, Any] = {
        "count": count,
        "accounts": [
            {"id": account.id, "name": account.name, "count": len(transactions)}
            for account, transactions in batches
        ],
    }
    return message, details


def pending_title(accounts: int, transactions: int) -> str:
    """The header of the list: what is left to reconcile."""
    if transactions:
        return (
            f"{plural(accounts, 'account')} · {plural(transactions, 'transaction')} not reconciled"
        )
    return "Everything here is reconciled"
