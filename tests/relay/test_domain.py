import pytest

from relay.domain.errors import ValidationFailed
from relay.domain.matching import matches
from relay.domain.retry import RetryPolicy
from relay.domain.signing import sign, verify
from relay.domain.transforms import apply_transform


def test_signature_round_trip():
    signature = sign("secret", b"{}")
    assert verify("secret", b"{}", signature)
    assert not verify("other", b"{}", signature)
    assert not verify("secret", b"{ }", signature)


@pytest.mark.parametrize(
    ("pattern", "event_type", "expected"),
    [("*", "a.b", True), ("order.*", "order.paid", True), ("order.*", "user.paid", False)],
)
def test_matches(pattern, event_type, expected):
    assert matches(pattern, event_type) is expected


def test_transforms():
    payload = {"id": 1, "email": "a@b.c", "nested": {"x": 1}}
    assert apply_transform("passthrough", payload, {}) == payload
    assert apply_transform("pick", payload, {"fields": ["id"]}) == {"id": 1}
    assert apply_transform("redact", payload, {"fields": ["email"]})["email"] == "[redacted]"
    assert apply_transform("envelope", payload, {"key": "data"}) == {"data": payload}
    with pytest.raises(ValidationFailed):
        apply_transform("nope", payload, {})


def test_retry_policy_backs_off_then_gives_up():
    policy = RetryPolicy(max_attempts=3, base_delay_s=2.0)
    assert policy.next_delay(1) == 2.0
    assert policy.next_delay(2) == 4.0
    assert policy.should_retry(attempts=2)
    assert not policy.should_retry(attempts=3)
