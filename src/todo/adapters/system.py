import time
import uuid
from datetime import date


class SystemClock:
    def now(self) -> float:
        return time.time()

    def today(self) -> date:
        return date.today()


class RandomIds:
    def new_id(self) -> str:
        return uuid.uuid4().hex[:12]
