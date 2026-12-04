from todo.adapters.sqlite.db import Database
from todo.domain.models import TodoList
from todo.telemetry import traced


class SqliteListRepo:
    def __init__(self, db: Database) -> None:
        self._db = db

    def add(self, todo_list: TodoList) -> None:
        self._db.execute("INSERT INTO lists VALUES (?, ?)", (todo_list.id, todo_list.name))

    @traced
    def get(self, list_id: str) -> TodoList | None:
        rows = self._db.query("SELECT * FROM lists WHERE id = ?", (list_id,))
        return TodoList(**rows[0]) if rows else None

    def find_by_name(self, name: str) -> TodoList | None:
        rows = self._db.query("SELECT * FROM lists WHERE name = ?", (name,))
        return TodoList(**rows[0]) if rows else None

    def all(self) -> list[TodoList]:
        return [TodoList(**row) for row in self._db.query("SELECT * FROM lists ORDER BY rowid")]

    def delete(self, list_id: str) -> bool:
        return self._db.execute("DELETE FROM lists WHERE id = ?", (list_id,)) > 0
