import pytest

from fast_video_agent.agents.demo import VideoDemoModel
from fast_video_agent.base.services.media_gateway import DemoMediaGateway
from fast_video_agent.base.types.runtime import RuntimeValidationError
from fast_video_agent.run_agent import AgentService


def runtime(tmp_path):
    return AgentService(
        f"sqlite+aiosqlite:///{tmp_path / 'jobs.db'}",
        VideoDemoModel(),
        DemoMediaGateway(0),
        settings={"worker_enabled": False},
    )


@pytest.mark.asyncio
async def test_delayed_jobs_survive_restart_replace_and_cancel(tmp_path):
    first = runtime(tmp_path)
    calls = []

    async def handler(payload):
        calls.append(payload)
        return {"handled": payload}

    first.scheduler.register("echo", handler)
    await first.startup()
    initial = await first.scheduler.submit("echo", {"value": 1}, task_id="same", delay_seconds=3600)
    await first.scheduler.tick()
    assert not calls
    replaced = await first.scheduler.submit("echo", {"value": 2}, task_id="same", delay_seconds=0)
    assert initial["id"] == replaced["id"]
    await first.scheduler.submit("echo", {"cancel": True}, task_id="cancelled", delay_seconds=0)
    await first.scheduler.cancel("cancelled")
    await first.shutdown()
    second = runtime(tmp_path)
    second.scheduler.register("echo", handler)
    await second.startup()
    try:
        await second.scheduler.tick()
        assert calls == [{"value": 2}]
        assert (await second.scheduler.status("same"))["status"] == "completed"
        assert (await second.scheduler.status("cancelled"))["status"] == "cancelled"
        await second.scheduler.tick()
        assert len(calls) == 1
        with pytest.raises(RuntimeValidationError):
            await second.scheduler.submit("echo", {"different": True}, task_id="same")
    finally:
        await second.shutdown()


@pytest.mark.asyncio
async def test_handler_failure_is_persisted_and_retry_is_bounded(tmp_path):
    service = runtime(tmp_path)
    service.scheduler.max_retries = 0

    async def broken(_payload):
        raise ValueError("failure is visible")

    service.scheduler.register("broken", broken)
    await service.startup()
    try:
        job = await service.scheduler.submit("broken", {})
        await service.scheduler.tick()
        result = await service.scheduler.status(job["id"])
        assert result["status"] == "failed"
        assert result["error"] == "failure is visible"
        assert result["attempts"] == 1
    finally:
        await service.shutdown()
