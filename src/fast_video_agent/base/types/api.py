"""HTTP DTOs retain the TypeScript service's camel-case wire names."""

from typing import Any

from pydantic import BaseModel, ConfigDict, Field, field_validator


class VideoResult(BaseModel):
    model_config = ConfigDict(extra="allow")
    scenes: list[dict[str, Any]] = Field(default_factory=list)
    metadata: dict[str, Any] | None = None


class VideoSubmission(BaseModel):
    model_config = ConfigDict(extra="forbid", populate_by_name=True)
    video_url: str = Field(alias="videoUrl", min_length=1, max_length=8192)
    production_strategy: dict[str, Any] = Field(alias="productionStrategy")
    video_result: VideoResult = Field(alias="videoResult")
    user_id: str | None = Field(default=None, alias="userId", max_length=256)
    account_info: dict[str, Any] | None = Field(default=None, alias="accountInfo")
    session_id: str | None = Field(default=None, alias="sessionId", max_length=128)
    biz: str = Field(default="default", min_length=1, max_length=128)
    channel: str = Field(default="default", min_length=1, max_length=128)

    @field_validator("video_url")
    @classmethod
    def validate_url(cls, value):
        if not value.startswith(("http://", "https://", "demo://")):
            raise ValueError("videoUrl 必须是 http(s) 或 demo URL")
        return value


class SessionCreate(BaseModel):
    model_config = ConfigDict(extra="forbid", populate_by_name=True)
    user_id: str | None = Field(default=None, alias="userId", max_length=256)
    metadata: dict[str, Any] = Field(default_factory=dict)


class MessageRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    message: str = Field(min_length=1, max_length=100_000)


class ClarificationRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    answers: dict[str, Any] = Field(default_factory=dict)
    message: str = Field(default="", max_length=100_000)


def public_view(value: dict) -> dict:
    """Rename transport fields without rewriting opaque business data/payloads."""
    names = {
        "task_id": "taskId",
        "session_id": "sessionId",
        "user_id": "userId",
        "final_video_url": "finalVideoUrl",
        "error_message": "errorMessage",
        "created_at": "createdAt",
        "updated_at": "updatedAt",
        "completed_at": "completedAt",
        "active_agent": "activeAgent",
        "last_message": "lastMessage",
        "pending_tasks": "pendingTasks",
        "parent_asset_ids": "parentAssetIds",
        "agent_version": "agentVersion",
        "waiting_reason": "waitingReason",
        "latest_event_id": "latestEventId",
        "event_cursor": "eventCursor",
    }
    return {names.get(key, key): item for key, item in value.items()}
