import json
import sqlite3

from relay.adapters.sqlite.db import Database
from relay.domain.models import Delivery, DeliveryStatus
from relay.telemetry import traced


def _delivery(row: sqlite3.Row) -> Delivery:
    return Delivery(
        id=row["id"],
        event_id=row["event_id"],
        rule_id=row["rule_id"],
        endpoint_id=row["endpoint_id"],
        status=DeliveryStatus(row["status"]),
        attempts=row["attempts"],
        sent_payload=json.loads(row["sent_payload"]) if row["sent_payload"] else None,
        last_status_code=row["last_status_code"],
        last_error=row["last_error"],
        next_attempt_at=row["next_attempt_at"],
    )


class SqliteDeliveryRepo:
    def __init__(self, db: Database) -> None:
        self._db = db

    @traced
    def save(self, delivery: Delivery) -> None:
        self._db.execute(
            """
            INSERT INTO deliveries VALUES (
                ?, ?, ?, ?, ?, ?, ?, ?, ?, ?,
                (SELECT COALESCE(MAX(seq), 0) + 1 FROM deliveries)
            )
            ON CONFLICT(id) DO UPDATE SET
                status = excluded.status,
                attempts = excluded.attempts,
                sent_payload = excluded.sent_payload,
                last_status_code = excluded.last_status_code,
                last_error = excluded.last_error,
                next_attempt_at = excluded.next_attempt_at
            """,
            (
                delivery.id,
                delivery.event_id,
                delivery.rule_id,
                delivery.endpoint_id,
                delivery.status.value,
                delivery.attempts,
                json.dumps(delivery.sent_payload) if delivery.sent_payload is not None else None,
                delivery.last_status_code,
                delivery.last_error,
                delivery.next_attempt_at,
            ),
        )

    def get(self, delivery_id: str) -> Delivery | None:
        rows = self._db.query("SELECT * FROM deliveries WHERE id = ?", (delivery_id,))
        return _delivery(rows[0]) if rows else None

    def find(self, status: DeliveryStatus | None = None) -> list[Delivery]:
        if status is None:
            rows = self._db.query("SELECT * FROM deliveries ORDER BY seq")
        else:
            rows = self._db.query(
                "SELECT * FROM deliveries WHERE status = ? ORDER BY seq", (status.value,)
            )
        return [_delivery(row) for row in rows]

    def due(self, now: float | None) -> list[Delivery]:
        """Failed deliveries whose retry time has passed; every failed one when now is None."""
        sql = "SELECT * FROM deliveries WHERE status = ?"
        params: tuple = (DeliveryStatus.FAILED.value,)
        if now is not None:
            sql += " AND next_attempt_at <= ?"
            params += (now,)
        return [_delivery(row) for row in self._db.query(sql + " ORDER BY seq", params)]

    def count_by_status(self) -> dict[str, int]:
        rows = self._db.query("SELECT status, COUNT(*) AS n FROM deliveries GROUP BY status")
        return {row["status"]: row["n"] for row in rows}
