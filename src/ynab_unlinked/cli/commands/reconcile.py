from typing import Annotated

from typer import Context, Option
from ynab import Account, TransactionClearedStatus, TransactionDetail

from ynab_unlinked.activity import budget_copy, log_reconcile
from ynab_unlinked.cli import app, display
from ynab_unlinked.cli.choices import Choice
from ynab_unlinked.cli.commands.apps.reconcile import Reconcile
from ynab_unlinked.cli.display import CliProgress
from ynab_unlinked.cli.setup import ensure_config
from ynab_unlinked.config import LatestConfig
from ynab_unlinked.core.reconcile import reconcile as reconcile_transactions
from ynab_unlinked.core.reconcile import reconciliation_overview
from ynab_unlinked.ynab_api import Client


def build_choices(transactions: list[TransactionDetail], accounts: list[Account]) -> list[Choice]:
    accounts_by_id = {str(acc.id): acc for acc in accounts}
    choices_per_account: dict[str, list[Choice | str]] = {}

    for transaction in transactions:
        choice = Choice(id=f"transaction-{transaction.id}", transaction=transaction)
        forced_selection = (
            False if transaction.cleared is TransactionClearedStatus.UNCLEARED else None
        )
        choice.enable_forced_selected(forced_selection)
        choices_per_account.setdefault(str(transaction.account_id), []).append(choice)

    return [
        Choice(
            id=f"account-{acc_id}",
            title=account.name,
            choices=choices_per_account.get(acc_id),
            account=account,
        )
        for acc_id, account in accounts_by_id.items()
        if choices_per_account.get(acc_id)
    ]


@app.command()
def reconcile(
    context: Context,
    all: Annotated[bool, Option("--all", "-a", hidden=True)] = False,
    buffer: Annotated[int | None, Option("-b", "--buffer", hidden=True)] = None,
):
    """Help reconciling your accounts in one go"""

    ctx = ensure_config(context)
    config: LatestConfig = ctx.config

    budget_id = config.budget.id

    if all or buffer is not None:
        display.warning(
            "--all and --buffer do nothing anymore and will be removed: every transaction not "
            "reconciled is always listed."
        )

    client = Client(api_key=config.api_key)

    with CliProgress() as progress:
        overview = reconciliation_overview(client, budget_id=budget_id, progress=progress)

    if not overview:
        display.success("All accounts are already reconciled!")
        return

    choices = build_choices(
        [t for group in overview for t in group.transactions],
        [group.account for group in overview],
    )
    return_value = Reconcile(config, choices, formatter=ctx.formatter).run()

    if return_value == 2:
        display.info("Nothing to reconcile.\n👋 Bye!")
        return

    if return_value == 1:
        display.info("👋 Bye!")
        return

    selected_transactions = [
        child.transaction
        for choice in choices
        for child in choice.choices
        if child.transaction and child.is_selected
    ]
    selected_ids = {transaction.id for transaction in selected_transactions}

    if not selected_transactions:
        display.info("Nothing to reconcile.\n👋 Bye!")
        return

    with CliProgress() as progress:
        reconcile_transactions(
            client,
            budget_id=budget_id,
            transaction_ids=[t.id for t in selected_transactions],
            store=budget_copy(),
            progress=progress,
        )

    log_reconcile(
        config,
        [
            (str(group.account.id), group.account.name, locked)
            for group in overview
            if (locked := sum(t.id in selected_ids for t in group.transactions))
        ],
    )

    display.success("🎉 Reconciliation done!")
