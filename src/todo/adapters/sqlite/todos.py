import sqlite3
from datetime import date

from todo.adapters.sqlite.db import Database
from todo.domain.models import Priority, Repeat, Todo
from todo.telemetry import traced


def _todo(row: sqlite3.Row) -> Todo:
    return Todo(
        id=row["id"],
        list_id=row["list_id"],
        title=row["title"],
        priority=Priority(row["priority"]),
        due_on=date.fromisoformat(row["due_on"]) if row["due_on"] else None,
        repeat=Repeat(row["repeat"]),
        done=bool(row["done"]),
        created_at=row["created_at"],
        completed_at=row["completed_at"],
    )


class SqliteTodoRepo:
    def __init__(self, db: Database) -> None:
        self._db = db

    @traced
    def save(self, todo: Todo) -> None:
        self._db.execute(
            """
            INSERT INTO todos VALUES (
                ?, ?, ?, ?, ?, ?, ?, ?, ?,
                (SELECT COALESCE(MAX(seq), 0) + 1 FROM todos)
            )
            ON CONFLICT(id) DO UPDATE SET
                title = excluded.title,
                priority = excluded.priority,
                due_on = excluded.due_on,
                done = excluded.done,
                completed_at = excluded.completed_at
            """,
            (
                todo.id,
                todo.list_id,
                todo.title,
                todo.priority.value,
                todo.due_on.isoformat() if todo.due_on else None,
                todo.repeat.value,
                int(todo.done),
                todo.created_at,
                todo.completed_at,
            ),
        )

    def get(self, todo_id: str) -> Todo | None:
        rows = self._db.query("SELECT * FROM todos WHERE id = ?", (todo_id,))
        return _todo(rows[0]) if rows else None

    @traced
    def find(self, list_id: str | None = None) -> list[Todo]:
        if list_id is None:
            rows = self._db.query("SELECT * FROM todos ORDER BY seq")
        else:
            rows = self._db.query("SELECT * FROM todos WHERE list_id = ? ORDER BY seq", (list_id,))
        return [_todo(row) for row in rows]

    @traced
    def open_due(self, on: date) -> list[Todo]:
        """Open todos due on the given day or earlier."""
        rows = self._db.query(
            "SELECT * FROM todos WHERE done = 0 AND due_on <= ? ORDER BY seq", (on.isoformat(),)
        )
        return [_todo(row) for row in rows]

    def delete(self, todo_id: str) -> bool:
        return self._db.execute("DELETE FROM todos WHERE id = ?", (todo_id,)) > 0

    def delete_in_list(self, list_id: str) -> int:
        return self._db.execute("DELETE FROM todos WHERE list_id = ?", (list_id,))

    def counts(self, today: date) -> dict[str, int]:
        row = self._db.query(
            """
            SELECT COALESCE(SUM(done = 0), 0) AS open,
                   COALESCE(SUM(done = 1), 0) AS done,
                   COALESCE(SUM(done = 0 AND due_on < ?), 0) AS overdue
            FROM todos
            """,
            (today.isoformat(),),
        )[0]
        return {"open": row["open"], "done": row["done"], "overdue": row["overdue"]}
