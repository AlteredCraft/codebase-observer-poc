from shop.core.deco import logged
from shop.core.ports import Store
from shop.core.pricing import apply
from shop.infra.memory import DEFAULT_VALUE


class Counter:
    def __init__(self, store: Store) -> None:
        self._store = store

    @logged
    def bump(self, key: str, rule: str) -> int:
        value = apply(rule, self._store.load(key) or DEFAULT_VALUE)
        self._store.save(key, value)
        return value

    def fail(self, key: str) -> int:
        raise RuntimeError(key)
