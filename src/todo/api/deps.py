from dataclasses import dataclass
from typing import Annotated

from fastapi import Depends, Request

from todo.services.lists import ListService
from todo.services.reminders import ReminderService
from todo.services.stats import StatsService
from todo.services.todos import TodoService


@dataclass(frozen=True)
class Services:
    lists: ListService
    todos: TodoService
    reminders: ReminderService
    stats: StatsService


def get_services(request: Request) -> Services:
    return request.app.state.services


ServicesDep = Annotated[Services, Depends(get_services)]
