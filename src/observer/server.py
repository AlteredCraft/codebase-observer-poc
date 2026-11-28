"""Web consumer and OTLP receiver.

Serves the drill-down view over the dataset and accepts OTLP/HTTP trace
exports at /v1/traces, so pointing an app's OTEL_EXPORTER_OTLP_ENDPOINT here
feeds the live overlay.
"""

from pathlib import Path

from fastapi import FastAPI, HTTPException, Request, Response
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from opentelemetry.proto.collector.trace.v1.trace_service_pb2 import ExportTraceServiceResponse

from observer import db, graph
from observer.live import ingest_otlp

STATIC_DIR = Path(__file__).parent / "static"


def create_app(db_path: Path) -> FastAPI:
    app = FastAPI(title="Codebase observer")

    @app.get("/")
    def index() -> FileResponse:
        return FileResponse(STATIC_DIR / "index.html")

    @app.get("/api/graph")
    def get_graph() -> dict:
        conn = db.connect(db_path)
        try:
            return graph.export_graph(conn)
        finally:
            conn.close()

    @app.get("/api/source")
    def get_source(id: str) -> dict:
        conn = db.connect(db_path)
        try:
            source = graph.node_source(conn, id)
        finally:
            conn.close()
        if source is None:
            raise HTTPException(status_code=404, detail="no source for this node")
        return {"source": source}

    @app.post("/v1/traces")
    async def receive_traces(request: Request) -> Response:
        conn = db.connect(db_path)
        try:
            ingest_otlp(conn, await request.body())
        finally:
            conn.close()
        return Response(
            ExportTraceServiceResponse().SerializeToString(), media_type="application/x-protobuf"
        )

    app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")
    return app
