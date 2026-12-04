from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
from opentelemetry.instrumentation.fastapi import FastAPIInstrumentor

from todo.api import routes_lists, routes_reminders, routes_todos
from todo.api.code_attributes import CodeAttributesMiddleware
from todo.api.deps import Services
from todo.domain.errors import Conflict, DomainError, NotFound, ValidationFailed

STATUS_BY_ERROR: dict[type[DomainError], int] = {
    NotFound: 404,
    Conflict: 409,
    ValidationFailed: 422,
}


def domain_error_response(request: Request, exc: Exception) -> JSONResponse:
    status = STATUS_BY_ERROR.get(type(exc), 400)
    return JSONResponse(status_code=status, content={"detail": str(exc)})


def create_app(services: Services) -> FastAPI:
    app = FastAPI(title="Todo", version="0.1.0")
    app.state.services = services
    app.add_exception_handler(DomainError, domain_error_response)
    for router in (
        routes_lists.lists,
        routes_todos.in_list,
        routes_todos.todos,
        routes_reminders.reminders,
        routes_reminders.stats,
    ):
        app.include_router(router)
    app.add_middleware(CodeAttributesMiddleware)
    FastAPIInstrumentor.instrument_app(app)
    return app
