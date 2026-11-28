import random
from collections.abc import Callable
from urllib.parse import urlsplit

from relay.domain.models import Payload
from relay.telemetry import traced

SLOW_HOST = "slow.test"
FLAKY_HOST = "flaky.test"
DOWN_HOST = "down.test"


class SimulatedTransport:
    """Stands in for outbound HTTP. The URL host picks the behaviour, so a demo
    can produce slow, flaky and unreachable endpoints without a network."""

    def __init__(self, rng: random.Random, sleep: Callable[[float], None]) -> None:
        self._rng = rng
        self._sleep = sleep

    @traced
    def send(self, url: str, payload: Payload) -> int:
        host = urlsplit(url).hostname or ""
        if host == DOWN_HOST:
            raise ConnectionError(f"could not connect to {host}")
        if host == SLOW_HOST:
            self._sleep(self._rng.uniform(0.08, 0.25))
            return 200
        self._sleep(self._rng.uniform(0.002, 0.015))
        if host == FLAKY_HOST and self._rng.random() < 0.4:
            return 503
        return 200
