from datetime import date

from pydantic import BaseModel, Field

from todo.domain.models import Channel, Priority, ReminderStatus, Repeat


class ListIn(BaseModel):
    name: str = Field(min_length=1, max_length=80)


class ListOut(BaseModel):
    id: str
    name: str


class TodoEdit(BaseModel):
    title: str = Field(min_length=1, max_length=200)
    priority: Priority = Priority.NORMAL
    due_on: date | None = None


class TodoIn(TodoEdit):
    repeat: Repeat = Repeat.NEVER


class TodoOut(BaseModel):
    id: str
    list_id: str
    title: str
    priority: Priority
    due_on: date | None
    repeat: Repeat
    done: bool
    created_at: float
    completed_at: float | None


class CompletionOut(BaseModel):
    todo: TodoOut
    next: TodoOut | None


class ClearedOut(BaseModel):
    removed: int


class ReminderOut(BaseModel):
    id: str
    todo_id: str
    channel: Channel
    status: ReminderStatus
    error: str | None
    sent_at: float


class StatsOut(BaseModel):
    open: int
    done: int
    overdue: int
    reminders: dict[str, int]


class ErrorOut(BaseModel):
    detail: str
