from collections.abc import Callable

from relay.domain.errors import ValidationFailed
from relay.domain.models import Payload

Transform = Callable[[Payload, Payload], Payload]


def passthrough(payload: Payload, config: Payload) -> Payload:
    return payload


def pick_fields(payload: Payload, config: Payload) -> Payload:
    fields = config.get("fields", [])
    return {key: value for key, value in payload.items() if key in fields}


def redact_fields(payload: Payload, config: Payload) -> Payload:
    fields = config.get("fields", [])
    return {key: "[redacted]" if key in fields else value for key, value in payload.items()}


def envelope(payload: Payload, config: Payload) -> Payload:
    return {str(config.get("key", "data")): payload}


# Deliberate dict-of-callables dispatch: a static call graph has no edge from
# apply_transform to these functions, so they only show up in runtime traces.
TRANSFORMS: dict[str, Transform] = {
    "passthrough": passthrough,
    "pick": pick_fields,
    "redact": redact_fields,
    "envelope": envelope,
}


def known_transforms() -> list[str]:
    return sorted(TRANSFORMS)


def apply_transform(kind: str, payload: Payload, config: Payload) -> Payload:
    if kind not in TRANSFORMS:
        raise ValidationFailed(f"unknown transform {kind!r}")
    return TRANSFORMS[kind](payload, config)
