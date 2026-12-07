"""Durable async agent runner.

The database is the source of truth. Before every external submission it records
an intent; after a crash an intent without a confirmed external ID is UNKNOWN,
never retried automatically. Completion consumption and checkpoint advancement
share one transaction, so polling and restart cannot lose a wakeup.
"""

from __future__ import annotations

import asyncio
import inspect
import json
import logging
import random
import time
import uuid
from copy import deepcopy
from datetime import datetime, timezone
from pathlib import Path

from sqlalchemy import delete, func, select, text
from sqlalchemy.exc import IntegrityError

from ...agents import get_agents
from ..entities import Asset, AsyncTask, Event, Operation, Session, VideoTask
from ..types.model import ModelResponse
from ..types.runtime import (
    ASYNC_TERMINAL,
    TERMINAL,
    RuntimeBusy,
    RuntimeNotFound,
    RuntimeValidationError,
    SubmissionUncertain,
)
from ..types.tool import PreparedOperation, ToolContext
from .checkpointer import Checkpointer
from .execution_guard import digest, normalize_arguments, stable_json, validate_lineage, work_keys
from .repository import Repository
from .scheduler import DurableScheduler
from .session_lock import DatabaseLease

logger = logging.getLogger(__name__)


def iso(timestamp):
    return (
        datetime.fromtimestamp(timestamp, timezone.utc).isoformat()
        if timestamp is not None
        else None
    )


def asset_view(asset: Asset) -> dict:
    return {
        "id": asset.id,
        "asset_id": asset.id,
        "session_id": asset.session_id,
        "type": asset.type,
        "status": asset.status,
        "label": asset.label,
        "url": asset.url,
        "data": asset.data,
        "metadata": asset.details,
        "parent_asset_ids": asset.details.get("parent_asset_ids", []),
        "created_at": iso(asset.created_at),
        "updated_at": iso(asset.updated_at),
    }


def task_view(task: VideoTask) -> dict:
    return {
        "id": task.id,
        "task_id": task.id,
        "session_id": task.session_id,
        "status": task.status,
        "final_video_url": task.final_video_url,
        "error_message": task.error_message,
        "message": task.message,
        "waiting_reason": task.waiting_reason,
        "iterations": task.iterations,
        "created_at": iso(task.created_at),
        "updated_at": iso(task.updated_at),
        "completed_at": iso(task.completed_at),
    }


def session_view(session: Session) -> dict:
    return {
        "id": session.id,
        "session_id": session.id,
        "user_id": session.user_id,
        "status": session.status,
        "agent_version": session.version,
        "metadata": session.data,
        "created_at": iso(session.created_at),
        "updated_at": iso(session.updated_at),
    }


class AgentService:
    def __init__(self, database_url: str, model, gateway, tools=None, settings=None, agents=None):
        if tools is None:
            from ...tools import get_tools

            tools = get_tools()
        self.model, self.gateway, self.tools = model, gateway, tools
        self.settings = settings or {}
        self.repository = Repository(database_url)
        self.checkpointer = Checkpointer(self.repository)
        self.lease = DatabaseLease(self.repository, ttl=self.setting("lease_ttl_seconds", 30))
        self.scheduler = DurableScheduler(
            self.repository, self.lease, max_retries=self.setting("max_retries", 2)
        )
        self.agents = agents or get_agents()
        for agent in self.agents.values():
            agent.update_by_config(
                self.settings
                if isinstance(self.settings, dict)
                else self.settings.model_dump()
                if hasattr(self.settings, "model_dump")
                else vars(self.settings)
            )
        self._tick_lock = asyncio.Lock()
        self._worker = self._heartbeat = None
        self._stopped = asyncio.Event()
        self._started = False

    def setting(self, key, default=None):
        return (
            self.settings.get(key, default)
            if isinstance(self.settings, dict)
            else getattr(self.settings, key, default)
        )

    async def startup(self):
        if self._started:
            return
        await self.repository.initialize()
        acquired = await self.lease.acquire()
        if not acquired and self.setting("worker_enabled", True):
            await self.repository.close()
            raise RuntimeBusy(
                "Another runtime consumer holds this database lease; use a single worker"
            )
        self._started = True
        self._stopped.clear()
        if acquired:
            await self.recover()
            self._heartbeat = asyncio.create_task(self._renew_loop(), name="agent-lease-heartbeat")
        if self.setting("worker_enabled", True):
            self._worker = asyncio.create_task(self._worker_loop(), name="agent-runtime-worker")

    async def shutdown(self):
        self._stopped.set()
        for task in (self._worker, self._heartbeat):
            if task:
                task.cancel()
        await asyncio.gather(
            *(task for task in (self._worker, self._heartbeat) if task), return_exceptions=True
        )
        await self.lease.release()
        for dependency in (self.model, self.gateway):
            close = getattr(dependency, "aclose", None)
            if close:
                result = close()
                if inspect.isawaitable(result):
                    await result
        await self.repository.close()
        self._started = False

    async def _renew_loop(self):
        while not self._stopped.is_set():
            await asyncio.sleep(max(self.lease.ttl / 3, 0.25))
            try:
                if not await self.lease.renew():
                    logger.error("Runtime consumer lease lost; stopping worker")
                    if self._worker:
                        self._worker.cancel()
                    return
            except Exception:
                logger.exception("Runtime lease renewal failed")
                if self._worker:
                    self._worker.cancel()
                return

    async def _worker_loop(self):
        while not self._stopped.is_set():
            try:
                await self.tick()
            except Exception:
                logger.exception("Runtime tick failed; durable state will be retried")
            try:
                await asyncio.wait_for(
                    self._stopped.wait(),
                    timeout=max(float(self.setting("poll_interval_seconds", 0.25)), 0.01),
                )
            except TimeoutError:
                pass

    async def _require_lease(self):
        if not await self.lease.held():
            raise RuntimeBusy("Runtime consumer lease expired; state transition aborted")

    def _version(self, payload: dict) -> str:
        explicit = payload.get("agent_version", payload.get("agentVersion"))
        if explicit is not None:
            if explicit not in self.agents:
                raise RuntimeValidationError("agent_version must be V1, V2 or V3")
            return explicit
        weights = self.setting("agent_version_weights", {}) or {}
        positive = [
            (version, value)
            for version, value in weights.items()
            if version in self.agents
            and isinstance(value, (float, int))
            and value > 0
            and value < float("inf")
        ]
        if positive:
            maximum = max(value for _, value in positive)
            return random.choices(
                [version for version, _ in positive],
                [value / maximum for _, value in positive],
                k=1,
            )[0]
        return self.setting("agent_version", "V2")

    @staticmethod
    def _inputs(payload):
        if not isinstance(payload, dict):
            raise RuntimeValidationError("Request must be an object")
        aliases = {
            "videoUrl": "video_url",
            "productionStrategy": "production_strategy",
            "videoResult": "video_result",
            "accountInfo": "account_info",
            "userId": "user_id",
        }
        allowed = {
            "video_url",
            "production_strategy",
            "video_result",
            "account_info",
            "message",
            "biz",
            "channel",
            "user_id",
        }
        clean = {
            aliases.get(key, key): deepcopy(value)
            for key, value in payload.items()
            if aliases.get(key, key) in allowed
        }
        json.dumps(clean, allow_nan=False)
        return clean

    async def create_session(self, payload=None):
        payload = payload or {}
        session_id = str(payload.get("session_id", payload.get("sessionId")) or uuid.uuid4())
        if not session_id or len(session_id) > 64:
            raise RuntimeValidationError("session_id must contain 1–64 characters")
        async with self.repository.sessions.begin() as db:
            existing = await db.get(Session, session_id)
            if existing:
                return session_view(existing)
            session = Session(
                id=session_id,
                user_id=str(payload.get("user_id", payload.get("userId", "anonymous"))),
                version=self._version(payload),
                data={},
            )
            db.add(session)
            await db.flush()
            await self._event(
                db,
                session_id,
                "session_created",
                {"session_id": session_id, "agent_version": session.version},
            )
            return session_view(session)

    async def submit(self, payload: dict):
        inputs = self._inputs(payload)
        session = await self.create_session(payload)
        sid = session["session_id"]
        try:
            async with self.repository.sessions.begin() as db:
                existing = await db.scalar(select(VideoTask).where(VideoTask.session_id == sid))
                if existing:
                    return task_view(existing)
                entity = await db.get(Session, sid)
                strategy = inputs.setdefault("production_strategy", {})
                if not isinstance(strategy, dict):
                    raise RuntimeValidationError("production_strategy must be an object")
                creative = strategy.get("personalized_creatives")
                if isinstance(creative, dict):
                    creative["extra_info"] = ""
                if entity.version in {"V2", "V3"}:
                    if (
                        not isinstance(strategy.get("structure_suggestion"), str)
                        or not strategy["structure_suggestion"].strip()
                    ):
                        strategy["structure_suggestion"] = (
                            "10秒数字人开场；一个clip_label=3混剪分镜，无素材则大字报；5秒数字人收尾。"
                        )
                    strategy["sticker_suggestion"] = []
                video = inputs.setdefault("video_result", {})
                if not isinstance(video, dict):
                    raise RuntimeValidationError("video_result must be an object")
                original_scenes = video.get("scenes", [])
                if not isinstance(original_scenes, list):
                    raise RuntimeValidationError("video_result.scenes must be an array")
                video["text"] = "".join(
                    str(scene.get("transcription", {}).get("text", ""))
                    for scene in original_scenes
                    if isinstance(scene, dict) and scene.get("clip_label") in (1, 2)
                )
                video["scenes"] = [
                    {
                        **scene,
                        "scene_index": index + 1,
                        "clip_index": index + 1,
                        "sub_index": index + 1,
                    }
                    for index, scene in enumerate(
                        scene
                        for scene in original_scenes
                        if isinstance(scene, dict) and scene.get("clip_label") == 3
                    )
                ]
                if not isinstance(video.get("metadata"), dict):
                    video["metadata"] = {}
                video["metadata"]["total_scenes"] = len(video["scenes"])
                task = VideoTask(session_id=sid, inputs=inputs)
                db.add(task)
                await db.flush()
                await self.checkpointer.save(
                    sid,
                    {
                        "messages": [{"role": "user", "content": stable_json(inputs)}],
                        "pending_review": [],
                        "review_errors": 0,
                        "model_errors": 0,
                    },
                    db,
                )
                await self._event(
                    db, sid, "task_created", {"task_id": task.id, "status": "created"}
                )
                return task_view(task)
        except IntegrityError:
            async with self.repository.sessions() as db:
                task = await db.scalar(select(VideoTask).where(VideoTask.session_id == sid))
                if task:
                    return task_view(task)
                raise

    async def get_task(self, task_id):
        async with self.repository.sessions() as db:
            task = await db.get(VideoTask, self._task_id(task_id))
            if not task:
                raise RuntimeNotFound(f"Video task not found: {task_id}")
            return task_view(task)

    @staticmethod
    def _task_id(value):
        try:
            return int(value)
        except (TypeError, ValueError) as exc:
            raise RuntimeValidationError("task_id must be an integer") from exc

    async def snapshot(self, session_id):
        async with self.repository.sessions.begin() as db:
            # sqlite3's legacy mode does not BEGIN on SELECT. Pin the read snapshot
            # explicitly so a later cursor can never skip a concurrent state update.
            if self.repository.database_url.startswith("sqlite"):
                await db.execute(text("BEGIN"))
            session = await db.get(Session, session_id)
            if not session:
                raise RuntimeNotFound(f"Session not found: {session_id}")
            task = await db.scalar(select(VideoTask).where(VideoTask.session_id == session_id))
            pending = (
                await db.scalars(
                    select(AsyncTask).where(
                        AsyncTask.session_id == session_id, AsyncTask.consumed.is_(False)
                    )
                )
            ).all()
            cp = await self.checkpointer.load_latest(session_id, db)
            result = {
                **session_view(session),
                "task_id": task.id if task else None,
                "plan": session.data.get("plan", []),
                "assets": [
                    asset_view(item)
                    for item in (
                        await db.scalars(
                            select(Asset).where(Asset.session_id == session_id).order_by(Asset.id)
                        )
                    ).all()
                ],
                "pending_tasks": [str(item.id) for item in pending],
                "active_agent": f"orchestrator-{session.version}",
                "last_message": task.message if task else "",
                "final_video_url": task.final_video_url if task else None,
                "clarification": cp.state.get("clarification") if cp else None,
            }
            result["event_cursor"] = await self.event_cursor(session_id, db=db)
        result["latest_event_id"] = result["event_cursor"]["latest_id"]
        return result

    async def list_assets(self, session_id):
        async with self.repository.sessions() as db:
            if not await db.get(Session, session_id):
                raise RuntimeNotFound(f"Session not found: {session_id}")
            return [
                asset_view(asset)
                for asset in (
                    await db.scalars(
                        select(Asset).where(Asset.session_id == session_id).order_by(Asset.id)
                    )
                ).all()
            ]

    assets = list_assets

    async def events(self, session_id, after_id=0):
        try:
            after_id = int(after_id or 0)
        except (ValueError, TypeError) as exc:
            raise RuntimeValidationError("Event cursor must be an integer") from exc
        async with self.repository.sessions() as db:
            if not await db.get(Session, session_id):
                raise RuntimeNotFound(f"Session not found: {session_id}")
            return [
                {
                    "id": event.id,
                    "event": event.event,
                    "data": event.data,
                    "created_at": iso(event.created_at),
                }
                for event in (
                    await db.scalars(
                        select(Event)
                        .where(Event.session_id == session_id, Event.id > after_id)
                        .order_by(Event.id)
                    )
                ).all()
            ]

    get_events = events

    async def event_cursor(self, session_id, db=None):
        if db is None:
            async with self.repository.sessions() as db:
                return await self.event_cursor(session_id, db=db)
        session = await db.get(Session, session_id)
        if not session:
            raise RuntimeNotFound(f"Session not found: {session_id}")
        oldest, latest = (
            await db.execute(
                select(func.min(Event.id), func.max(Event.id)).where(Event.session_id == session_id)
            )
        ).one()
        return {
            "oldest_id": oldest or 0,
            "latest_id": latest or 0,
            "pruned_through": session.data.get("event_pruned_through", 0),
        }

    async def _event(self, db, session_id, name, payload):
        event = Event(session_id=session_id, event=name, data={"event": name, **payload})
        db.add(event)
        await db.flush()
        limit = max(int(self.setting("event_history_limit", 1000)), 1)
        cutoff = await db.scalar(
            select(Event.id)
            .where(Event.session_id == session_id)
            .order_by(Event.id.desc())
            .offset(limit)
            .limit(1)
        )
        if cutoff:
            await db.execute(
                delete(Event).where(Event.session_id == session_id, Event.id <= cutoff)
            )
            session = await db.get(Session, session_id)
            session.data = {**session.data, "event_pruned_through": cutoff}
        return event.id

    async def add_message(self, session_id, payload):
        message = payload if isinstance(payload, str) else payload.get("message", "")
        if not isinstance(message, str) or not message.strip():
            raise RuntimeValidationError("message must be nonempty")
        async with self.repository.sessions.begin() as db:
            session = await db.get(Session, session_id)
            if not session:
                raise RuntimeNotFound(f"Session not found: {session_id}")
            task = await db.scalar(select(VideoTask).where(VideoTask.session_id == session_id))
            if task:
                if task.status in TERMINAL:
                    raise RuntimeBusy("Session is terminal; create a new session for another video")
                if task.status == "running":
                    raise RuntimeBusy("Session is currently planning; retry after this step")
                cp = await self.checkpointer.load_latest(session_id, db)
                if not cp:
                    raise RuntimeValidationError("Session checkpoint is missing")
                state = deepcopy(cp.state)
                state["messages"].append({"role": "user", "content": message})
                if task.waiting_reason == "clarification":
                    state.pop("clarification", None)
                    task.status, task.waiting_reason = "created", None
                    session.status = "created"
                await self.checkpointer.save(session_id, state, db)
                return task_view(task)
        return await self.submit({"session_id": session_id, "message": message})

    async def clarify(self, session_id, payload):
        return await self.add_message(
            session_id,
            {"message": payload.get("message") or stable_json(payload.get("answers", payload))},
        )

    async def cancel(self, task_id):
        async with self.repository.sessions.begin() as db:
            task = await db.get(VideoTask, self._task_id(task_id))
            if not task:
                raise RuntimeNotFound(f"Video task not found: {task_id}")
            if task.status not in TERMINAL:
                task.status, task.waiting_reason = "cancelled", None
                task.updated_at = task.completed_at = time.time()
                session = await db.get(Session, task.session_id)
                session.status, session.updated_at = "cancelled", time.time()
                await self._event(
                    db,
                    task.session_id,
                    "cancelled",
                    {
                        "task_id": task.id,
                        "message": "Agent execution cancelled; provider tasks already submitted may still finish",
                    },
                )
            return task_view(task)

    async def cancel_session(self, session_id):
        snapshot = await self.snapshot(session_id)
        if snapshot["task_id"] is None:
            raise RuntimeNotFound("Session has no video task")
        return await self.cancel(snapshot["task_id"])

    async def _fail(self, db, task, error):
        if task.status in TERMINAL:
            return
        task.status, task.error_message, task.waiting_reason = "failed", str(error)[:4000], None
        task.updated_at = task.completed_at = time.time()
        session = await db.get(Session, task.session_id)
        session.status, session.updated_at = "failed", time.time()
        await self._event(
            db,
            task.session_id,
            "error",
            {"task_id": task.id, "message": task.error_message, "recoverable": False},
        )

    async def recover(self):
        await self._require_lease()
        async with self.repository.sessions.begin() as db:
            tasks = (
                await db.scalars(select(VideoTask).where(VideoTask.status.not_in(TERMINAL)))
            ).all()
            for task in tasks:
                unknown = (
                    await db.scalars(
                        select(Operation).where(
                            Operation.session_id == task.session_id,
                            Operation.status.in_(["reserved", "submitting", "unknown"]),
                        )
                    )
                ).all()
                uncertain = []
                for operation in unknown:
                    records = (
                        await db.scalars(
                            select(AsyncTask).where(AsyncTask.operation_id == operation.id)
                        )
                    ).all()
                    if (
                        operation.status != "unknown"
                        and records
                        and all(
                            record.external_id or record.status == "failed" for record in records
                        )
                    ):
                        operation.status = "submitted"
                    else:
                        uncertain.append(operation)
                if uncertain:
                    for operation in uncertain:
                        operation.status, operation.error = (
                            "unknown",
                            "Process stopped with an unconfirmed submission; manual reconciliation required",
                        )
                    await self._fail(
                        db,
                        task,
                        "Submission outcome unknown after restart; automatic resubmission blocked",
                    )
                    continue
                cp = await self.checkpointer.load_latest(task.session_id, db)
                if not cp:
                    await self._fail(db, task, "Missing checkpoint; cannot safely resume")
                    continue
                if task.status == "running":
                    pending = await db.scalar(
                        select(AsyncTask.id)
                        .where(
                            AsyncTask.session_id == task.session_id, AsyncTask.consumed.is_(False)
                        )
                        .limit(1)
                    )
                    task.status, task.waiting_reason = (
                        ("sleep", "async") if pending else ("created", None)
                    )
                    session = await db.get(Session, task.session_id)
                    session.status = task.status
                    await self._event(db, task.session_id, "recovered", {"task_id": task.id})
        await self.scheduler.recover()

    async def tick(self):
        if not self._started:
            raise RuntimeBusy("Call startup() before tick()")
        async with self._tick_lock:
            if not await self.lease.held():
                if not await self.lease.acquire():
                    return False
                await self.recover()
                if self._heartbeat is None or self._heartbeat.done():
                    self._heartbeat = asyncio.create_task(self._renew_loop())
            await self._poll()
            await self._consume_results()
            await self.scheduler.tick()
            async with self.repository.sessions() as db:
                task_id = await db.scalar(
                    select(VideoTask.id)
                    .where(VideoTask.status.in_(["created", "running"]))
                    .order_by(VideoTask.updated_at, VideoTask.id)
                    .limit(1)
                )
            if task_id is not None:
                await self._step(task_id)
            return True

    def _video_info(self, inputs):
        video = inputs.get("video_result", {})
        info = {"total_scenes": len(video.get("scenes", []))}
        duration = video.get("metadata", {}).get("duration_seconds")
        if isinstance(duration, (int, float)) and 0 <= duration < float("inf"):
            info["duration_seconds"] = duration
        return info

    async def _step(self, task_id):
        await self._require_lease()
        async with self.repository.sessions.begin() as db:
            task = await db.get(VideoTask, task_id)
            if task.status not in {"created", "running"}:
                return
            session = await db.get(Session, task.session_id)
            parameters = self.agents[session.version].set_params() or {}
            if task.iterations >= parameters.get(
                "max_iterations", self.setting("max_iterations", 64)
            ):
                await self._fail(db, task, "Maximum planning iterations exceeded")
                return
            cp = await self.checkpointer.load_latest(task.session_id, db)
            if not cp:
                await self._fail(db, task, "Missing checkpoint")
                return
            state = deepcopy(cp.state)
            checkpoint_id = cp.id
            task.status, session.status = "running", "running"
            task.iterations += 1
            task.updated_at = session.updated_at = time.time()
            assets = [
                asset_view(asset)
                for asset in (
                    await db.scalars(
                        select(Asset).where(Asset.session_id == task.session_id).order_by(Asset.id)
                    )
                ).all()
            ]
            context = ToolContext(
                session_id=task.session_id,
                version=session.version,
                inputs=task.inputs,
                assets=assets,
                video_info=self._video_info(task.inputs),
            )
            sid, version = session.id, session.version
            await self._event(
                db,
                sid,
                "thinking",
                {
                    "agent_name": f"orchestrator-{version}",
                    "content": "正在规划下一步",
                    "iteration": task.iterations,
                },
            )
        agent = self.agents[version]
        parameters = agent.set_params() or {}
        extended = agent.extend_tool_context(context)
        context = await extended if inspect.isawaitable(extended) else extended
        if context is None:
            raise RuntimeValidationError("extend_tool_context must return ToolContext")
        available = agent.build_tools(self.tools)
        schemas = [tool.schema() for tool in available.values()]
        if version == "V3":
            for schema in schemas:
                if schema["function"]["name"] in {"select_tts", "select_background_music"}:
                    schema = schema["function"]["parameters"]
                    schema.get("properties", {}).pop("videoInfo", None)
                    schema["required"] = [
                        field for field in schema.get("required", []) if field != "videoInfo"
                    ]
        model_messages = [
            {"role": "system", "content": agent.build_system_prompt()},
            *state["messages"],
        ]
        if state.get("pending_review"):
            skill_text = self._skill_text(state["pending_review"])
            model_messages.append(
                {
                    "role": "system",
                    "content": "已加载 SKILL，本轮必须复核上一批调用，保持素材和分镜对应。\n"
                    + skill_text,
                }
            )
        facts = {
            "assets": assets,
            "video_info": context.video_info,
            "pending_review": state.get("pending_review", []),
        }
        model_messages.append({"role": "system", "content": "RUNTIME_FACTS:" + stable_json(facts)})
        try:
            response = await self._model_response(
                task_id,
                sid,
                version,
                model_messages,
                schemas,
                {
                    **parameters.get("model_options", {}),
                    "thinking": agent.should_enable_thinking(bool(state.get("pending_review"))),
                },
                float(
                    parameters.get(
                        "model_timeout_seconds", self.setting("model_timeout_seconds", 180)
                    )
                ),
            )
            calls = []
            for item in response.tool_calls:
                args = (
                    json.loads(item.arguments)
                    if isinstance(item.arguments, str)
                    else item.arguments
                )
                if not isinstance(args, dict):
                    raise RuntimeValidationError("Tool arguments must be a JSON object")
                if item.name not in available:
                    raise RuntimeValidationError(f"Unknown tool: {item.name}")
                if version == "V3" and item.name in {"select_tts", "select_background_music"}:
                    args = {**args, "videoInfo": context.video_info}
                args = available[item.name].validate(args)
                calls.append(
                    {"id": item.id or uuid.uuid4().hex, "name": item.name, "arguments": args}
                )
            if len({call["id"] for call in calls}) != len(calls):
                raise RuntimeValidationError("Duplicate tool call IDs")
            calls = agent.process_plan_tool_result(calls)
        except RuntimeBusy:
            return
        except Exception as exc:
            await self._planning_error(
                task_id,
                checkpoint_id,
                state,
                str(exc),
                "model_errors",
                1 if version == "V3" else self.setting("max_retries", 2),
            )
            return
        await self._require_lease()
        async with self.repository.sessions.begin() as db:
            task = await db.get(VideoTask, task_id)
            cp = await self.checkpointer.load_latest(sid, db)
            if task.status != "running" or cp.id != checkpoint_id:
                return
            if state.get("pending_review"):
                try:
                    agent.validate_skill_review(state["pending_review"], calls)
                except RuntimeValidationError as exc:
                    state["review_errors"] = state.get("review_errors", 0) + 1
                    state["messages"].append(
                        {
                            "role": "user",
                            "content": str(exc) + "; resend the complete reviewed batch.",
                        }
                    )
                    await self.checkpointer.save(sid, state, db)
                    if state["review_errors"] > 1:
                        await self._fail(db, task, str(exc))
                    return
            guidance = agent.evaluate_replan(state["messages"], calls)
            if guidance:
                state["messages"].append({"role": "user", "content": str(guidance)})
                await self.checkpointer.save(sid, state, db)
                return
            if not calls:
                final_url = agent.should_accept_no_tool_response(
                    response.content, assets, demo=self.setting("mode", "demo") == "demo"
                )
                if not final_url:
                    state["messages"].append(
                        {
                            "role": "user",
                            "content": "尚未具备最终产物；必须完成语音和背景音乐，并使用实际工具输出继续。",
                        }
                    )
                    await self.checkpointer.save(sid, state, db)
                    return
                task.final_video_url = agent.output_result(final_url)
                task.status, task.waiting_reason = "completed", None
                task.completed_at = task.updated_at = time.time()
                session = await db.get(Session, sid)
                session.status, session.updated_at = "completed", time.time()
                state["messages"].append(agent.build_ai_message(response.content, []))
                await self.checkpointer.save(sid, state, db)
                await self._event(
                    db,
                    sid,
                    "completed",
                    {
                        "task_id": task.id,
                        "video_url": task.final_video_url,
                        "simulated": self.setting("mode", "demo") == "demo",
                    },
                )
                return
            if not state.get("pending_review") and any(
                getattr(available[call["name"]], "skill_path", None) for call in calls
            ):
                state["messages"].append(agent.build_ai_message(response.content, calls))
                for call in calls:
                    state["messages"].append(
                        {
                            "role": "tool",
                            "tool_call_id": call["id"],
                            "name": call["name"],
                            "content": stable_json(
                                {
                                    "status": "skill_context_loaded",
                                    "message": "SKILL loaded; tool has not executed. Review and resend this complete batch.",
                                }
                            ),
                        }
                    )
                    await self._event(db, sid, "skill_loaded", {"skill_name": call["name"]})
                state["pending_review"], state["review_errors"] = calls, 0
                await self.checkpointer.save(sid, state, db)
                return
        await self._execute_calls(task_id, state, calls, response.content, context)

    async def _model_response(self, task_id, sid, version, messages, schemas, options, timeout):
        """Provider streaming yields content deltas and complete ToolCall objects."""
        content, calls, chunks, characters = [], {}, 0, 0
        async with asyncio.timeout(timeout):
            if hasattr(self.model, "stream"):
                stream = self.model.stream(messages, tools=schemas, **options)
                async for delta in stream:
                    chunks += 1
                    characters += len(delta.content or "")
                    if chunks > 20_000 or characters > 1_000_000:
                        raise RuntimeValidationError(
                            "Model stream exceeded configured safety bounds"
                        )
                    if not await self._can_execute(task_id):
                        raise RuntimeBusy("Task was cancelled while the model was streaming")
                    if delta.content:
                        content.append(delta.content)
                        async with self.repository.sessions.begin() as db:
                            await self._event(
                                db,
                                sid,
                                "stream",
                                {"agent_name": f"orchestrator-{version}", "content": delta.content},
                            )
                    for call in delta.tool_calls:
                        calls[call.id] = call
                return ModelResponse(content="".join(content), tool_calls=list(calls.values()))
            response = await self.model.complete(messages, tools=schemas, **options)
            if not await self._can_execute(task_id):
                raise RuntimeBusy("Task was cancelled while the model was planning")
            if response.content:
                async with self.repository.sessions.begin() as db:
                    await self._event(
                        db,
                        sid,
                        "stream",
                        {"agent_name": f"orchestrator-{version}", "content": response.content},
                    )
            return response

    def _skill_text(self, calls):
        root = Path(__file__).resolve().parents[2]
        texts = []
        for call in calls:
            skill = getattr(self.tools[call["name"]], "skill_path", None)
            if not skill:
                continue
            path = (root / skill).resolve()
            if not path.is_relative_to(root.resolve()) or not path.is_file():
                texts.append(f"{call['name']}: {self.tools[call['name']].description}")
            else:
                texts.append(path.read_text(encoding="utf-8"))
        return "\n\n".join(texts)

    async def _planning_error(self, task_id, checkpoint_id, state, message, counter, retries):
        await self._require_lease()
        async with self.repository.sessions.begin() as db:
            task = await db.get(VideoTask, task_id)
            cp = await self.checkpointer.load_latest(task.session_id, db)
            if task.status != "running" or cp.id != checkpoint_id:
                return
            state[counter] = state.get(counter, 0) + 1
            state["messages"].append(
                {
                    "role": "user",
                    "content": f"Planning validation error: {message[:1000]}. Correct and resend the tool batch.",
                }
            )
            await self.checkpointer.save(task.session_id, state, db)
            await self._event(
                db,
                task.session_id,
                "error",
                {"message": message[:2000], "recoverable": state[counter] <= retries},
            )
            if state[counter] > retries:
                await self._fail(db, task, f"Planning retries exhausted: {message}")

    async def _execute_calls(self, task_id, state, calls, content, context):
        await self._require_lease()
        prepared_calls = []
        try:
            for call in calls:
                tool = self.tools[call["name"]]
                parents = validate_lineage(call["arguments"], context.assets)
                keys = work_keys(call["name"], call["arguments"])
                operations = (
                    await asyncio.wait_for(
                        tool.prepare(call["arguments"], context),
                        timeout=float(self.setting("tool_prepare_timeout_seconds", 120)),
                    )
                    if tool.is_async
                    else []
                )
                if tool.is_async and not operations:
                    raise RuntimeValidationError(f"{tool.name} did not prepare any operations")
                for operation in operations:
                    if any(
                        str(parent) not in {str(asset["id"]) for asset in context.assets}
                        for parent in operation.source_ids
                    ):
                        raise RuntimeValidationError(
                            "Prepared operation references an asset outside this session"
                        )
                prepared_calls.append((call, operations, parents, keys))
        except Exception as exc:
            async with self.repository.sessions.begin() as db:
                task = await db.get(VideoTask, task_id)
                if task.status == "running":
                    await self._fail(db, task, f"Tool preflight failed: {exc}")
            return
        batch_id = uuid.uuid4().hex
        invocations = []
        await self._require_lease()
        async with self.repository.sessions.begin() as db:
            task = await db.get(VideoTask, task_id)
            if task.status != "running":
                return
            sid = task.session_id
            state["messages"].append(self.agents[context.version].build_ai_message(content, calls))
            state["pending_review"], state["model_errors"] = [], 0
            previous = (
                await db.scalars(
                    select(Operation)
                    .where(Operation.session_id == sid)
                    .order_by(Operation.id.desc())
                )
            ).all()
            for call, operations, parents, keys in prepared_calls:
                fingerprint = digest(
                    {"tool": call["name"], "input": normalize_arguments(call["arguments"])}
                )
                identical = next(
                    (item for item in previous if item.fingerprint == fingerprint), None
                )
                overlapping = None
                failure_counts = dict.fromkeys(keys, 0)
                for item in previous:
                    if item.tool_name != call["name"] or not set(item.work_keys).intersection(keys):
                        continue
                    failed_keys = await self._failed_work_keys(db, item)
                    for key in failed_keys.intersection(keys):
                        failure_counts[key] += 1
                    if any(
                        key not in failed_keys for key in set(item.work_keys).intersection(keys)
                    ):
                        overlapping = overlapping or item
                if any(count > self.setting("max_retries", 2) for count in failure_counts.values()):
                    await self._fail(
                        db, task, "Confirmed-failure retry budget exhausted for this tool or scene"
                    )
                    return
                existing = overlapping
                if existing and existing.status != "failed":
                    if existing.status in {"reserved", "submitting", "unknown"}:
                        await self._fail(
                            db,
                            task,
                            "An identical or overlapping submission has an unknown outcome; automatic resubmission blocked",
                        )
                        return
                    state["messages"].append(
                        {
                            "role": "tool",
                            "tool_call_id": call["id"],
                            "name": call["name"],
                            "content": stable_json(
                                {
                                    "status": "reused" if identical else "blocked",
                                    "operation_id": existing.id,
                                    "result": existing.result,
                                    "message": "Use existing outputs; only new or confirmed failed scenes may be submitted.",
                                }
                            ),
                        }
                    )
                    continue
                if identical:
                    identical.fingerprint = digest(
                        {"previous": fingerprint, "operation_id": identical.id}
                    )
                    await db.flush()
                operation = Operation(
                    session_id=sid,
                    tool_name=call["name"],
                    fingerprint=fingerprint,
                    work_keys=keys,
                    arguments=call["arguments"],
                    status="reserved",
                )
                db.add(operation)
                await db.flush()
                previous.insert(0, operation)
                records = []
                for request in operations:
                    details = {
                        **request.metadata,
                        "parent_asset_ids": sorted(
                            set(
                                [int(value) for value in request.source_ids]
                                or (parents if len(operations) == 1 else [])
                            )
                        ),
                        "operation_id": operation.id,
                        "tool_input": call["arguments"],
                    }
                    scene = request.metadata.get("sceneIndex", call["arguments"].get("sceneIndex"))
                    if scene is not None:
                        details["sceneIndex"] = scene
                    asset = Asset(
                        session_id=sid, type=request.asset_type, label=call["name"], details=details
                    )
                    db.add(asset)
                    await db.flush()
                    record = AsyncTask(
                        session_id=sid,
                        operation_id=operation.id,
                        asset_id=asset.id,
                        batch_id=batch_id,
                        batch_size=sum(len(item[1]) for item in prepared_calls),
                        tool_name=call["name"],
                        prepared=request.model_dump(mode="json"),
                    )
                    db.add(record)
                    await db.flush()
                    records.append((record.id, request))
                    await self._event(db, sid, "asset_registered", {"asset": asset_view(asset)})
                state["messages"].append(
                    {
                        "role": "tool",
                        "tool_call_id": call["id"],
                        "name": call["name"],
                        "content": stable_json(
                            {
                                "status": "submitted" if operations else "executing",
                                "operation_id": operation.id,
                                "task_ids": [record_id for record_id, _ in records],
                            }
                        ),
                    }
                )
                invocations.append((operation.id, call, records, parents))
            await self.checkpointer.save(sid, state, db)
        # Intent and matching tool messages are durable before the first external effect.
        for operation_id, call, records, parents in invocations:
            if not await self._can_execute(task_id):
                return
            if records:
                for record_id, request in records:
                    if not await self._can_execute(task_id):
                        return
                    try:
                        submitted = await asyncio.wait_for(
                            self.gateway.submit(request),
                            timeout=float(
                                request.metadata.get(
                                    "submit_timeout_seconds",
                                    self.setting("submit_timeout_seconds", 180),
                                )
                            ),
                        )
                        if not submitted.external_task_id:
                            raise SubmissionUncertain("Provider returned no external task ID")
                        await self._require_lease()
                        async with self.repository.sessions.begin() as db:
                            record = await db.get(AsyncTask, record_id)
                            record.external_id, record.status, record.updated_at = (
                                submitted.external_task_id,
                                "pending",
                                time.time(),
                            )
                            await self._event(
                                db,
                                context.session_id,
                                "task_submitted",
                                {
                                    "task_id": record.id,
                                    "external_task_id": record.external_id,
                                    "asset_id": record.asset_id,
                                    "tool_name": call["name"],
                                    "batch_id": batch_id,
                                },
                            )
                    except asyncio.CancelledError:
                        raise
                    except RuntimeBusy:
                        raise
                    except Exception as exc:
                        from .media_gateway import MediaGatewayError

                        if isinstance(exc, MediaGatewayError):
                            await self._require_lease()
                            async with self.repository.sessions.begin() as db:
                                record = await db.get(AsyncTask, record_id)
                                record.status, record.error, record.updated_at = (
                                    "failed",
                                    str(exc)[:2000],
                                    time.time(),
                                )
                                asset = await db.get(Asset, record.asset_id)
                                asset.status = "failed"
                                await self._event(
                                    db,
                                    context.session_id,
                                    "task_failed",
                                    {
                                        "task_id": record.id,
                                        "tool_name": call["name"],
                                        "error": record.error,
                                    },
                                )
                            continue
                        await self._unknown_submission(task_id, operation_id, record_id, str(exc))
                        return
                async with self.repository.sessions.begin() as db:
                    operation = await db.get(Operation, operation_id)
                    operation.status, operation.updated_at = "submitted", time.time()
                    operation.result = {"task_ids": [record_id for record_id, _ in records]}
            else:
                try:
                    result = await self.tools[call["name"]].execute(call["arguments"], context)
                    await self._require_lease()
                    async with self.repository.sessions.begin() as db:
                        operation = await db.get(Operation, operation_id)
                        task = await db.get(VideoTask, task_id)
                        if task.status in TERMINAL:
                            return
                        if result.get("status") == "interrupted" or "questions" in result:
                            cp = await self.checkpointer.load_latest(context.session_id, db)
                            state = deepcopy(cp.state)
                            state["clarification"] = result.get("questions", [])
                            task.status, task.waiting_reason = "sleep", "clarification"
                            session = await db.get(Session, context.session_id)
                            session.status = "awaiting_clarification"
                            await self.checkpointer.save(context.session_id, state, db)
                            await self._event(
                                db,
                                context.session_id,
                                "clarification_needed",
                                {"questions": state["clarification"]},
                            )
                            operation.status, operation.result = "completed", result
                            return
                        if result.get("status") in {"failed", "error"}:
                            raise RuntimeValidationError(
                                result.get("message", "Synchronous tool failed")
                            )
                        asset = Asset(
                            session_id=context.session_id,
                            type=result.get("type", result.get("asset_type", "text")),
                            status="ready",
                            label=call["name"],
                            url=result.get("url"),
                            data=result.get("data", result),
                            details={
                                **result.get("metadata", {}),
                                "parent_asset_ids": parents,
                                "operation_id": operation_id,
                            },
                        )
                        db.add(asset)
                        await db.flush()
                        operation.status, operation.result = (
                            "completed",
                            {"asset_id": asset.id, "result": result},
                        )
                        cp = await self.checkpointer.load_latest(context.session_id, db)
                        state = deepcopy(cp.state)
                        state["messages"].append(
                            {
                                "role": "user",
                                "content": stable_json(
                                    {"tool_completed": call["name"], "asset": asset_view(asset)}
                                ),
                            }
                        )
                        await self.checkpointer.save(context.session_id, state, db)
                        await self._event(
                            db, context.session_id, "asset_registered", {"asset": asset_view(asset)}
                        )
                except Exception as exc:
                    await self._unknown_submission(task_id, operation_id, None, str(exc))
                    return
        await self._require_lease()
        async with self.repository.sessions.begin() as db:
            task = await db.get(VideoTask, task_id)
            if task.status in TERMINAL or task.waiting_reason == "clarification":
                return
            pending = await db.scalar(
                select(AsyncTask.id)
                .where(AsyncTask.session_id == context.session_id, AsyncTask.consumed.is_(False))
                .limit(1)
            )
            task.status, task.waiting_reason = ("sleep", "async") if pending else ("running", None)
            task.updated_at = time.time()
            session = await db.get(Session, context.session_id)
            session.status, session.updated_at = task.status, time.time()
            if pending:
                await self._event(
                    db,
                    context.session_id,
                    "interrupted",
                    {"reason": "async_tasks", "batch_id": batch_id},
                )

    async def _can_execute(self, task_id):
        await self._require_lease()
        async with self.repository.sessions() as db:
            task = await db.get(VideoTask, task_id)
            return task is not None and task.status not in TERMINAL

    async def _failed_work_keys(self, db, operation):
        if operation.status == "failed":
            return set(operation.work_keys)
        if operation.status != "partial":
            return set()
        records = (
            await db.scalars(
                select(AsyncTask)
                .where(AsyncTask.operation_id == operation.id)
                .order_by(AsyncTask.id)
            )
        ).all()
        # Combined outputs cannot be split into independent scene work.
        if len(records) != len(operation.work_keys):
            return set()
        return {
            key
            for key, record in zip(operation.work_keys, records, strict=True)
            if record.status == "failed"
        }

    async def _unknown_submission(self, task_id, operation_id, record_id, error):
        await self._require_lease()
        async with self.repository.sessions.begin() as db:
            operation = await db.get(Operation, operation_id)
            operation.status, operation.error = "unknown", error[:2000]
            if record_id:
                record = await db.get(AsyncTask, record_id)
                record.status, record.error = "unknown", error[:2000]
            task = await db.get(VideoTask, task_id)
            await self._fail(
                db, task, f"Submission outcome unknown; will not resubmit automatically: {error}"
            )

    async def _poll(self):
        async with self.repository.sessions() as db:
            due = (
                await db.scalars(
                    select(AsyncTask)
                    .where(AsyncTask.status == "pending", AsyncTask.next_poll_at <= time.time())
                    .order_by(AsyncTask.next_poll_at)
                    .limit(100)
                )
            ).all()
        for item in due:
            await self._require_lease()
            if time.time() - item.created_at > float(self.setting("task_timeout_seconds", 3600)):
                await self._require_lease()
                async with self.repository.sessions.begin() as db:
                    record = await db.get(AsyncTask, item.id)
                    record.status, record.error, record.updated_at = (
                        "timeout",
                        "Provider task timed out; submission may still be executing",
                        time.time(),
                    )
                    asset = await db.get(Asset, record.asset_id)
                    asset.status = "failed"
                continue
            try:
                result = await asyncio.wait_for(
                    self.gateway.query(
                        item.external_id, PreparedOperation.model_validate(item.prepared)
                    ),
                    timeout=float(self.setting("query_timeout_seconds", 30)),
                )
                await self._require_lease()
                async with self.repository.sessions.begin() as db:
                    record = await db.get(AsyncTask, item.id)
                    if record.status != "pending":
                        continue
                    record.updated_at, record.next_poll_at = (
                        time.time(),
                        time.time()
                        + max(float(self.setting("poll_interval_seconds", 0.25)), 0.001),
                    )
                    record.poll_errors = 0
                    if result.status == "pending":
                        continue
                    record.status, record.error = result.status, result.error
                    record.result = result.model_dump(mode="json")
                    asset = await db.get(Asset, record.asset_id)
                    asset.status = "ready" if result.status == "completed" else "failed"
                    asset.url = result.output_urls[0] if result.output_urls else None
                    asset.data, asset.updated_at = result.data, time.time()
                    await self._event(
                        db,
                        record.session_id,
                        "task_completed" if result.status == "completed" else "task_failed",
                        {
                            "task_id": record.id,
                            "asset_id": asset.id,
                            "tool_name": record.tool_name,
                            "error": result.error,
                        },
                    )
            except RuntimeBusy:
                raise
            except Exception as exc:
                await self._require_lease()
                async with self.repository.sessions.begin() as db:
                    record = await db.get(AsyncTask, item.id)
                    record.poll_errors += 1
                    record.error, record.updated_at = str(exc)[:2000], time.time()
                    record.next_poll_at = time.time() + min(2**record.poll_errors, 60)
                    if record.poll_errors >= self.setting("max_poll_errors", 5):
                        record.status = "timeout"
                        asset = await db.get(Asset, record.asset_id)
                        asset.status = "failed"

    async def _consume_results(self):
        await self._require_lease()
        async with self.repository.sessions.begin() as db:
            sleeping = (
                await db.scalars(
                    select(VideoTask).where(
                        VideoTask.status == "sleep", VideoTask.waiting_reason == "async"
                    )
                )
            ).all()
            for task in sleeping:
                records = (
                    await db.scalars(
                        select(AsyncTask)
                        .where(
                            AsyncTask.session_id == task.session_id, AsyncTask.consumed.is_(False)
                        )
                        .order_by(AsyncTask.id)
                    )
                ).all()
                if not records or any(record.status not in ASYNC_TERMINAL for record in records):
                    continue
                if any(record.status in {"unknown", "timeout"} for record in records):
                    await self._fail(
                        db,
                        task,
                        "Asynchronous task outcome is unknown or timed out; automatic resubmission blocked",
                    )
                    continue
                cp = await self.checkpointer.load_latest(task.session_id, db)
                if not cp:
                    await self._fail(db, task, "Missing checkpoint during async resume")
                    continue
                state = deepcopy(cp.state)
                facts = []
                for record in records:
                    asset = await db.get(Asset, record.asset_id)
                    facts.append(
                        {
                            "task_id": record.id,
                            "tool_name": record.tool_name,
                            "status": record.status,
                            "error": record.error,
                            "asset": asset_view(asset),
                        }
                    )
                    record.consumed, record.updated_at = True, time.time()
                for operation_id in {record.operation_id for record in records}:
                    operation = await db.get(Operation, operation_id)
                    owned = [record for record in records if record.operation_id == operation_id]
                    operation.status = (
                        "completed"
                        if all(record.status == "completed" for record in owned)
                        else "failed"
                        if all(record.status == "failed" for record in owned)
                        else "partial"
                    )
                    operation.result = {
                        "outputs": [
                            fact
                            for fact in facts
                            if fact["task_id"] in {record.id for record in owned}
                        ]
                    }
                    operation.updated_at = time.time()
                state["messages"].append(
                    {"role": "user", "content": "ASYNC_RESULTS:" + stable_json(facts)}
                )
                # Consumption and resulting runnable checkpoint commit together.
                await self.checkpointer.save(task.session_id, state, db)
                task.status, task.waiting_reason, task.updated_at = "created", None, time.time()
                session = await db.get(Session, task.session_id)
                session.status, session.updated_at = "created", time.time()
                await self._event(
                    db,
                    task.session_id,
                    "resumed",
                    {"task_id": task.id, "completed_tasks": [record.id for record in records]},
                )

    async def run(self, *args, **kwargs):
        if args and isinstance(args[0], dict):
            return await self.submit(args[0])
        names = (
            "session_id",
            "video_url",
            "production_strategy",
            "video_result",
            "video_task_id",
            "account_info",
        )
        return await self.submit({**dict(zip(names, args)), **kwargs})

    async def continue_run(self, session_id, **_kwargs):
        snapshot = await self.snapshot(session_id)
        if snapshot["task_id"] is None:
            raise RuntimeNotFound("Session has no video task")
        return await self.get_task(snapshot["task_id"])

    resume_with_message = add_message
    resume_with_clarification = clarify

    async def handle_wakeup(self, _payload=None):
        return await self.tick()
