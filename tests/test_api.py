import asyncio
import json

import httpx
import pytest

from fast_video_agent.application import create_app
from fast_video_agent.config import Settings
from fast_video_agent.controllers.events import event_stream


@pytest.fixture
def settings(tmp_path):
    return Settings(
        _env_file=None,
        database_url=f"sqlite+aiosqlite:///{tmp_path}/agent.db",
        runtime_dir=tmp_path,
        worker_enabled=False,
    )


def submission(**overrides):
    return {
        "videoUrl": "demo://input.mp4",
        "productionStrategy": {},
        "videoResult": {"scenes": []},
        **overrides,
    }


async def test_http_submit_to_completion_and_lifecycle(settings):
    app = create_app(settings)
    async with app.router.lifespan_context(app):
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://test"
        ) as client:
            assert (await client.get("/health")).json()["status"] == "ok"
            response = await client.post("/magic-video-agent/video-tasks/submit", json=submission())
            assert response.status_code == 202, response.text
            task = response.json()
            assert task["taskId"] and task["sessionId"]
            for _ in range(150):
                await app.state.service.tick()
                task = (await client.get(f"/magic-video-agent/video-tasks/{task['taskId']}")).json()
                if task["status"] in {"completed", "failed"}:
                    break
                await asyncio.sleep(0.02)
            assert task["status"] == "completed", task
            assert task["finalVideoUrl"].startswith("demo://")
            assets = (
                await client.get(f"/magic-video-agent/sessions/{task['sessionId']}/assets")
            ).json()
            assert assets
            result = await client.post("/examples/lifecycle", json={"message": "产品 视频"})
            assert result.status_code == 200, result.text
            assert result.json()["simulated"] is True
            logs = (
                await client.get("/log", params={"request_id": result.headers["x-request-id"]})
            ).json()
            assert logs


async def test_auth_validation_idempotency_and_cancel(settings):
    settings.service_token = "integration-secret"
    app = create_app(settings)
    async with app.router.lifespan_context(app):
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://test"
        ) as client:
            assert (await client.get("/health")).status_code == 200
            assert (
                await client.post("/magic-video-agent/video-tasks/submit", json=submission())
            ).status_code == 401
            client.headers["x-video-agent-service-token"] = "integration-secret"
            bad = await client.post(
                "/magic-video-agent/video-tasks/submit",
                json=submission(tool_config={"secret": "bad"}),
            )
            assert bad.status_code == 422
            first = await client.post(
                "/magic-video-agent/video-tasks/submit",
                json=submission(sessionId="local_api_idempotent"),
            )
            assert first.status_code == 202, first.text
            again = await client.post(
                "/magic-video-agent/video-tasks/submit",
                json=submission(sessionId="local_api_idempotent"),
            )
            assert first.json()["taskId"] == again.json()["taskId"]
            task = first.json()
            response = await client.post(f"/magic-video-agent/video-tasks/{task['taskId']}/cancel")
            assert response.json()["status"] == "cancelled"
            assert (
                await client.get(
                    f"/magic-video-agent/sessions/{task['sessionId']}/events",
                    headers={"Last-Event-ID": "bad"},
                )
            ).status_code == 422


class ConnectedRequest:
    async def is_disconnected(self):
        return False


async def test_sse_replay_and_expired_snapshot(settings):
    settings.event_history_limit = 3
    app = create_app(settings)
    async with app.router.lifespan_context(app):
        service = app.state.service
        task = await service.submit(submission())
        session_id = task["session_id"]
        first_events = await service.events(session_id)
        original_id = first_events[0]["id"]
        for _ in range(120):
            await service.tick()
            if (await service.get_task(task["task_id"]))["status"] == "completed":
                break
            await asyncio.sleep(0.02)
        boundary = await service.event_cursor(session_id)
        assert boundary["pruned_through"] >= original_id
        expired = event_stream(service, session_id, ConnectedRequest(), after_id=original_id)
        reset = await anext(expired)
        assert "event: session_state" in reset and '"historyReset": true' in reset
        assert f"id: {boundary['latest_id']}" in reset
        await expired.aclose()
        remaining = await service.events(session_id)
        if len(remaining) >= 2:
            stream = event_stream(
                service, session_id, ConnectedRequest(), after_id=remaining[-2]["id"]
            )
            replay = await asyncio.wait_for(anext(stream), 2)
            assert f"id: {remaining[-1]['id']}" in replay
            json.loads(replay.split("data: ", 1)[1])
            await stream.aclose()


def test_real_configuration_never_silently_uses_demo():
    with pytest.raises(ValueError, match="real 模式缺少配置"):
        Settings(_env_file=None, mode="real")
