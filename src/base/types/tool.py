"""Serializable boundaries between tools, the runner and media providers."""

from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field


class ToolContext(BaseModel):
    session_id: str
    version: str = "V2"
    inputs: dict[str, Any] = Field(default_factory=dict)
    assets: list[dict[str, Any]] = Field(default_factory=list)
    video_info: dict[str, Any] = Field(default_factory=dict)


class PreparedOperation(BaseModel):
    namespace: str = ""
    service_key: str = ""
    config: dict[str, Any] = Field(default_factory=dict)
    vendor_extras: dict[str, Any] = Field(default_factory=dict)
    biz: str = "default"
    channel: str = "default"
    asset_type: Literal["image", "video", "audio", "subtitle", "text"] = "text"
    metadata: dict[str, Any] = Field(default_factory=dict)
    source_ids: list[str | int] = Field(default_factory=list)
    service_type: str | None = None


class SubmittedTask(BaseModel):
    external_task_id: str
    metadata: dict[str, Any] = Field(default_factory=dict)


class MediaTaskResult(BaseModel):
    status: Literal["pending", "completed", "failed"] = "pending"
    output_urls: list[str] = Field(default_factory=list)
    data: dict[str, Any] = Field(default_factory=dict)
    error: str | None = None


class ToolInput(BaseModel):
    """Unknown model arguments are ignored, as in the original Zod tools."""

    model_config = ConfigDict(extra="ignore", allow_inf_nan=False)
    sceneIndex: int | None = Field(default=None, ge=0, description="真实素材所属分镜序号")
    sceneIndexs: list[int] | None = Field(default=None, description="与独立分镜输入一一对应")


class MediaToolInput(ToolInput):
    inputAssetId: int | str | None = Field(
        default=None, description="已知输入素材资产 ID；未知时省略"
    )
