import builtins

import httpx
import pytest
from pydantic import BaseModel

from fast_video_agent.base.app import ChatApplication
from fast_video_agent.base.front import FrontInterface
from fast_video_agent.base.http import HttpInterface
from fast_video_agent.base.http_backend import HttpBackendInterface
from fast_video_agent.base.log import RequestLogger
from fast_video_agent.base.reply import ReplyModule


class ChatRequest(BaseModel):
    input: str
    request_id: str = "request"


class ChatHttp(HttpInterface):
    def define_request_format(self):
        return ChatRequest


@pytest.mark.asyncio
async def test_http_validation_get_and_post_and_logs():
    application = ChatApplication()
    application.add_reply_module(ReplyModule(), "reply")
    application.add_http_interface(ChatHttp(), "/chat")
    application.add_http_interface(ChatHttp(method="GET"), "/chat-get", module_name="get-chat")
    await application.startup()
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=application.create_app()), base_url="http://test") as client:
        assert (await client.post("/chat", json={})).status_code == 422
        response = await client.post("/chat", json={"input": "hello", "request_id": "trace"})
        assert response.json() == "[本地演示] hello"
        assert (await client.get("/chat-get")).status_code == 422
        assert (await client.get("/chat-get", params={"input": "GET"})).json() == "[本地演示] GET"
        logs = (await client.get("/log", params={"request_id": "trace"})).json()
        assert logs and all(item["request_id"] == "trace" for item in logs)
        assert (await client.get("/log", params={"start": "invalid"})).status_code == 422
    await application.shutdown()


@pytest.mark.asyncio
async def test_http_error_does_not_expose_exception():
    class Broken(ChatHttp):
        def gen_request(self, **kwargs):
            raise ValueError("secret-password")
    app = ChatApplication()
    app.add_http_interface(Broken(), "/broken")
    await app.startup()
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app.create_app()), base_url="http://test") as client:
        response = await client.post("/broken", json={"input": "x"})
    assert response.status_code == 500
    assert "secret-password" not in response.text
    assert response.json()["request_id"] == "request"
    await app.shutdown()


@pytest.mark.asyncio
async def test_delayed_interface_enqueues_real_handler():
    class Scheduler:
        def __init__(self):
            self.handlers = {}
            self.calls = []
        def register(self, name, handler):
            self.handlers[name] = handler
        async def submit(self, name, payload, **options):
            self.calls.append((name, payload, options))
            return {"id": options["task_id"], "state": "pending"}

    class Delayed(HttpBackendInterface):
        def set_request_execution_delay(self, **kwargs):
            return 10

    scheduler = Scheduler()
    app = ChatApplication(scheduler=scheduler)
    app.add_reply_module(ReplyModule(), "reply")
    app.add_http_backend_interface(Delayed(), "/delayed")
    await app.startup()
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app.create_app()), base_url="http://test") as client:
        response = await client.post("/delayed", json={"input": "hello", "task_id": "job"})
    assert response.json() == {"id": "job", "state": "pending"}
    name, payload, options = scheduler.calls[0]
    assert options == {"task_id": "job", "delay_seconds": 10, "replace_pending": True}
    assert await scheduler.handlers[name](payload) == "[本地演示] hello"
    await app.shutdown()


@pytest.mark.asyncio
async def test_delayed_interface_with_sqlite_scheduler(tmp_path):
    from fast_video_agent.base.services.repository import Repository
    from fast_video_agent.base.services.scheduler import DurableScheduler
    from fast_video_agent.base.services.session_lock import DatabaseLease

    repository = Repository(f"sqlite+aiosqlite:///{tmp_path / 'jobs.db'}")
    await repository.initialize()
    lease = DatabaseLease(repository)
    assert await lease.acquire()
    scheduler = DurableScheduler(repository, lease)
    application = ChatApplication(scheduler=scheduler)
    application.add_reply_module(ReplyModule(), "reply")
    interface = HttpBackendInterface()
    application.add_http_backend_interface(interface, "/scheduled")
    try:
        await application.startup()
        job = await interface.handle_request("scheduled-request", {"input": "persisted", "task_id": "persistent-job"})
        assert job["status"] == "delayed"
        replacement = await interface.handle_request("scheduled-replacement", {"input": "replaced", "task_id": "persistent-job"})
        assert replacement["id"] == job["id"]
        assert await scheduler.tick()
        completed = await scheduler.status("persistent-job")
        assert completed["status"] == "completed"
        assert completed["result"]["value"] == "[本地演示] replaced"
    finally:
        await application.shutdown()
        await lease.release()
        await repository.close()


def test_log_redaction_bounds_and_restart(tmp_path):
    path = tmp_path / "requests.jsonl"
    logger = RequestLogger(path, capacity=2, debug=True)
    logger.write(request_id="1", inputs={"api_key": "private", "text": "Bearer secret.jwt.token", "image": "data:image/png;base64,abc"})
    logger.write(request_id="2", inputs={"prompt": "x" * 2000})
    logger.write(request_id="3", result="safe")
    serialized = path.read_text()
    assert "private" not in serialized and "secret.jwt.token" not in serialized
    assert "data:image/png;base64,abc" not in serialized
    assert len(logger.search()) == 2
    path.write_text(serialized + "broken partial json")
    reopened = RequestLogger(path, capacity=2)
    assert [item["request_id"] for item in reopened.search()] == ["3", "2"]
    assert reopened.search(text="truncated")[0]["request_id"] == "2"
    with pytest.raises(ValueError):
        reopened.search(limit=1001)


@pytest.mark.asyncio
async def test_front_has_independent_session_store_and_optional_import(monkeypatch):
    class Front(FrontInterface):
        def update_store(self, store, **kwargs):
            store.turns = getattr(store, "turns", 0) + 1
            return store
    app = ChatApplication()
    app.add_reply_module(ReplyModule(), "reply")
    front = Front()
    front.chat_application = app
    text, one = await front.interact("hello", [])
    _, two = await front.interact("other", [])
    _, one = await front.interact("again", [], one)
    assert text == "[本地演示] hello"
    assert one.turns == 2 and two.turns == 1
    original_import = builtins.__import__
    def missing_gradio(name, *args, **kwargs):
        if name == "gradio":
            raise ImportError("optional")
        return original_import(name, *args, **kwargs)
    monkeypatch.setattr(builtins, "__import__", missing_gradio)
    with pytest.raises(RuntimeError, match="optional Gradio"):
        await front.mount(app.create_app())
    await app.shutdown()


@pytest.mark.asyncio
async def test_installed_gradio_mounts_and_serves_ui(monkeypatch):
    pytest.importorskip("gradio")
    monkeypatch.setenv("GRADIO_ANALYTICS_ENABLED", "False")
    app = ChatApplication()
    app.add_reply_module(ReplyModule(), "reply")
    interface = app.add_front_interface(FrontInterface(), "front", path="/ui")
    await app.startup()
    try:
        assert interface._blocks.is_running
        assert interface._blocks._queue.stopped is False
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app.create_app()), base_url="http://test") as client:
            response = await client.get("/ui/")
            assert response.status_code == 200
            assert "gradio" in response.text.lower()
    finally:
        await app.shutdown()
    assert interface._blocks.is_running is False


@pytest.mark.asyncio
async def test_root_application_gradio_lifespan_and_global_auth(tmp_path, monkeypatch):
    pytest.importorskip("gradio")
    monkeypatch.setenv("GRADIO_ANALYTICS_ENABLED", "False")
    from fast_video_agent.application import create_app
    from fast_video_agent.config import Settings

    settings = Settings(database_url=f"sqlite+aiosqlite:///{tmp_path / 'ui.db'}",
                        runtime_dir=tmp_path, worker_enabled=False, gradio_enabled=True,
                        service_token="local-ui-token")
    app = create_app(settings)
    async with app.router.lifespan_context(app):
        child = next(route.app for route in app.routes if getattr(route, "path", None) == "/ui")
        blocks = child.get_blocks()
        assert blocks.is_running and not blocks._queue.stopped
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client:
            for path in ["/ui/", "/ui/config", "/ui/gradio_api/info"]:
                assert (await client.get(path)).status_code == 401
            response = await client.get("/ui/", headers={"x-video-agent-service-token": "local-ui-token"})
            assert response.status_code == 200
    assert blocks.is_running is False
