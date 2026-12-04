from datetime import date, timedelta

from todo.domain.models import Repeat

STEP = {Repeat.DAILY: timedelta(days=1), Repeat.WEEKLY: timedelta(weeks=1)}
SATURDAY = 5


def next_due(due_on: date | None, repeat: Repeat) -> date | None:
    """The due date of the todo that follows a completed repeating one, if any."""
    step = STEP.get(repeat)
    if due_on is None or step is None:
        return None
    try:
        return due_on + step
    except OverflowError:
        return None


def skip_weekend(day: date) -> date:
    while day.weekday() >= SATURDAY:
        day += timedelta(days=1)
    return day


def legacy_next_workday(due_on: date) -> date:
    return skip_weekend(due_on + timedelta(days=1))
