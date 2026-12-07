"""FastAPI composition root: the same durable runtime powers demo and real modes."""

import hmac
import time
from contextlib import asynccontextmanager
from uuid import uuid4

from fastapi import Depends, FastAPI, Header, HTTPException, Query, Request
from fastapi.responses import JSONResponse, StreamingResponse

from .base.log import RequestLogger
from .base.types.api import (
    ClarificationRequest,
    MessageRequest,
    SessionCreate,
    VideoSubmission,
    public_view,
)
from .base.types.runtime import RuntimeBusy, RuntimeNotFound, RuntimeValidationError
from .config import Settings
from .controllers.events import event_stream
from .demo_app import create_lifecycle_demo


def create_app(
    settings: Settings | None = None,
    *,
    service=None,
    model=None,
    gateway=None,
    tools=None,
    artifact_storage=None,
) -> FastAPI:
    settings = settings or Settings()
    logger = RequestLogger(settings.runtime_dir / "requests.jsonl")

    @asynccontextmanager
    async def lifespan(app):
        nonlocal service
        if service is None:
            from .agents.demo_model import VideoDemoModel
            from .base.services.media_gateway import DemoMediaGateway, HttpMediaGateway
            from .base.services.model_provider import OpenAICompatibleModel
            from .run_agent import AgentService
            from .tools import get_tools

            selected_model = model or (
                VideoDemoModel()
                if settings.mode == "demo"
                else OpenAICompatibleModel(
                    base_url=settings.model_base_url,
                    api_key=settings.model_api_key.get_secret_value(),
                    model=settings.model_name,
                    timeout=settings.model_timeout_seconds,
                )
            )
            selected_gateway = gateway or (
                DemoMediaGateway()
                if settings.mode == "demo"
                else HttpMediaGateway(
                    settings.gateway_base_url,
                    token=settings.gateway_token.get_secret_value(),
                    token_header=settings.gateway_token_header,
                    llm_api_key=settings.model_api_key.get_secret_value(),
                    artifact_storage=artifact_storage,
                    submit_timeout=settings.gateway_timeout_seconds,
                    query_timeout=settings.gateway_timeout_seconds,
                )
            )
            tool_config = {
                "llm_base_url": settings.model_base_url,
                "tool_model_id": settings.model_name,
                "script_model_id": settings.model_name,
                **settings.tool_config,
            }
            service = AgentService(
                settings.database_url,
                selected_model,
                selected_gateway,
                tools=tools if tools is not None else get_tools(tool_config=tool_config),
                settings=settings,
            )
        app.state.service = service
        demo = create_lifecycle_demo(logger=logger, scheduler=service.scheduler)
        app.state.lifecycle_demo = demo
        front = None
        try:
            await service.startup()
            await demo.startup()
            if settings.gradio_enabled:
                from .base.front import FrontInterface

                class BriefFront(FrontInterface):
                    def gen_request(self, request_id, chat_contents, user_reply, store):
                        return {"message": user_reply}

                front = BriefFront()
                front.chat_application = demo
                await front.mount(app)
            app.state.ready = True
            yield
        finally:
            app.state.ready = False
            if front is not None:
                await front.shutdown()
            await demo.shutdown()
            await service.shutdown()

    app = FastAPI(title="Fast Video Agent", version="0.1.0", lifespan=lifespan)
    app.state.ready = False
    app.state.settings = settings
    app.state.logger = logger
    prefix = settings.api_prefix.rstrip("/")

    @app.middleware("http")
    async def record_request(request, call_next):
        request_id = request.headers.get("x-request-id", "")[:128] or uuid4().hex
        request.state.request_id = request_id
        started = time.perf_counter()
        status = 500
        try:
            expected = settings.service_token.get_secret_value()
            if expected and request.url.path not in {"/health", "/docs", "/redoc", "/openapi.json"}:
                supplied = request.headers.get("x-video-agent-service-token", "")
                if not hmac.compare_digest(supplied, expected):
                    status = 401
                    return JSONResponse(
                        status_code=401,
                        content={"detail": "invalid video agent service token"},
                        headers={"x-request-id": request_id},
                    )
            response = await call_next(request)
            status = response.status_code
            response.headers["x-request-id"] = request_id
            return response
        finally:
            logger.write(
                request_id=request_id,
                method=request.method,
                path=request.url.path,
                status=status,
                duration_ms=round((time.perf_counter() - started) * 1000, 3),
            )

    async def authenticate(x_video_agent_service_token: str | None = Header(default=None)):
        expected = settings.service_token.get_secret_value()
        if expected and not hmac.compare_digest(x_video_agent_service_token or "", expected):
            raise HTTPException(401, "invalid video agent service token")

    secured = [Depends(authenticate)]

    @app.exception_handler(Exception)
    async def runtime_exception(request, error):
        # Domain classes are imported lazily so importing an ASGI app never starts a worker.
        name = type(error).__name__
        status = {
            "RuntimeNotFound": 404,
            "RuntimeBusy": 409,
            "RuntimeValidationError": 422,
            "ValidationError": 422,
        }.get(name, 500)
        message = str(error) if status != 500 else "request failed; inspect logs using requestId"
        logger.write(
            request_id=getattr(request.state, "request_id", ""),
            method="exception",
            error_type=name,
            status=status,
        )
        return JSONResponse(
            status_code=status,
            content={
                "error": name,
                "message": message,
                "requestId": getattr(request.state, "request_id", ""),
            },
        )

    for domain_error in (RuntimeNotFound, RuntimeBusy, RuntimeValidationError):
        app.add_exception_handler(domain_error, runtime_exception)

    @app.get("/health")
    async def health():
        if not app.state.ready:
            return JSONResponse(status_code=503, content={"status": "starting"})
        from sqlalchemy import text

        try:
            # A real database probe, not merely a process-liveness flag.
            async with app.state.service.repository.engine.connect() as connection:
                await connection.execute(text("SELECT 1"))
            if settings.worker_enabled and not await app.state.service.lease.held():
                return JSONResponse(status_code=503, content={"status": "unhealthy", "worker": "lease_lost"})
        except Exception as error:
            logger.write(method="health", status="failed", error_type=type(error).__name__)
            return JSONResponse(
                status_code=503, content={"status": "unhealthy", "database": "unavailable"}
            )
        return {
            "status": "ok",
            "mode": settings.mode,
            "simulated": settings.mode == "demo",
            "database": "ok",
            "workerEnabled": settings.worker_enabled,
            "externalServices": "simulated" if settings.mode == "demo" else "configured_not_probed",
        }

    @app.post(f"{prefix}/video-tasks/submit", status_code=202, dependencies=secured)
    async def submit(body: VideoSubmission):
        return public_view(
            await app.state.service.submit(body.model_dump(by_alias=True, exclude_none=True))
        )

    @app.get(f"{prefix}/video-tasks/{{task_id}}", dependencies=secured)
    async def get_task(task_id: str):
        return public_view(await app.state.service.get_task(task_id))

    @app.post(f"{prefix}/video-tasks/{{task_id}}/cancel", dependencies=secured)
    async def cancel_task(task_id: str):
        return public_view(await app.state.service.cancel(task_id))

    @app.post(f"{prefix}/sessions", status_code=201, dependencies=secured)
    async def create_session(body: SessionCreate):
        # Agent version is selected by server configuration, never user metadata.
        payload = body.model_dump(by_alias=True, exclude_none=True)
        payload["metadata"] = {
            key: value
            for key, value in body.metadata.items()
            if key not in {"agentVersion", "agent_version", "tool_config"}
        }
        return public_view(await app.state.service.create_session(payload))

    @app.get(f"{prefix}/sessions/{{session_id}}", dependencies=secured)
    async def get_session(session_id: str):
        return public_view(await app.state.service.snapshot(session_id))

    @app.post(f"{prefix}/sessions/{{session_id}}/messages", status_code=202, dependencies=secured)
    async def add_message(session_id: str, body: MessageRequest):
        return public_view(await app.state.service.add_message(session_id, body.model_dump()))

    @app.post(f"{prefix}/sessions/{{session_id}}/clarify", status_code=202, dependencies=secured)
    async def clarify(session_id: str, body: ClarificationRequest):
        return public_view(await app.state.service.clarify(session_id, body.model_dump()))

    @app.get(f"{prefix}/sessions/{{session_id}}/assets", dependencies=secured)
    async def assets(session_id: str):
        return [public_view(asset) for asset in await app.state.service.list_assets(session_id)]

    @app.get(f"{prefix}/sessions/{{session_id}}/assets/{{asset_id}}", dependencies=secured)
    async def asset(session_id: str, asset_id: str):
        for item in await app.state.service.list_assets(session_id):
            if str(item["id"]) == asset_id:
                return public_view(item)
        raise HTTPException(404, "asset not found")

    @app.delete(f"{prefix}/sessions/{{session_id}}", dependencies=secured)
    async def cancel_session(session_id: str):
        snapshot = await app.state.service.snapshot(session_id)
        task_id = snapshot.get("task_id") or snapshot.get("taskId")
        if not task_id:
            raise HTTPException(409, "session has no active video task")
        return public_view(await app.state.service.cancel(task_id))

    @app.get(f"{prefix}/sessions/{{session_id}}/events", dependencies=secured)
    async def events(
        session_id: str, request: Request, last_event_id: str | None = Header(default=None)
    ):
        try:
            cursor = int(last_event_id or 0)
            if cursor < 0:
                raise ValueError
        except ValueError as error:
            raise HTTPException(422, "Last-Event-ID must be a nonnegative integer") from error
        await app.state.service.snapshot(session_id)
        return StreamingResponse(
            event_stream(
                app.state.service,
                session_id,
                request,
                after_id=cursor,
                heartbeat=settings.sse_heartbeat_seconds,
                poll_interval=settings.poll_interval_seconds,
            ),
            media_type="text/event-stream",
            headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
        )

    @app.post("/examples/lifecycle", dependencies=secured)
    async def lifecycle(body: MessageRequest, request: Request):
        return await app.state.lifecycle_demo.dispatch(request.state.request_id, body.model_dump())

    @app.get("/log", dependencies=secured)
    async def logs(
        request_id: str | None = None,
        text: str | None = None,
        start: str | None = None,
        end: str | None = None,
        limit: int = Query(default=100, ge=1, le=1000),
    ):
        try:
            return logger.search(
                request_id=request_id, text=text, start=start, end=end, limit=limit
            )
        except ValueError as error:
            raise HTTPException(422, str(error)) from error

    @app.get(f"{prefix}/background-tasks/{{task_id}}", dependencies=secured)
    async def background_task(task_id: str):
        return await app.state.service.scheduler.status(task_id)

    @app.post(f"{prefix}/background-tasks/{{task_id}}/cancel", dependencies=secured)
    async def cancel_background_task(task_id: str):
        return await app.state.service.scheduler.cancel(task_id)

    return app
