import sqlite3

from todo.adapters.sqlite.db import Database
from todo.domain.models import Channel, Reminder, ReminderStatus
from todo.telemetry import traced


def _reminder(row: sqlite3.Row) -> Reminder:
    return Reminder(
        id=row["id"],
        todo_id=row["todo_id"],
        channel=Channel(row["channel"]),
        status=ReminderStatus(row["status"]),
        error=row["error"],
        sent_at=row["sent_at"],
    )


class SqliteReminderRepo:
    def __init__(self, db: Database) -> None:
        self._db = db

    @traced
    def add(self, reminder: Reminder) -> None:
        self._db.execute(
            "INSERT INTO reminders VALUES (?, ?, ?, ?, ?, ?)",
            (
                reminder.id,
                reminder.todo_id,
                reminder.channel.value,
                reminder.status.value,
                reminder.error,
                reminder.sent_at,
            ),
        )

    def find(self, status: ReminderStatus | None = None) -> list[Reminder]:
        if status is None:
            rows = self._db.query("SELECT * FROM reminders ORDER BY rowid")
        else:
            rows = self._db.query(
                "SELECT * FROM reminders WHERE status = ? ORDER BY rowid", (status.value,)
            )
        return [_reminder(row) for row in rows]

    def count_by_status(self) -> dict[str, int]:
        rows = self._db.query("SELECT status, COUNT(*) AS n FROM reminders GROUP BY status")
        return {row["status"]: row["n"] for row in rows}
