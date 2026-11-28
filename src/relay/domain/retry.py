import random
from dataclasses import dataclass


@dataclass(frozen=True)
class RetryPolicy:
    max_attempts: int = 4
    base_delay_s: float = 30.0

    def next_delay(self, attempts: int) -> float:
        return self.base_delay_s * 2 ** (attempts - 1)

    def should_retry(self, attempts: int) -> bool:
        return attempts < self.max_attempts


def jittered_delay(policy: RetryPolicy, attempts: int, rng: random.Random) -> float:
    return policy.next_delay(attempts) * rng.uniform(0.5, 1.5)


def legacy_schedule(policy: RetryPolicy, rng: random.Random) -> list[float]:
    return [jittered_delay(policy, attempt, rng) for attempt in range(1, policy.max_attempts)]
