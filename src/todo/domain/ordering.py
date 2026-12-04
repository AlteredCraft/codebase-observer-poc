from collections.abc import Iterable
from datetime import date

from todo.domain.models import Priority, Todo

PRIORITY_RANK = {Priority.HIGH: 0, Priority.NORMAL: 1, Priority.LOW: 2}


def display_key(todo: Todo) -> tuple[bool, int, date]:
    return (todo.done, PRIORITY_RANK[todo.priority], todo.due_on or date.max)


def in_display_order(todos: Iterable[Todo]) -> list[Todo]:
    """Open before done, then by priority, then by due date with undated last."""
    return sorted(todos, key=display_key)
