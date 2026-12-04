from datetime import date, timedelta

import pytest

from todo.domain.errors import ValidationFailed
from todo.domain.models import Priority, Repeat, Todo
from todo.domain.ordering import in_display_order
from todo.domain.recurrence import next_due
from todo.domain.titles import clean_title
from todo.domain.views import apply_view, known_views

TODAY = date(2026, 3, 10)


def todo(title: str, due_in: int | None = None, **fields) -> Todo:
    due_on = None if due_in is None else TODAY + timedelta(days=due_in)
    return Todo(id=title, list_id="l", title=title, due_on=due_on, **fields)


def test_clean_title_collapses_whitespace_and_rejects_blank():
    assert clean_title("  Buy   milk\n") == "Buy milk"
    with pytest.raises(ValidationFailed):
        clean_title(" \t ")


def test_views_pick_todos_by_due_date_and_state():
    todos = [
        todo("late", -2),
        todo("now", 0),
        todo("soon", 3),
        todo("someday"),
        todo("finished", -1, done=True),
    ]
    titles = lambda view: [t.title for t in apply_view(view, todos, TODAY)]
    assert titles("all") == ["late", "now", "soon", "someday", "finished"]
    assert titles("today") == ["now"]
    assert titles("overdue") == ["late"]
    assert titles("upcoming") == ["soon"]
    assert titles("done") == ["finished"]
    assert known_views() == ["all", "done", "overdue", "today", "upcoming"]
    with pytest.raises(ValidationFailed):
        apply_view("someday-maybe", todos, TODAY)


def test_display_order_is_open_first_then_priority_then_due_date():
    todos = [
        todo("done-high", 0, priority=Priority.HIGH, done=True),
        todo("normal-undated"),
        todo("normal-later", 5),
        todo("normal-sooner", 1),
        todo("low", 0, priority=Priority.LOW),
        todo("high", 9, priority=Priority.HIGH),
    ]
    assert [t.title for t in in_display_order(todos)] == [
        "high", "normal-sooner", "normal-later", "normal-undated", "low", "done-high",
    ]


def test_next_due_follows_the_repeat_rule():
    assert next_due(TODAY, Repeat.DAILY) == date(2026, 3, 11)
    assert next_due(TODAY, Repeat.WEEKLY) == date(2026, 3, 17)
    assert next_due(TODAY, Repeat.NEVER) is None
    assert next_due(None, Repeat.DAILY) is None
    assert next_due(date.max, Repeat.DAILY) is None
