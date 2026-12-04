from dataclasses import dataclass
from datetime import date
from enum import StrEnum


class Priority(StrEnum):
    LOW = "low"
    NORMAL = "normal"
    HIGH = "high"


class Repeat(StrEnum):
    NEVER = "never"
    DAILY = "daily"
    WEEKLY = "weekly"


@dataclass(frozen=True)
class TodoList:
    id: str
    name: str


@dataclass(frozen=True)
class Todo:
    id: str
    list_id: str
    title: str
    priority: Priority = Priority.NORMAL
    due_on: date | None = None
    repeat: Repeat = Repeat.NEVER
    done: bool = False
    created_at: float = 0.0
    completed_at: float | None = None


class Channel(StrEnum):
    EMAIL = "email"
    PUSH = "push"
    SMS = "sms"
    PAGER = "pager"


class ReminderStatus(StrEnum):
    SENT = "sent"
    FAILED = "failed"


@dataclass(frozen=True)
class Reminder:
    id: str
    todo_id: str
    channel: Channel
    status: ReminderStatus
    error: str | None
    sent_at: float
