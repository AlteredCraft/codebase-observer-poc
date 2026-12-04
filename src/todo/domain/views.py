from collections.abc import Callable, Iterable
from datetime import date

from todo.domain.errors import ValidationFailed
from todo.domain.models import Todo

View = Callable[[Todo, date], bool]


def everything(todo: Todo, today: date) -> bool:
    return True


def due_today(todo: Todo, today: date) -> bool:
    return not todo.done and todo.due_on == today


def overdue(todo: Todo, today: date) -> bool:
    return not todo.done and todo.due_on is not None and todo.due_on < today


def upcoming(todo: Todo, today: date) -> bool:
    return not todo.done and todo.due_on is not None and todo.due_on > today


def completed(todo: Todo, today: date) -> bool:
    return todo.done


# Deliberate dict-of-callables dispatch: a static call graph has no edge from
# apply_view to these functions, so they only show up in runtime traces.
VIEWS: dict[str, View] = {
    "all": everything,
    "today": due_today,
    "overdue": overdue,
    "upcoming": upcoming,
    "done": completed,
}


def known_views() -> list[str]:
    return sorted(VIEWS)


def apply_view(name: str, todos: Iterable[Todo], today: date) -> list[Todo]:
    if name not in VIEWS:
        raise ValidationFailed(f"unknown view {name!r}; choose one of {', '.join(known_views())}")
    return [todo for todo in todos if VIEWS[name](todo, today)]
