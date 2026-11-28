DEFAULT_VALUE = 1


class MemoryStore:
    def __init__(self) -> None:
        self._data: dict[str, int] = {}

    def load(self, key: str) -> int:
        return self._data.get(key, 0)

    def save(self, key: str, value: int) -> None:
        self._data[key] = value
