import json

from relay.adapters.sqlite.db import Database
from relay.domain.models import Event
from relay.telemetry import traced


class SqliteEventRepo:
    def __init__(self, db: Database) -> None:
        self._db = db

    @traced
    def add(self, event: Event) -> None:
        self._db.execute(
            "INSERT INTO events VALUES (?, ?, ?, ?, ?)",
            (
                event.id,
                event.source_id,
                event.event_type,
                json.dumps(event.payload),
                event.received_at,
            ),
        )

    def get(self, event_id: str) -> Event | None:
        rows = self._db.query("SELECT * FROM events WHERE id = ?", (event_id,))
        if not rows:
            return None
        row = rows[0]
        return Event(
            id=row["id"],
            source_id=row["source_id"],
            event_type=row["event_type"],
            payload=json.loads(row["payload"]),
            received_at=row["received_at"],
        )

    def count(self) -> int:
        return self._db.query("SELECT COUNT(*) AS n FROM events")[0]["n"]
