from dataclasses import dataclass

from relay.domain.ports import DeliveryRepo, EventRepo


@dataclass(frozen=True)
class Stats:
    events: int
    deliveries: dict[str, int]


class StatsService:
    def __init__(self, events: EventRepo, deliveries: DeliveryRepo) -> None:
        self._events = events
        self._deliveries = deliveries

    def summary(self) -> Stats:
        return Stats(events=self._events.count(), deliveries=self._deliveries.count_by_status())

    def export_csv(self) -> str:
        rows = ["id,event_id,status,attempts"]
        rows += [f"{d.id},{d.event_id},{d.status},{d.attempts}" for d in self._deliveries.find()]
        return "\n".join(rows)
