import json
import sqlite3

from relay.adapters.sqlite.db import Database
from relay.domain.models import Endpoint, Rule, Source
from relay.telemetry import traced


def _rule(row: sqlite3.Row) -> Rule:
    return Rule(
        id=row["id"],
        source_id=row["source_id"],
        endpoint_id=row["endpoint_id"],
        event_pattern=row["event_pattern"],
        transform=row["transform"],
        transform_config=json.loads(row["transform_config"]),
    )


class SqliteRegistryRepo:
    def __init__(self, db: Database) -> None:
        self._db = db

    def add_source(self, source: Source) -> None:
        self._db.execute(
            "INSERT INTO sources VALUES (?, ?, ?)", (source.id, source.name, source.secret)
        )

    @traced
    def get_source(self, source_id: str) -> Source | None:
        rows = self._db.query("SELECT * FROM sources WHERE id = ?", (source_id,))
        return Source(**rows[0]) if rows else None

    def list_sources(self) -> list[Source]:
        return [Source(**row) for row in self._db.query("SELECT * FROM sources ORDER BY rowid")]

    def add_endpoint(self, endpoint: Endpoint) -> None:
        self._db.execute(
            "INSERT INTO endpoints VALUES (?, ?, ?)", (endpoint.id, endpoint.name, endpoint.url)
        )

    def get_endpoint(self, endpoint_id: str) -> Endpoint | None:
        rows = self._db.query("SELECT * FROM endpoints WHERE id = ?", (endpoint_id,))
        return Endpoint(**rows[0]) if rows else None

    def list_endpoints(self) -> list[Endpoint]:
        return [Endpoint(**row) for row in self._db.query("SELECT * FROM endpoints ORDER BY rowid")]

    def add_rule(self, rule: Rule) -> None:
        self._db.execute(
            "INSERT INTO rules VALUES (?, ?, ?, ?, ?, ?)",
            (
                rule.id,
                rule.source_id,
                rule.endpoint_id,
                rule.event_pattern,
                rule.transform,
                json.dumps(rule.transform_config),
            ),
        )

    def get_rule(self, rule_id: str) -> Rule | None:
        rows = self._db.query("SELECT * FROM rules WHERE id = ?", (rule_id,))
        return _rule(rows[0]) if rows else None

    @traced
    def list_rules(self) -> list[Rule]:
        return [_rule(row) for row in self._db.query("SELECT * FROM rules ORDER BY rowid")]

    def delete_rule(self, rule_id: str) -> bool:
        return self._db.execute("DELETE FROM rules WHERE id = ?", (rule_id,)) > 0
