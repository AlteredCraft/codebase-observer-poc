import random
from collections.abc import Callable

from todo.domain.models import Channel, Todo
from todo.telemetry import traced

SLOW_CHANNEL = Channel.PUSH
FLAKY_CHANNEL = Channel.SMS
DOWN_CHANNEL = Channel.PAGER


class SimulatedNotifier:
    """Stands in for outbound reminders. The channel picks the behaviour, so a
    demo can produce slow, flaky and unreachable deliveries without a network."""

    def __init__(self, rng: random.Random, sleep: Callable[[float], None]) -> None:
        self._rng = rng
        self._sleep = sleep

    @traced
    def send(self, channel: Channel, todo: Todo) -> bool:
        if channel == DOWN_CHANNEL:
            raise ConnectionError(f"could not reach the {channel} gateway")
        if channel == SLOW_CHANNEL:
            self._sleep(self._rng.uniform(0.08, 0.25))
            return True
        self._sleep(self._rng.uniform(0.002, 0.015))
        return not (channel == FLAKY_CHANNEL and self._rng.random() < 0.4)
