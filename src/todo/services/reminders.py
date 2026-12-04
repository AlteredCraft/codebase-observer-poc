from todo.adapters.notifier import SLOW_CHANNEL
from todo.domain.models import Channel, Reminder, ReminderStatus, Todo
from todo.domain.ports import Clock, IdGenerator, Notifier, ReminderRepo, TodoRepo
from todo.telemetry import traced


class ReminderService:
    def __init__(
        self,
        todos: TodoRepo,
        reminders: ReminderRepo,
        notifier: Notifier,
        clock: Clock,
        ids: IdGenerator,
    ) -> None:
        self._todos = todos
        self._reminders = reminders
        self._notifier = notifier
        self._clock = clock
        self._ids = ids

    @traced
    def send_due(self, channel: Channel) -> list[Reminder]:
        """One reminder for every open todo that is due today or overdue."""
        return [self.remind(todo, channel) for todo in self._todos.open_due(self._clock.today())]

    @traced
    def remind(self, todo: Todo, channel: Channel) -> Reminder:
        error: str | None = None
        try:
            if not self._notifier.send(channel, todo):
                error = f"{channel} did not accept the reminder"
        except ConnectionError as exc:
            error = str(exc)
        reminder = Reminder(
            id=self._ids.new_id(),
            todo_id=todo.id,
            channel=channel,
            status=ReminderStatus.SENT if error is None else ReminderStatus.FAILED,
            error=error,
            sent_at=self._clock.now(),
        )
        self._reminders.add(reminder)
        return reminder

    def history(self, status: ReminderStatus | None = None) -> list[Reminder]:
        return self._reminders.find(status)

    def slow_reminders(self) -> list[Reminder]:
        # Planted layer violation: services reaches up into adapters for a constant.
        return [r for r in self._reminders.find() if r.channel == SLOW_CHANNEL]
