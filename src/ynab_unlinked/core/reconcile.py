"""Find what is left to reconcile in YNAB and mark it as reconciled."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass

from ynab import Account, TransactionClearedStatus, TransactionDetail

from ynab_unlinked.core.progress import NO_PROGRESS, Progress
from ynab_unlinked.store import Store
from ynab_unlinked.ynab_api.client import FULL_SYNC_SINCE, Client


@dataclass(frozen=True)
class AccountToReconcile:
    account: Account
    transactions: tuple[TransactionDetail, ...]
    """Not reconciled yet, newest first."""


def reconciliation_overview(
    client: Client,
    budget_id: str,
    progress: Progress = NO_PROGRESS,
) -> list[AccountToReconcile]:
    """
    Every transaction not reconciled yet, whatever its date, grouped by account.

    Accounts come in the order YNAB lists them. Closed accounts and accounts with nothing to
    reconcile are left out.
    """
    progress.start("Getting transactions from YNAB")
    # Without a date YNAB answers about one year only, not all of them
    transactions = client.transactions(budget_id=budget_id, since_date=FULL_SYNC_SINCE)
    accounts = client.accounts(budget_id=budget_id)
    progress.done()

    per_account: dict[str, list[TransactionDetail]] = {}
    for transaction in transactions:
        if transaction.cleared is TransactionClearedStatus.RECONCILED or transaction.deleted:
            continue
        per_account.setdefault(str(transaction.account_id), []).append(transaction)

    return [
        AccountToReconcile(
            account=account,
            transactions=tuple(
                sorted(pending, key=lambda t: t.var_date, reverse=True),
            ),
        )
        for account in accounts
        if not account.closed and (pending := per_account.get(str(account.id)))
    ]


def reconcile(
    client: Client,
    budget_id: str,
    transaction_ids: Sequence[str],
    store: Store | None,
    progress: Progress = NO_PROGRESS,
) -> None:
    """Mark the transactions as reconciled. Nothing reaches YNAB when there are none.

    What YNAB answers goes into `store`, the budget copy, at once. The next sync cannot be
    trusted with it: YNAB leaves some transactions it just reconciled out of every delta (a
    split adding up to zero, say), and the copy would list them as left to reconcile for good.
    `store` has no default so that no caller forgets it: None is for a copy that cannot be
    opened.
    """
    if not transaction_ids:
        return

    progress.start("Updating transactions")
    reconciled = client.update_transactions(
        budget_id=budget_id,
        transaction_ids=list(transaction_ids),
        cleared=TransactionClearedStatus.RECONCILED,
    )
    progress.done()

    if store is not None:
        try:
            store.save_transactions(budget_id, reconciled)
        except Exception as error:
            # YNAB has them reconciled: this must not read as a reconcile that failed
            progress.warn(f"The reconciled transactions could not be saved here: {error}")
