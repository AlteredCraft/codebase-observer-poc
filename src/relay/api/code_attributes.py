from opentelemetry import trace
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from relay.telemetry import code_attributes


class CodeAttributesMiddleware:
    """Puts code.function.name (and file/line) of the matched endpoint on the
    server span, the way OTel's Django instrumentation does for views. The
    FastAPI instrumentation only sets http.route."""

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        async def send_with_attributes(message: Message) -> None:
            # Routing has run by the time the response starts, and the server
            # span is still open; it ends with the last body chunk.
            endpoint = scope.get("endpoint")
            if message["type"] == "http.response.start" and endpoint is not None:
                trace.get_current_span().set_attributes(code_attributes(endpoint))
            await send(message)

        await self.app(scope, receive, send_with_attributes)
