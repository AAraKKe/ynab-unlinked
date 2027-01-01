from __future__ import annotations

import inspect
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Annotated, Any

import typer

from ynab_unlinked.cli import display
from ynab_unlinked.cli.setup import ensure_config
from ynab_unlinked.core.importing import IMPORT_BUFFER_DAYS
from ynab_unlinked.entities.registry import AUTO, LoaderOption, LoaderSpec, loaders
from ynab_unlinked.text import plural

if TYPE_CHECKING:
    from rich.table import Table

    from ynab_unlinked.cli.context_object import YnabUnlinkedContext
    from ynab_unlinked.core.detect import Candidate, Detection
    from ynab_unlinked.core.importing import ImportPlan, ImportResult
    from ynab_unlinked.models import Transaction

load = typer.Typer(
    help="Load transactions from a bank statement into your YNAB account.",
)


@load.callback()
def load_callback(
    context: typer.Context,
    show: Annotated[
        bool,
        typer.Option(
            "-s",
            "--show",
            help="Just show the transactions available in the input file.",
        ),
    ] = False,
    reconcile: Annotated[
        bool,
        typer.Option(
            "-r", "--reconcile", help="Import transactions as reconciled instead of cleared."
        ),
    ] = False,
    account: Annotated[
        bool,
        typer.Option("-a", "--acount", help="Prompt to select the account to load transactions to"),
    ] = False,
    buffer: Annotated[
        int,
        typer.Option(
            "-b",
            "--buffer",
            help=(
                "The number of days before the earliest transaction in the input file to load transactions from YNAB. "
                "This is used to compare your transactions to import with the ones laready in YNAB"
            ),
            show_default=True,
        ),
    ] = IMPORT_BUFFER_DAYS,
    yes: Annotated[
        bool,
        typer.Option(
            "--yes",
            help=(
                "Import without asking for confirmation, for use without a terminal. Exits with an "
                "error instead of prompting when an answer is needed: there is no config yet, the "
                "entity has no saved account (or YNAB closed it), or --acount is used."
            ),
        ),
    ] = False,
):
    if yes and account:
        display.error("--yes cannot be used with -a/--acount: selecting an account needs a prompt.")
        raise typer.Exit(1)

    # The config is loaded by the subcommand, not here: `yul load <bank> --help` must print the
    # usage without running the setup first
    context.meta[_FLAGS] = _Flags(yes, show, reconcile, account, buffer)


_FLAGS = "yul.load.flags"


@dataclass(frozen=True)
class _Flags:
    yes: bool
    show: bool
    reconcile: bool
    account: bool
    buffer: int


def load_context(context: typer.Context) -> YnabUnlinkedContext:
    """The config and the `yul load` flags, loading (or setting up) the config now."""
    flags: _Flags = context.meta[_FLAGS]
    obj = ensure_config(context, interactive=not flags.yes)
    obj.yes = flags.yes
    obj.show = flags.show
    obj.reconcile = flags.reconcile
    obj.choose_account = flags.account
    obj.buffer = flags.buffer
    return obj


def auto(
    context: typer.Context,
    files: Annotated[
        list[Path],
        typer.Argument(
            exists=True,
            file_okay=True,
            dir_okay=False,
            readable=True,
            help="Statement files to import, from any of the supported banks.",
        ),
    ],
):
    """
    Import statements from any supported bank, finding out which bank each file comes from.

    Every file is matched to the bank that exported it and to its options (the language of
    a Cobee page, the year of a Sabadell statement). Files that no bank reads, or that more
    than one could, stop the import before anything is sent to YNAB: import those with
    `yul load <bank>` instead. The transactions of every file are shown first and a single
    confirmation imports them all.
    """
    from rich.markup import escape
    from ynab import TransactionClearedStatus

    from ynab_unlinked.activity import log_import
    from ynab_unlinked.cli.process import (
        get_or_prompt_account_id,
        offer_removal,
        open_store,
        originals,
        plan_notes,
        refused_notes,
        unscheduled_notes,
    )
    from ynab_unlinked.cli.utils import display_import_table, display_transaction_table
    from ynab_unlinked.core.detect import detect_loaders
    from ynab_unlinked.core.importing import (
        RowStatus,
        build_import_plan,
        commit_import_plan,
        file_digest,
        rows_to_send,
        send_count,
        unique_files,
    )
    from ynab_unlinked.text import done_title
    from ynab_unlinked.ynab_api.client import Client

    ctx = load_context(context)

    # Second copies included: the same bytes are as imported as the first
    read = originals(files)
    files, copies = unique_files(files)
    for copy, first in copies:
        display.warning(escape(f"{copy.name}: same file as {first.name}, imported once"))

    with display.process("Finding the bank of each file..."):
        detections = detect_loaders(files, ctx.config)

    display.console().print(_detection_table(detections, ctx))

    problems = [problem for d in detections if (problem := _problem(d)) is not None]
    problems += [
        f"{d.input_file.name}: {d.best.loader.title} is turned off in the settings"
        for d in detections
        if d.best is not None
        and (saved := ctx.config.entity(d.best.loader.name)) is not None
        and not saved.enabled
    ]
    if problems:
        display.error("Nothing was imported, some files cannot be loaded automatically:")
        # File names and parse errors quote the statement, never markup
        display.console().print(display.bullet_list(escape(problem) for problem in problems))
        raise typer.Exit(1)

    chosen = [(d.input_file, d.best) for d in detections if d.best is not None]

    if ctx.yes and (
        missing := sorted(
            {c.loader.title for _, c in chosen if ctx.config.entity(c.loader.name) is None}
        )
    ):
        # Checked up front so that --yes never leaves half of the files imported
        display.error(
            f"No saved account for {', '.join(missing)}. Run `yul load <bank>` once without "
            "--yes to select one."
        )
        raise typer.Exit(1)

    if ctx.show:
        for input_file, candidate in chosen:
            display.console().rule(f"{input_file.name}: {candidate.loader.title}")
            display_transaction_table(_parse(input_file, candidate), ctx.formatter)
        return

    client = Client(ctx.config.api_key)
    budget_id = ctx.config.budget.id

    # Every question is asked before anything is written to YNAB, so cancelling imports
    # nothing, and a saved account closed in YNAB stops --yes before any file is imported
    accounts = client.accounts(budget_id)
    account_ids = [
        get_or_prompt_account_id(
            ctx.config,
            candidate.loader.name,
            force_prompt=ctx.choose_account,
            interactive=not ctx.yes,
            accounts=accounts,
        )
        for _, candidate in chosen
    ]

    store = open_store(ctx.yes)
    plans: list[ImportPlan] = []
    for (input_file, candidate), account_id in zip(chosen, account_ids, strict=True):
        transactions = _parse(input_file, candidate)
        with display.CliProgress() as progress:
            plans.append(
                build_import_plan(
                    client,
                    budget_id=budget_id,
                    account_id=account_id,
                    entity_name=candidate.loader.name,
                    input_file=input_file,
                    transactions=transactions,
                    buffer_days=ctx.buffer,
                    progress=progress,
                    store=store,
                )
            )

    # A row two files share is sent with the first one only
    sends = [send_count(rows_to_send(plan, plans[:index])) for index, plan in enumerate(plans)]
    for plan, send, (input_file, candidate) in zip(plans, sends, chosen, strict=True):
        display.console().rule(f"{input_file.name}: {candidate.loader.title}")
        display_import_table(plan.rows, ctx.formatter)
        plan_notes(plan, ctx.formatter)
        excluded = len(plan.with_status(RowStatus.EXCLUDED))
        held = len(plan.with_status(RowStatus.MAYBE_IN_YNAB))
        scheduled = len(plan.with_status(RowStatus.SCHEDULED))
        repeated = len(plan.unsent) - sum(send)
        creates, schedules = send
        display.info(
            f"{creates} to import"
            + (f" and {schedules} to schedule" if schedules else "")
            + f" into {_account_name(plan.account_id, ctx)}, "
            f"{plan.already_imported_count} already in YNAB"
            + (f", {scheduled} already scheduled" if scheduled else "")
            + (f", {repeated} in a file above" if repeated else "")
            + (f", {excluded} left out" if excluded else "")
            + (f", {held} may be in YNAB" if held else "")
        )

    to_import = [plan for plan, send in zip(plans, sends, strict=True) if any(send)]
    if not to_import:
        display.info("🎉 All done! Nothing to do.")
        offer_removal(ctx.config, read, interactive=not ctx.yes)
        return

    creates, schedules = (sum(counts) for counts in zip(*sends, strict=True))
    question = (
        f"Create {plural(creates, 'transaction')}"
        + (f" and schedule {schedules}" if schedules else "")
        + f" from {plural(len(to_import), 'file')} in YNAB?"
    )
    if not ctx.yes and not display.confirm(question):
        return

    cleared = (
        TransactionClearedStatus.RECONCILED if ctx.reconcile else TransactionClearedStatus.CLEARED
    )
    created: dict[str, int] = {}
    committed: list[tuple[ImportPlan, ImportResult]] = []
    for plan, send, (_, candidate) in zip(plans, sends, chosen, strict=True):
        if not any(send):
            continue
        with display.CliProgress() as progress:
            result = commit_import_plan(
                client,
                budget_id=budget_id,
                plan=plan,
                cleared=cleared,
                progress=progress,
                store=store,
                earlier=[done for done, _ in committed],
            )
        log_import(ctx.config, loader=candidate.loader.name, plan=plan, result=result)
        created[plan.account_id] = (
            created.get(plan.account_id, 0) + result.created + len(result.scheduled)
        )
        committed.append((plan, result))

    several = len(to_import) > 1
    refused_notes(
        [
            (
                f"{plan.input_file.name} → {_account_name(plan.account_id, ctx)}"
                if several
                else "",
                result.refused,
            )
            for plan, result in committed
        ],
        ctx.formatter,
    )

    unscheduled = [failed for _, result in committed for failed in result.unscheduled]
    unscheduled_notes(unscheduled, ctx.formatter)

    done = done_title(
        sum(result.created for _, result in committed),
        sum(len(result.scheduled) for _, result in committed),
    )
    if unscheduled:
        display.info(f"{done}.")
    else:
        display.success(f"🎉 All done! {done}.")
    display.console().print(
        display.bullet_list(
            f"{_account_name(account_id, ctx)}: {amount}" for account_id, amount in created.items()
        )
    )
    # A file with rows YNAB does not have is still needed, and so are its copies
    needed = {file_digest(plan.input_file) for plan, result in committed if result.unscheduled}
    offer_removal(
        ctx.config,
        [original for original in read if original.digest not in needed],
        interactive=not ctx.yes,
    )
    if unscheduled:
        raise typer.Exit(1)


def _parse(input_file: Path, candidate: Candidate) -> list[Transaction]:
    from rich.markup import escape

    from ynab_unlinked.exceptions import ParsingError

    try:
        return candidate.loader.build(candidate.options).parse(input_file)
    except ParsingError as e:
        # Detection parsed the file already, so this only happens if it changed meanwhile
        display.error(escape(f"{input_file.name} could not be read: {e.message}"))
        raise typer.Exit(1) from e


def _account_name(account_id: str, ctx: YnabUnlinkedContext) -> str:
    account = ctx.config.account(account_id)
    return account_id if account is None else account.name


def _detection_table(detections: list[Detection], ctx: YnabUnlinkedContext) -> Table:
    from rich import box
    from rich.table import Column, Table
    from rich.text import Text

    table = Table(
        Column("File"),
        Column("Loader"),
        Column("Confidence", justify="right"),
        Column("Transactions", justify="right"),
        Column("Account"),
        title="Files to import",
        box=box.SIMPLE,
    )

    for detection in detections:
        if (best := detection.best) is None:
            table.add_row(
                Text(detection.input_file.name), Text(_status(detection), "red"), "", "", ""
            )
            continue

        table.add_row(
            Text(detection.input_file.name),
            best.loader.title,
            f"{best.confidence:.0%}",
            str(len(best.transactions or ())),
            _account(best, ctx),
        )

    return table


def _account(candidate: Candidate, ctx: YnabUnlinkedContext) -> str:
    if ctx.choose_account:
        return "asked on import"
    if (entity := ctx.config.entity(candidate.loader.name)) is None:
        return "not set"
    return _account_name(entity.account_id, ctx)


def _status(detection: Detection) -> str:
    if detection.ambiguous:
        return "ambiguous"
    if detection.candidates:
        return "unreadable"
    if any(spec.accepts(detection.input_file) for spec in loaders()):
        return "not recognised"
    return "not supported"


def _problem(detection: Detection) -> str | None:
    name = detection.input_file.name

    if detection.best is not None:
        return None

    if detection.ambiguous:
        options = ", ".join(
            f"{c.loader.key} ({c.confidence:.0%}, {len(c.transactions or ())} transactions)"
            for c in detection.candidates
            if c.transactions is not None
        )
        return f"{name}: more than one bank reads it, use `yul load <bank>`: {options}"

    if detection.candidates:
        errors = "; ".join(f"{c.loader.title}: {c.error}" for c in detection.candidates)
        return f"{name}: could not be read. {errors}"

    if readers := [spec.title for spec in loaders() if spec.accepts(detection.input_file)]:
        return f"{name}: does not look like a statement from {', '.join(readers)}"

    supported = sorted({t.value for spec in loaders() for t in spec.input_types})
    return f"{name}: no bank exports this kind of file. Supported: {', '.join(supported)}"


def bank_command(spec: LoaderSpec) -> Callable[..., None]:
    """`yul load <key>`: the input file and one option per `spec.options`."""

    def command(context: typer.Context, input_file: Path, **given: str | int | None) -> None:
        from ynab_unlinked.cli.process import process_transactions
        from ynab_unlinked.core.detect import options_for_file

        ctx = load_context(context)
        options = options_for_file(
            spec,
            input_file,
            {key: str(value) for key, value in given.items() if value is not None},
            ctx.config,
        )
        process_transactions(spec.build(options), input_file, ctx)

    parameters = [
        inspect.Parameter(
            "context", inspect.Parameter.POSITIONAL_OR_KEYWORD, annotation=typer.Context
        ),
        inspect.Parameter(
            "input_file",
            inspect.Parameter.POSITIONAL_OR_KEYWORD,
            annotation=Annotated[
                Path, typer.Argument(exists=True, file_okay=True, dir_okay=False, readable=True)
            ],
        ),
        *(
            inspect.Parameter(
                option.key,
                inspect.Parameter.KEYWORD_ONLY,
                default=None,
                annotation=_option_annotation(option),
            )
            for option in spec.options
        ),
    ]
    # Typer reads the parameters from the signature and the annotations. A function takes any
    # attribute, but typeshed does not declare `__signature__` on one.
    command.__signature__ = inspect.Signature(parameters)  # ty: ignore[missing-attribute]
    command.__annotations__ = {parameter.name: parameter.annotation for parameter in parameters}
    command.__doc__ = spec.help
    return command


def _option_annotation(option: LoaderOption) -> Any:
    from enum import StrEnum

    flags = typer.Option(*option.cli_flags, help=option.help or option.label)
    if option.integer:
        return Annotated[int | None, flags]
    if choices := [choice for choice in option.choices or () if choice != AUTO]:
        # An enum is what Typer lists as `<es|en|pt>`; left out, the value is read from the file.
        # It is built from the bank's choices at runtime, so it is no type a checker can read.
        values = StrEnum(option.key.title(), {choice: choice for choice in choices})
        return Annotated[values | None, flags]  # ty: ignore[invalid-type-form]
    return Annotated[str | None, flags]


load.command(name="auto", no_args_is_help=True)(auto)

for _spec in loaders():
    load.command(name=_spec.key, no_args_is_help=True)(bank_command(_spec))
