from dataclasses import asdict

from fastapi import APIRouter

from todo.api.deps import ServicesDep
from todo.api.schemas import ReminderOut, StatsOut
from todo.domain.models import Channel, ReminderStatus

reminders = APIRouter(prefix="/reminders", tags=["reminders"])
stats = APIRouter(prefix="/stats", tags=["reminders"])


@reminders.post("/send")
def send_reminders(services: ServicesDep, channel: Channel = Channel.EMAIL) -> list[ReminderOut]:
    return [ReminderOut(**asdict(r)) for r in services.reminders.send_due(channel)]


@reminders.get("")
def list_reminders(
    services: ServicesDep, status: ReminderStatus | None = None
) -> list[ReminderOut]:
    return [ReminderOut(**asdict(r)) for r in services.reminders.history(status)]


@stats.get("")
def get_stats(services: ServicesDep) -> StatsOut:
    return StatsOut(**asdict(services.stats.summary()))
