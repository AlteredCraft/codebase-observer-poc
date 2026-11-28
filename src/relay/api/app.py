from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
from opentelemetry.instrumentation.fastapi import FastAPIInstrumentor

from relay.api import routes_deliveries, routes_events, routes_registry
from relay.api.code_attributes import CodeAttributesMiddleware
from relay.api.deps import Services
from relay.domain.errors import DomainError, InvalidSignature, NotFound, ValidationFailed

STATUS_BY_ERROR: dict[type[DomainError], int] = {
    NotFound: 404,
    InvalidSignature: 401,
    ValidationFailed: 422,
}


def domain_error_response(request: Request, exc: Exception) -> JSONResponse:
    status = STATUS_BY_ERROR.get(type(exc), 400)
    return JSONResponse(status_code=status, content={"detail": str(exc)})


def create_app(services: Services) -> FastAPI:
    app = FastAPI(title="Webhook relay", version="0.1.0")
    app.state.services = services
    app.add_exception_handler(DomainError, domain_error_response)
    for router in (
        routes_registry.sources,
        routes_registry.endpoints,
        routes_registry.rules,
        routes_events.ingest,
        routes_events.events,
        routes_deliveries.deliveries,
        routes_deliveries.stats,
    ):
        app.include_router(router)
    app.add_middleware(CodeAttributesMiddleware)
    FastAPIInstrumentor.instrument_app(app)
    return app
