from collections.abc import Iterable
from fnmatch import fnmatchcase

from relay.domain.models import Event, Rule


def matches(pattern: str, event_type: str) -> bool:
    return fnmatchcase(event_type, pattern)


def select_rules(rules: Iterable[Rule], event: Event) -> list[Rule]:
    return [
        rule
        for rule in rules
        if rule.source_id == event.source_id and matches(rule.event_pattern, event.event_type)
    ]
