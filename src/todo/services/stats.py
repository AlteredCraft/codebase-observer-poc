from dataclasses import dataclass

from todo.domain.ports import Clock, ReminderRepo, TodoRepo


@dataclass(frozen=True)
class Stats:
    open: int
    done: int
    overdue: int
    reminders: dict[str, int]


class StatsService:
    def __init__(self, todos: TodoRepo, reminders: ReminderRepo, clock: Clock) -> None:
        self._todos = todos
        self._reminders = reminders
        self._clock = clock

    def summary(self) -> Stats:
        counts = self._todos.counts(self._clock.today())
        return Stats(**counts, reminders=self._reminders.count_by_status())

    def export_csv(self) -> str:
        rows = ["id,list_id,title,done"]
        rows += [f"{t.id},{t.list_id},{t.title},{t.done}" for t in self._todos.find()]
        return "\n".join(rows)
