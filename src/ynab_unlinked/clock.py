"""What day it is for the dates of a statement: one place to ask, and one for a test to pin."""

from __future__ import annotations

import datetime as dt


def today() -> dt.date:
    """Today on this computer.

    Import compares the rows of a statement with it: later ones are scheduled, not created
    (`core.importing`). YNAB has its own clock, but it takes transactions up to the day it is
    in the time zones furthest ahead (at noon UTC it took one dated tomorrow and refused the
    day after), so a row that is not past today here is never in the future for YNAB.
    """
    return dt.date.today()
