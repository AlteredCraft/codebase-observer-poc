from dataclasses import dataclass, replace
from datetime import date

from todo.domain.errors import Conflict, NotFound, ValidationFailed
from todo.domain.models import Priority, Repeat, Todo
from todo.domain.ordering import in_display_order
from todo.domain.ports import Clock, IdGenerator, TodoRepo
from todo.domain.recurrence import next_due
from todo.domain.titles import clean_title
from todo.domain.views import apply_view
from todo.services.lists import ListService
from todo.telemetry import traced


@dataclass(frozen=True)
class Completion:
    todo: Todo
    next: Todo | None


class TodoService:
    def __init__(self, lists: ListService, todos: TodoRepo, clock: Clock, ids: IdGenerator) -> None:
        self._lists = lists
        self._todos = todos
        self._clock = clock
        self._ids = ids

    @traced
    def add(
        self, list_id: str, title: str, priority: Priority, due_on: date | None, repeat: Repeat
    ) -> Todo:
        self._lists.require_list(list_id)
        if repeat is not Repeat.NEVER and due_on is None:
            raise ValidationFailed("a repeating todo needs a due date")
        return self._create(list_id, clean_title(title), priority, due_on, repeat)

    def _create(
        self, list_id: str, title: str, priority: Priority, due_on: date | None, repeat: Repeat
    ) -> Todo:
        todo = Todo(
            id=self._ids.new_id(),
            list_id=list_id,
            title=title,
            priority=priority,
            due_on=due_on,
            repeat=repeat,
            created_at=self._clock.now(),
        )
        self._todos.save(todo)
        return todo

    def get(self, todo_id: str) -> Todo:
        todo = self._todos.get(todo_id)
        if todo is None:
            raise NotFound("todo", todo_id)
        return todo

    @traced
    def find(self, list_id: str, view: str = "all") -> list[Todo]:
        self._lists.require_list(list_id)
        shown = apply_view(view, self._todos.find(list_id), self._clock.today())
        return in_display_order(shown)

    @traced
    def edit(self, todo_id: str, title: str, priority: Priority, due_on: date | None) -> Todo:
        edited = replace(
            self.get(todo_id), title=clean_title(title), priority=priority, due_on=due_on
        )
        if edited.repeat is not Repeat.NEVER and due_on is None:
            raise ValidationFailed("a repeating todo needs a due date")
        self._todos.save(edited)
        return edited

    @traced
    def complete(self, todo_id: str) -> Completion:
        todo = self.get(todo_id)
        if todo.done:
            raise Conflict(f"todo {todo_id!r} is already done")
        done = replace(todo, done=True, completed_at=self._clock.now())
        self._todos.save(done)
        return Completion(todo=done, next=self.schedule_next(done))

    def schedule_next(self, done: Todo) -> Todo | None:
        """A repeating todo is replaced by a fresh copy due one step later."""
        following = next_due(done.due_on, done.repeat)
        if following is None:
            return None
        return self._create(done.list_id, done.title, done.priority, following, done.repeat)

    @traced
    def reopen(self, todo_id: str) -> Todo:
        todo = self.get(todo_id)
        if not todo.done:
            raise Conflict(f"todo {todo_id!r} is not done")
        reopened = replace(todo, done=False, completed_at=None)
        self._todos.save(reopened)
        return reopened

    def delete(self, todo_id: str) -> None:
        if not self._todos.delete(todo_id):
            raise NotFound("todo", todo_id)

    @traced
    def clear_completed(self, list_id: str) -> int:
        self._lists.require_list(list_id)
        finished = [todo for todo in self._todos.find(list_id) if todo.done]
        for todo in finished:
            self._todos.delete(todo.id)
        return len(finished)
