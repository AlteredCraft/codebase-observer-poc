import secrets
import time
import uuid


class SystemClock:
    def now(self) -> float:
        return time.time()


class RandomIds:
    def new_id(self) -> str:
        return uuid.uuid4().hex[:12]

    def new_secret(self) -> str:
        return secrets.token_hex(16)
