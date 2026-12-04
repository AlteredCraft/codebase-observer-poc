"""Composition root: the only place that knows which adapter backs which port."""

import os
import random
import subprocess
import time
from collections.abc import Callable
from pathlib import Path

from fastapi import FastAPI
from opentelemetry import trace
from opentelemetry.exporter.otlp.proto.http.trace_exporter import OTLPSpanExporter
from opentelemetry.sdk.resources import Resource
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import BatchSpanProcessor

from todo.adapters.notifier import SimulatedNotifier
from todo.adapters.sqlite.db import Database
from todo.adapters.sqlite.lists import SqliteListRepo
from todo.adapters.sqlite.reminders import SqliteReminderRepo
from todo.adapters.sqlite.todos import SqliteTodoRepo
from todo.adapters.system import RandomIds, SystemClock
from todo.api.app import create_app
from todo.api.deps import Services
from todo.services.lists import ListService
from todo.services.reminders import ReminderService
from todo.services.stats import StatsService
from todo.services.todos import TodoService


def build_container(
    db_path: Path,
    seed: int | None = None,
    sleep: Callable[[float], None] = time.sleep,
) -> Services:
    db = Database(db_path)
    todo_repo = SqliteTodoRepo(db)
    reminder_repo = SqliteReminderRepo(db)
    clock = SystemClock()
    ids = RandomIds()
    notifier = SimulatedNotifier(random.Random(seed), sleep)

    lists = ListService(SqliteListRepo(db), todo_repo, ids)
    return Services(
        lists=lists,
        todos=TodoService(lists, todo_repo, clock, ids),
        reminders=ReminderService(todo_repo, reminder_repo, notifier, clock, ids),
        stats=StatsService(todo_repo, reminder_repo, clock),
    )


def git_revision() -> str:
    try:
        result = subprocess.run(
            ["git", "rev-parse", "HEAD"], capture_output=True, text=True, check=True
        )
    except (OSError, subprocess.CalledProcessError):
        return "uncommitted"
    return result.stdout.strip()


def configure_telemetry() -> None:
    """Export spans over OTLP when OTEL_EXPORTER_OTLP_ENDPOINT is set. The git
    SHA goes on the resource so a span's file and line resolve to one revision."""
    if not os.environ.get("OTEL_EXPORTER_OTLP_ENDPOINT"):
        return
    resource = Resource.create(
        {"service.name": "todo", "vcs.ref.head.revision": git_revision()}
    )
    provider = TracerProvider(resource=resource)
    provider.add_span_processor(BatchSpanProcessor(OTLPSpanExporter(), schedule_delay_millis=1000))
    trace.set_tracer_provider(provider)


def create_app_from_env() -> FastAPI:
    configure_telemetry()
    db_path = Path(os.environ.get("TODO_DB", "todo.db"))
    return create_app(build_container(db_path))


def main() -> None:
    import uvicorn

    port = int(os.environ.get("TODO_PORT", "8000"))
    uvicorn.run(create_app_from_env(), host="127.0.0.1", port=port, log_level="warning")
