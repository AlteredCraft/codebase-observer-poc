"""Property-based requests generated from the OpenAPI schema. Besides checking
that no input makes the server fail, this drives every route so the synthetic
trace layer has a request path for each one."""

from pathlib import Path
from tempfile import TemporaryDirectory

import schemathesis
from hypothesis import settings
from schemathesis.checks import not_a_server_error

from relay.api.app import create_app
from relay.bootstrap import build_container

_workdir = TemporaryDirectory()
app = create_app(
    build_container(db_path=Path(_workdir.name) / "relay.db", seed=1, sleep=lambda _s: None)
)
schema = schemathesis.openapi.from_asgi("/openapi.json", app)


@schema.parametrize()
@settings(max_examples=15, deadline=None)
def test_no_input_causes_a_server_error(case):
    case.call_and_validate(checks=[not_a_server_error])
