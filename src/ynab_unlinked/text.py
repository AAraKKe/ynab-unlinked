"""Small wording helpers the CLI and the web app share. No UI library."""

import datetime as dt
from collections.abc import Sequence

YNAB_TOKEN_URL = "https://app.ynab.com/settings/developer"
"""Where a Personal Access Token is created: YNAB's Account Settings, Developer Settings."""


def plural(count: int, word: str) -> str:
    """ "1 file", "3 files"."""
    return f"{count} {word}{'' if count == 1 else 's'}"


def short_date(day: dt.date, today: dt.date) -> str:
    """ "29 Oct", with the year only when it is not this one ("30 Dec 2025")."""
    text = f"{day.day} {day:%b}"
    return text if day.year == today.year else f"{text} {day.year}"


def name_list(names: Sequence[str]) -> str:
    """ "a.txt", "a.txt and b.pdf", "a.txt, b.pdf and c.xlsx"."""
    if len(names) < 2:
        return "".join(names)
    return f"{', '.join(names[:-1])} and {names[-1]}"


def import_message(
    created: int,
    account_name: str,
    file: str,
    excluded: int,
    refused: int = 0,
    *,
    scheduled: int = 0,
    unscheduled: int = 0,
) -> str:
    """The message of an `import` activity entry, saying how many rows were scheduled, how
    many YNAB did not take or could not be scheduled, and how many were left out."""
    message = f"Imported {plural(created, 'transaction')} to {account_name} from {file}"
    if scheduled:
        message += f" · {scheduled} scheduled"
    if unscheduled:
        message += f" · {unscheduled} could not be scheduled"
    if refused:
        message += f" · YNAB did not take {refused}"
    if excluded:
        message += f" · {excluded} left out"
    return message


def done_title(created: int, scheduled: int) -> str:
    """What an import did, as both frontends end it: "3 transactions imported, 1 scheduled"."""
    title = f"{plural(created, 'transaction')} imported"
    return f"{title}, {scheduled} scheduled" if scheduled else title


UNSCHEDULED_RETRY = "Import the file again to retry: what is in YNAB already is not sent twice."
"""What to do about rows that could not be scheduled."""


def refused_why(count: int) -> str:
    """Why YNAB did not take rows yul sent, for the import screens of both frontends.

    The usual cause, not the only one: YNAB also turns away a row it still holds when yul
    could not see it there (its date was moved in YNAB far from the one in the file).
    """
    one = count == 1
    return (
        f"YNAB answered that {'it was' if one else 'they were'} imported before. That usually "
        f"happens when a transaction was imported and then deleted in YNAB: YNAB will not "
        f"take {'it' if one else 'them'} again, now or on any later import."
    )
