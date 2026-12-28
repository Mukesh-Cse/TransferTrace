import json
import logging
from contextlib import ExitStack, asynccontextmanager
from pathlib import Path
from secrets import compare_digest
from uuid import UUID

from fastapi import APIRouter, Depends, FastAPI, HTTPException, Request, Response
from fastapi.responses import JSONResponse
from fastapi.security import HTTPBasic, HTTPBasicCredentials
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from langgraph.checkpoint.postgres import PostgresSaver
from langgraph.checkpoint.sqlite import SqliteSaver
from prometheus_client import CONTENT_TYPE_LATEST, generate_latest
from sqlalchemy import text
from starlette.types import ASGIApp, Receive, Scope, Send

from payment_review.config import Settings
from payment_review.models import CaseInput, ReviewInput
from payment_review.provider import OfflineProvider, Provider, VertexProvider
from payment_review.retrieval import PolicyIndex, corpus
from payment_review.routing import EXAMPLES, Router
from payment_review.storage import Cases, lock_schema
from payment_review.telemetry import Telemetry
from payment_review.workflow import ReviewService, WorkflowError, build_graph

LIMIT_BYTES = 16_384
ROOT = Path(__file__).parent
security = HTTPBasic(auto_error=False)
log = logging.getLogger("uvicorn.error")


class RequestLimits:
    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http" or scope["method"] not in {"POST", "PUT"}:
            await self.app(scope, receive, send)
            return
        headers = dict(scope["headers"])
        if headers.get(b"sec-fetch-site") == b"cross-site":
            await JSONResponse({"detail": "cross_site_write"}, 403)(scope, receive, send)
            return
        if headers.get(b"content-type", b"").split(b";", 1)[0].strip() != b"application/json":
            await JSONResponse({"detail": "json_required"}, 415)(scope, receive, send)
            return
        body = bytearray()
        while True:
            message = await receive()
            if message["type"] == "http.disconnect":
                return
            body.extend(message.get("body", b""))
            if len(body) > LIMIT_BYTES:
                await JSONResponse({"detail": "body_too_large"}, 413)(scope, receive, send)
                return
            if not message.get("more_body", False):
                break

        async def replay():
            return {"type": "http.request", "body": bytes(body), "more_body": False}

        await self.app(scope, replay, send)


def make_app(settings: Settings | None = None, provider: Provider | None = None) -> FastAPI:
    settings = settings or Settings.from_env()
    metrics = Telemetry()

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        settings.validate()
        active = provider or (
            VertexProvider(settings) if settings.mode == "vertex" else OfflineProvider()
        )
        with ExitStack() as stack:
            cases = Cases(settings)
            stack.callback(cases.engine.dispose)
            cases.setup()
            index = PolicyIndex(cases, active)
            index.setup()
            index.ingest(corpus())
            if settings.database_url:
                checkpoint = stack.enter_context(
                    PostgresSaver.from_conn_string(settings.database_url)
                )
                with cases.engine.begin() as conn:
                    lock_schema(conn, cases.postgres)
                    checkpoint.setup()
            else:
                checkpoint = stack.enter_context(
                    SqliteSaver.from_conn_string(str(settings.data_dir / "graph.db"))
                )
            graph = build_graph(index, Router(), active, checkpoint, metrics)
            app.state.service = ReviewService(cases, graph, metrics)
            app.state.database = cases
            yield

    app = FastAPI(title="TransferTrace", version="0.1.0", lifespan=lifespan, redoc_url=None)
    app.add_middleware(RequestLimits)
    app.mount("/static", StaticFiles(directory=ROOT / "static"), name="static")
    templates = Jinja2Templates(directory=ROOT / "templates")

    @app.middleware("http")
    async def headers(request: Request, call_next):
        response = await call_next(request)
        response.headers["Cache-Control"] = "no-store"
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["Referrer-Policy"] = "no-referrer"
        response.headers["Content-Security-Policy"] = (
            "default-src 'self'; script-src 'self'; style-src 'self'; "
            "frame-ancestors 'none'; base-uri 'none'; form-action 'self'"
        )
        if request.url.path == "/docs":
            # FastAPI's Swagger UI uses a fixed CDN and an inline configuration block.
            response.headers["Content-Security-Policy"] = (
                "default-src 'self'; script-src 'self' 'unsafe-inline' https://cdn.jsdelivr.net; "
                "style-src 'self' 'unsafe-inline' https://cdn.jsdelivr.net; "
                "img-src 'self' data:; frame-ancestors 'none'; base-uri 'none'"
            )
        return response

    def authenticate(credentials: HTTPBasicCredentials | None = Depends(security)) -> str:
        if not settings.password:
            return settings.reviewer
        if credentials:
            same_name = compare_digest(credentials.username.encode(), settings.reviewer.encode())
            same_password = compare_digest(
                credentials.password.encode(), settings.password.encode()
            )
            if same_name and same_password:
                return settings.reviewer
        raise HTTPException(401, "sign_in_required", headers={"WWW-Authenticate": "Basic"})

    @app.exception_handler(WorkflowError)
    def workflow_error(_request: Request, error: WorkflowError):
        return JSONResponse({"detail": error.code}, status_code=error.status)

    @app.get("/health/live")
    def live() -> dict[str, str]:
        return {"status": "ok"}

    @app.get("/health/ready")
    def ready(request: Request):
        try:
            with request.app.state.database.engine.connect() as conn:
                conn.execute(text("SELECT 1"))
        except Exception:
            return JSONResponse({"status": "unavailable"}, status_code=503)
        return {"status": "ready", "mode": settings.mode}

    protected = APIRouter(dependencies=[Depends(authenticate)])

    @protected.get("/")
    def workspace(request: Request):
        return templates.TemplateResponse(
            request,
            "index.html",
            {
                "asset_root": "/static",
                "mode": settings.mode,
                "mode_label": "Vertex AI" if settings.mode == "vertex" else "Offline workspace",
                "docs_url": "/docs",
                "docs_label": "API documentation",
                "footer_note": "Synthetic workflow for demonstration. No live payment actions.",
            },
        )

    @protected.get("/metrics", include_in_schema=False)
    def prometheus() -> Response:
        return Response(generate_latest(metrics.registry), media_type=CONTENT_TYPE_LATEST)

    @protected.get("/api/examples")
    def examples() -> dict:
        return EXAMPLES

    @protected.post("/api/validate")
    def validate_case(case: CaseInput) -> CaseInput:
        return case

    @protected.get("/api/cases")
    def cases(request: Request) -> dict:
        service: ReviewService = request.app.state.service
        return {"ids": service.cases.ids()}

    @protected.put("/api/cases/{case_id}")
    def create(case_id: UUID, case: CaseInput, request: Request) -> dict:
        return request.app.state.service.create(case_id, case)

    @protected.get("/api/cases/{case_id}")
    def case(case_id: UUID, request: Request) -> dict:
        return request.app.state.service.get(case_id)

    @protected.post("/api/cases/{case_id}/review")
    def review(
        case_id: UUID, value: ReviewInput, request: Request, actor: str = Depends(authenticate)
    ) -> dict:
        result = request.app.state.service.review(case_id, value, actor)
        log.info(json.dumps({"event": "review_saved", "phase": result["phase"]}))
        return result

    app.include_router(protected)
    return app


app = make_app()
