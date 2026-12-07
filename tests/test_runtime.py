import asyncio
import json
import time

import pytest
from pydantic import Field
from sqlalchemy import select

from fast_video_agent.agents.demo import VideoDemoModel
from fast_video_agent.base.agent import Agent
from fast_video_agent.base.entities import AsyncTask, Operation, VideoTask
from fast_video_agent.base.services.execution_guard import validate_lineage, validate_review
from fast_video_agent.base.services.media_gateway import DemoMediaGateway
from fast_video_agent.base.tool_async import ToolAsync
from fast_video_agent.base.tool_sync import ToolSync
from fast_video_agent.base.types.model import ModelResponse, ToolCall
from fast_video_agent.base.types.runtime import RuntimeBusy, RuntimeValidationError
from fast_video_agent.base.types.tool import MediaTaskResult, PreparedOperation, ToolInput
from fast_video_agent.run_agent import AgentService


def service(tmp_path, **kwargs):
    settings = {
        "worker_enabled": False,
        "poll_interval_seconds": 0.001,
        **kwargs.pop("settings", {}),
    }
    return AgentService(
        f"sqlite+aiosqlite:///{tmp_path / 'runtime.db'}",
        kwargs.pop("model", VideoDemoModel()),
        kwargs.pop("gateway", DemoMediaGateway(0)),
        settings=settings,
        **kwargs,
    )


async def finish(runtime, task_id, limit=50):
    for _ in range(limit):
        await runtime.tick()
        task = await runtime.get_task(task_id)
        if task["status"] in {"completed", "failed", "cancelled"}:
            return task
    raise AssertionError("Runtime did not terminate")


@pytest.mark.asyncio
@pytest.mark.parametrize("version", ["V1", "V2", "V3"])
async def test_demo_uses_real_durable_lifecycle(tmp_path, version):
    runtime = service(tmp_path)
    await runtime.startup()
    try:
        task = await runtime.submit({"message": "本地演示", "agent_version": version})
        await runtime.tick()
        assert not await runtime.list_assets(task["session_id"]), (
            "SKILL review must precede submission"
        )
        result = await finish(runtime, task["id"])
        assert result["status"] == "completed", result
        assert result["final_video_url"].startswith("demo://")
        assets = await runtime.list_assets(task["session_id"])
        assert len(assets) == 10
        assert all(asset["status"] == "ready" for asset in assets)
        events = await runtime.events(task["session_id"])
        names = [event["event"] for event in events]
        assert names.count("interrupted") >= 6
        assert names.count("resumed") >= 6
        assert names[-1] == "completed"
        cp = await runtime.checkpointer.load_latest(task["session_id"])
        pending = set()
        for message in cp.state["messages"]:
            for call in message.get("tool_calls", []):
                assert call["id"] not in pending
                pending.add(call["id"])
            if message["role"] == "tool":
                assert message["tool_call_id"] in pending
                pending.remove(message["tool_call_id"])
        assert not pending
        async with runtime.repository.sessions() as db:
            tasks = (await db.scalars(select(AsyncTask))).all()
            assert all(task.consumed for task in tasks)
    finally:
        await runtime.shutdown()


@pytest.mark.asyncio
async def test_restart_resumes_sleep_without_resubmitting_and_version_is_sticky(tmp_path):
    first = service(tmp_path)
    await first.startup()
    task = await first.submit({"agent_version": "V3", "message": "restart"})
    await first.tick()
    await first.tick()
    assert (await first.get_task(task["id"]))["status"] == "sleep"
    await first.shutdown()
    second = service(tmp_path, settings={"agent_version": "V1"})
    await second.startup()
    try:
        replay = await second.submit({"session_id": task["session_id"], "agent_version": "V1"})
        assert replay["id"] == task["id"]
        assert (await second.snapshot(task["session_id"]))["agent_version"] == "V3"
        assert (await finish(second, task["id"]))["status"] == "completed"
        async with second.repository.sessions() as db:
            ops = (await db.scalars(select(Operation))).all()
            assert len(ops) == 10
    finally:
        await second.shutdown()


class AmbiguousGateway(DemoMediaGateway):
    submissions = 0

    async def submit(self, operation):
        self.submissions += 1
        raise TimeoutError("connection ended after request write")


@pytest.mark.asyncio
async def test_unknown_submission_is_durable_and_not_retried(tmp_path):
    gateway = AmbiguousGateway()
    runtime = service(tmp_path, gateway=gateway)
    await runtime.startup()
    task = await runtime.submit({"message": "unknown"})
    result = await finish(runtime, task["id"])
    assert result["status"] == "failed"
    assert "unknown" in result["error_message"]
    assert gateway.submissions == 1
    await runtime.shutdown()
    restarted = service(tmp_path, gateway=gateway)
    await restarted.startup()
    try:
        await restarted.tick()
        assert gateway.submissions == 1
        async with restarted.repository.sessions() as db:
            operations = (await db.scalars(select(Operation))).all()
            assert any(op.status == "unknown" for op in operations)
    finally:
        await restarted.shutdown()


@pytest.mark.asyncio
async def test_restart_between_ack_and_planning_retains_results_in_checkpoint(tmp_path):
    runtime = service(tmp_path)
    await runtime.startup()
    task = await runtime.submit({"message": "crash after transaction"})
    await runtime.tick()
    await runtime.tick()
    await runtime._poll()
    await runtime._consume_results()
    cp = await runtime.checkpointer.load_latest(task["session_id"])
    assert cp.state["messages"][-1]["content"].startswith("ASYNC_RESULTS:")
    await runtime.shutdown()
    restarted = service(tmp_path)
    await restarted.startup()
    try:
        assert (await finish(restarted, task["id"]))["status"] == "completed"
        assert len(await restarted.list_assets(task["session_id"])) == 10
    finally:
        await restarted.shutdown()


@pytest.mark.asyncio
async def test_single_consumer_and_readonly_instance(tmp_path):
    first = service(tmp_path)
    await first.startup()
    contender = service(tmp_path, settings={"worker_enabled": True})
    with pytest.raises(RuntimeBusy):
        await contender.startup()
    readonly = service(tmp_path)
    await readonly.startup()
    try:
        task = await readonly.submit({"message": "queued by a reader"})
        assert await readonly.tick() is False
        assert (await readonly.get_task(task["id"]))["status"] == "created"
        await first.tick()
        assert (await readonly.get_task(task["id"]))["status"] == "running"
    finally:
        await readonly.shutdown()
        await first.shutdown()


@pytest.mark.asyncio
async def test_cancel_prevents_future_submissions_and_event_history_has_exact_cursor(tmp_path):
    runtime = service(tmp_path, settings={"event_history_limit": 4})
    await runtime.startup()
    try:
        task = await runtime.submit({"message": "cancel"})
        await runtime.tick()
        await runtime.cancel(task["id"])
        await runtime.tick()
        assert await runtime.list_assets(task["session_id"]) == []
        events = await runtime.events(task["session_id"])
        cursor = await runtime.event_cursor(task["session_id"])
        assert len(events) == 4
        assert cursor["pruned_through"] > 0
        assert cursor["oldest_id"] == events[0]["id"]
        assert cursor["latest_id"] == events[-1]["id"]
        assert len(await runtime.events(task["session_id"], events[-2]["id"])) == 1
    finally:
        await runtime.shutdown()


def test_provenance_checks_and_strict_ordered_skill_review():
    assets = [
        {
            "id": 4,
            "url": "https://example.test/scene.mp4",
            "status": "ready",
            "metadata": {"sceneIndex": 2},
        }
    ]
    with pytest.raises(RuntimeValidationError, match="different scene"):
        validate_lineage({"videoUrl": assets[0]["url"], "sceneIndex": 1}, assets)
    with pytest.raises(RuntimeValidationError, match="does not belong"):
        validate_lineage({"inputAssetId": 99}, assets)
    assert validate_lineage({"videoUrl": assets[0]["url"], "sceneIndex": 2}, assets) == [4]
    first = [
        {
            "name": "gen_scripts",
            "arguments": {"scriptsRequirements": [{"prompt": "before", "charNum": 50}]},
        },
        {"name": "select_tts", "arguments": {"ttsStrategy": {"tts_suggestion": "calm"}}},
    ]
    edited = json.loads(json.dumps(first))
    edited[0]["arguments"]["scriptsRequirements"][0]["prompt"] = "after"
    validate_review(first, edited, "V3")
    with pytest.raises(RuntimeValidationError):
        validate_review(first, list(reversed(edited)), "V3")
    changed = json.loads(json.dumps(first))
    changed[1]["arguments"]["ttsStrategy"]["tts_suggestion"] = "other identity"
    with pytest.raises(RuntimeValidationError):
        validate_review(first, changed, "V3")


@pytest.mark.asyncio
async def test_untrusted_tool_config_never_enters_checkpoint(tmp_path):
    runtime = service(tmp_path)
    await runtime.startup()
    try:
        task = await runtime.submit(
            {"message": "hello", "tool_config": {"apiKey": "untrusted-secret"}}
        )
        cp = await runtime.checkpointer.load_latest(task["session_id"])
        assert "untrusted-secret" not in json.dumps(cp.state)
    finally:
        await runtime.shutdown()


class BatchInput(ToolInput):
    scenes: list[int] = Field(min_length=1)
    sceneIndexs: list[int]


class BatchTool(ToolAsync):
    name = "batch_media"
    description = "test scene processing"
    input_model = BatchInput

    async def prepare(self, arguments, context):
        return [
            PreparedOperation(
                namespace="test",
                service_key="video",
                config={"scene": scene},
                asset_type="video",
                metadata={"sceneIndex": scene},
            )
            for scene in arguments["scenes"]
        ]


class BatchModel:
    async def complete(self, messages, tools=None, **options):
        facts = json.loads(messages[-1]["content"].split(":", 1)[1])
        ready = {
            asset["metadata"]["sceneIndex"]
            for asset in facts["assets"]
            if asset["status"] == "ready"
        }
        if ready == {1, 2}:
            return ModelResponse(content="completed")
        scenes = [scene for scene in [1, 2] if scene not in ready]
        return ModelResponse(
            tool_calls=[
                ToolCall(
                    id=str(len(messages)),
                    name="batch_media",
                    arguments={"scenes": scenes, "sceneIndexs": scenes},
                )
            ]
        )


class PartialFailureGateway(DemoMediaGateway):
    def __init__(self, always_fail=False):
        super().__init__(0)
        self.counts = {}
        self.always_fail = always_fail

    async def submit(self, operation):
        scene = operation.config["scene"]
        self.counts[scene] = self.counts.get(scene, 0) + 1
        return await super().submit(operation)

    async def query(self, task_id, operation):
        scene = operation.config["scene"]
        if self.always_fail or (scene == 2 and self.counts[scene] == 1):
            return MediaTaskResult(status="failed", error="Confirmed provider failure")
        return MediaTaskResult(status="completed", output_urls=[f"demo://scene-{scene}.mp4"])


@pytest.mark.asyncio
async def test_partial_failure_only_retries_failed_scene(tmp_path):
    gateway = PartialFailureGateway()
    runtime = service(
        tmp_path,
        model=BatchModel(),
        gateway=gateway,
        tools={"batch_media": BatchTool()},
        agents={"V2": Agent()},
    )
    await runtime.startup()
    try:
        task = await runtime.submit({"message": "partial"})
        assert (await finish(runtime, task["id"]))["status"] == "completed"
        assert gateway.counts == {1: 1, 2: 2}
    finally:
        await runtime.shutdown()


@pytest.mark.asyncio
async def test_confirmed_failure_retry_budget_is_per_scene(tmp_path):
    gateway = PartialFailureGateway(always_fail=True)
    runtime = service(
        tmp_path,
        model=BatchModel(),
        gateway=gateway,
        tools={"batch_media": BatchTool()},
        agents={"V2": Agent()},
        settings={"max_retries": 1},
    )
    await runtime.startup()
    try:
        task = await runtime.submit({"message": "failure"})
        result = await finish(runtime, task["id"])
        assert result["status"] == "failed"
        assert "retry budget" in result["error_message"]
        assert gateway.counts == {1: 2, 2: 2}
    finally:
        await runtime.shutdown()


@pytest.mark.asyncio
async def test_confirmed_external_ids_recover_before_sleep_transition(tmp_path):
    runtime = service(tmp_path)
    await runtime.startup()
    task = await runtime.submit({"message": "pre sleep"})
    await runtime.tick()
    await runtime.tick()
    async with runtime.repository.sessions.begin() as db:
        row = await db.get(VideoTask, task["id"])
        row.status, row.waiting_reason = "running", None
        operation = await db.scalar(select(Operation).order_by(Operation.id))
        operation.status = "reserved"  # submit ID committed, final operation marker not committed.
    await runtime.shutdown()
    restarted = service(tmp_path)
    await restarted.startup()
    try:
        assert (await restarted.get_task(task["id"]))["status"] == "sleep"
        assert (await finish(restarted, task["id"]))["status"] == "completed"
        assert len(await restarted.list_assets(task["session_id"])) == 10
    finally:
        await restarted.shutdown()


@pytest.mark.asyncio
async def test_stream_events_are_observable_before_completion_and_cancel_stops_step(tmp_path):
    reached, release = asyncio.Event(), asyncio.Event()

    class Streaming:
        async def stream(self, messages, tools=None, **options):
            yield ModelResponse(content="first delta")
            reached.set()
            await release.wait()
            yield ModelResponse(content="second delta")

    runtime = service(tmp_path, model=Streaming())
    await runtime.startup()
    try:
        task = await runtime.submit({"message": "stream"})
        tick = asyncio.create_task(runtime.tick())
        await asyncio.wait_for(reached.wait(), 2)
        events = await runtime.events(task["session_id"])
        assert any(
            event["event"] == "stream" and event["data"]["content"] == "first delta"
            for event in events
        )
        await runtime.cancel(task["id"])
        release.set()
        await tick
        assert (await runtime.get_task(task["id"]))["status"] == "cancelled"
    finally:
        release.set()
        await runtime.shutdown()


@pytest.mark.asyncio
async def test_custom_agent_hooks_and_clarification_resume(tmp_path):
    observed = set()

    class CustomAgent(Agent):
        def set_params(self):
            observed.add("params")
            return {"max_iterations": 8}

        def update_by_config(self, values):
            observed.add("config")

        def extend_tool_context(self, context):
            observed.add("context")
            return context

        def evaluate_replan(self, messages, calls):
            observed.add("replan")
            return None

        def build_tools(self, registry):
            observed.add("tools")
            return registry

    class Question(ToolSync):
        name, description, input_model = "question", "Ask a question", ToolInput

        async def execute(self, arguments, context):
            return {
                "status": "interrupted",
                "questions": [{"id": "style", "question": "What style?"}],
            }

    class Finish(ToolSync):
        name, description, input_model = "finish", "Complete the video", ToolInput

        async def execute(self, arguments, context):
            return {"type": "video", "url": "demo://finished.mp4", "data": {}}

    class Planner:
        async def complete(self, messages, tools=None, **options):
            facts = json.loads(messages[-1]["content"].split(":", 1)[1])
            if facts["assets"]:
                return ModelResponse(content="done")
            answered = any(message.get("content") == "calm" for message in messages)
            return ModelResponse(
                tool_calls=[
                    ToolCall(
                        id=str(len(messages)),
                        name="finish" if answered else "question",
                        arguments={},
                    )
                ]
            )

    runtime = service(
        tmp_path,
        model=Planner(),
        tools={"question": Question(), "finish": Finish()},
        agents={"V2": CustomAgent()},
    )
    await runtime.startup()
    try:
        task = await runtime.submit(
            {"message": "please clarify", "video_result": {"metadata": None}}
        )
        await runtime.tick()
        snapshot = await runtime.snapshot(task["session_id"])
        assert snapshot["status"] == "awaiting_clarification"
        assert snapshot["clarification"][0]["id"] == "style"
        await runtime.clarify(task["session_id"], {"message": "calm"})
        assert (await finish(runtime, task["id"]))["status"] == "completed"
        assert observed == {"params", "config", "context", "replan", "tools"}
    finally:
        await runtime.shutdown()


@pytest.mark.asyncio
async def test_checkpoint_write_failure_rolls_back_submission_intent(tmp_path, monkeypatch):
    gateway = PartialFailureGateway()
    runtime = service(
        tmp_path,
        model=BatchModel(),
        gateway=gateway,
        tools={"batch_media": BatchTool()},
        agents={"V2": Agent()},
    )
    await runtime.startup()
    try:
        task = await runtime.submit({"message": "checkpoint failure"})
        original = runtime.checkpointer.save

        async def broken(*args, **kwargs):
            raise OSError("checkpoint storage unavailable")

        monkeypatch.setattr(runtime.checkpointer, "save", broken)
        with pytest.raises(OSError):
            await runtime.tick()
        assert gateway.counts == {}, "Checkpoint failure must occur before external submission"
        assert (await runtime.get_task(task["id"]))["status"] != "sleep"
        assert await runtime.list_assets(task["session_id"]) == []
        monkeypatch.setattr(runtime.checkpointer, "save", original)
        assert (await finish(runtime, task["id"]))["status"] == "completed"
    finally:
        await runtime.shutdown()


@pytest.mark.asyncio
async def test_checkpoint_failure_during_consumption_rolls_back_ack(tmp_path, monkeypatch):
    runtime = service(tmp_path)
    await runtime.startup()
    try:
        task = await runtime.submit({"message": "atomic ack"})
        await runtime.tick()
        await runtime.tick()
        await runtime._poll()
        original = runtime.checkpointer.save

        async def broken(*args, **kwargs):
            raise OSError("checkpoint transaction failed")

        monkeypatch.setattr(runtime.checkpointer, "save", broken)
        with pytest.raises(OSError):
            await runtime._consume_results()
        assert (await runtime.get_task(task["id"]))["status"] == "sleep"
        async with runtime.repository.sessions() as db:
            rows = (await db.scalars(select(AsyncTask))).all()
            assert all(not row.consumed for row in rows)
        monkeypatch.setattr(runtime.checkpointer, "save", original)
        assert (await finish(runtime, task["id"]))["status"] == "completed"
        assert len(await runtime.list_assets(task["session_id"])) == 10
    finally:
        await runtime.shutdown()


@pytest.mark.asyncio
async def test_missing_checkpoint_fails_without_resubmitting(tmp_path):
    runtime = service(tmp_path)
    await runtime.startup()
    task = await runtime.submit({"message": "missing checkpoint"})
    await runtime.tick()
    await runtime.tick()
    await runtime.checkpointer.clear(task["session_id"])
    await runtime.shutdown()
    restarted = service(tmp_path)
    await restarted.startup()
    try:
        result = await restarted.get_task(task["id"])
        assert result["status"] == "failed"
        assert "checkpoint" in result["error_message"]
        await restarted.tick()
        assert len(await restarted.list_assets(task["session_id"])) == 3
    finally:
        await restarted.shutdown()


@pytest.mark.asyncio
@pytest.mark.parametrize("failure", ["deadline", "query_error"])
async def test_unknown_async_timeout_never_resubmits(tmp_path, failure):
    class Unavailable(PartialFailureGateway):
        async def query(self, task_id, operation):
            if failure == "query_error":
                raise ConnectionError("status endpoint unavailable")
            return MediaTaskResult(status="pending")

    gateway = Unavailable()
    runtime = service(
        tmp_path,
        model=BatchModel(),
        gateway=gateway,
        tools={"batch_media": BatchTool()},
        agents={"V2": Agent()},
        settings={"max_poll_errors": 2, "task_timeout_seconds": 1},
    )
    await runtime.startup()
    try:
        task = await runtime.submit({"message": "unknown query"})
        await runtime.tick()
        for _ in range(3):
            async with runtime.repository.sessions.begin() as db:
                for row in (await db.scalars(select(AsyncTask))).all():
                    row.next_poll_at = 0
                    if failure == "deadline":
                        row.created_at = time.time() - 20
            await runtime.tick()
        result = await runtime.get_task(task["id"])
        assert result["status"] == "failed"
        assert "timed out" in result["error_message"]
        assert gateway.counts == {1: 1, 2: 1}
    finally:
        await runtime.shutdown()


@pytest.mark.asyncio
async def test_reordered_completed_batch_reuses_existing_work(tmp_path):
    class Reordering(BatchModel):
        repeated = False

        async def complete(self, messages, tools=None, **options):
            facts = json.loads(messages[-1]["content"].split(":", 1)[1])
            if len(facts["assets"]) == 2 and not self.repeated:
                self.repeated = True
                return ModelResponse(
                    tool_calls=[
                        ToolCall(
                            id="reordered",
                            name="batch_media",
                            arguments={"scenes": [2, 1], "sceneIndexs": [2, 1]},
                        )
                    ]
                )
            return await super().complete(messages, tools=tools, **options)

    class Success(PartialFailureGateway):
        async def query(self, task_id, operation):
            return MediaTaskResult(
                status="completed", output_urls=[f"demo://scene-{operation.config['scene']}.mp4"]
            )

    gateway = Success()
    runtime = service(
        tmp_path,
        model=Reordering(),
        gateway=gateway,
        tools={"batch_media": BatchTool()},
        agents={"V2": Agent()},
    )
    await runtime.startup()
    try:
        task = await runtime.submit({"message": "reorder"})
        assert (await finish(runtime, task["id"]))["status"] == "completed"
        assert gateway.counts == {1: 1, 2: 1}
    finally:
        await runtime.shutdown()


@pytest.mark.asyncio
async def test_v3_video_info_is_replaced_with_trusted_summary(tmp_path):
    class Tampering(VideoDemoModel):
        async def complete(self, messages, tools=None, **options):
            response = await super().complete(messages, tools, **options)
            for call in response.tool_calls:
                if call.name in {"select_tts", "select_background_music"}:
                    call.arguments["videoInfo"] = {"total_scenes": 9999, "duration_seconds": 9999}
            return response

    runtime = service(tmp_path, model=Tampering())
    await runtime.startup()
    try:
        await runtime.submit(
            {
                "agent_version": "V3",
                "video_result": {"metadata": {"duration_seconds": 9}, "scenes": []},
            }
        )
        await runtime.tick()
        await runtime.tick()
        async with runtime.repository.sessions() as db:
            operations = (
                await db.scalars(select(Operation).where(Operation.tool_name == "select_tts"))
            ).all()
            assert operations[0].arguments["videoInfo"] == {
                "total_scenes": 0,
                "duration_seconds": 9,
            }
    finally:
        await runtime.shutdown()


def test_video_completion_requires_tts_in_final_video_lineage():
    from fast_video_agent.agents import OrchestratorAgentV2

    assets = [
        {
            "id": 1,
            "label": "gen_tts_cosyvoice",
            "type": "audio",
            "status": "ready",
            "url": "https://example.test/tts.wav",
            "parent_asset_ids": [],
        },
        {
            "id": 2,
            "label": "add_background_music",
            "type": "video",
            "status": "ready",
            "url": "https://example.test/final.mp4",
            "parent_asset_ids": [],
        },
    ]
    agent = OrchestratorAgentV2()
    assert agent.should_accept_no_tool_response("done", assets) is None
    assets[1]["parent_asset_ids"] = [1]
    assert agent.should_accept_no_tool_response("done", assets) == assets[1]["url"]
