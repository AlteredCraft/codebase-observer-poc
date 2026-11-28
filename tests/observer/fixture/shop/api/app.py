from fastapi import FastAPI
from opentelemetry.instrumentation.fastapi import FastAPIInstrumentor

from shop.api.routes import router
from shop.core.service import Counter
from shop.infra.memory import MemoryStore


def create_app() -> FastAPI:
    app = FastAPI()
    app.state.counter = Counter(MemoryStore())
    app.include_router(router)
    FastAPIInstrumentor.instrument_app(app)
    return app
