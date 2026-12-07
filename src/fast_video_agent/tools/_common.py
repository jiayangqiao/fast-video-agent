"""Shared payload/provenance helpers, independent of transport and persistence."""

import copy
import json
import math
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit
from uuid import uuid4

from pydantic import StringConstraints
from typing_extensions import Annotated

from ..base.tool_sync import ToolBase
from ..base.types.tool import PreparedOperation, ToolContext

NonEmpty = Annotated[str, StringConstraints(min_length=1)]


def load_data(tool: ToolBase, filename: str) -> Any:
    return json.loads((tool.data_dir / filename).read_text(encoding="utf-8"))


def output_key(prefix: str, extension: str = "mp4") -> str:
    return f"videos/output/{prefix}_{uuid4().hex}.{extension}"


def require_parallel(arguments: dict[str, Any], *keys: str) -> int:
    sizes = {key: len(arguments[key]) for key in keys}
    if not sizes or min(sizes.values()) == 0 or len(set(sizes.values())) != 1:
        raise ValueError(f"分镜列表必须非空且长度一致: {sizes}")
    return next(iter(sizes.values()))


def number_config(
    config: dict[str, Any],
    snake: str,
    camel: str,
    default: float,
    *,
    low: float | None = None,
    high: float | None = None,
) -> float:
    value = config.get(snake, config.get(camel, default))
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
        return default
    if (low is not None and value < low) or (high is not None and value > high):
        return default
    return value


def resolve_resource_url(value: str, config: dict[str, Any]) -> str:
    if urlsplit(value).scheme in {"http", "https", "demo"}:
        return value
    base = config.get("blob_public_base_url")
    if not base:
        raise ValueError("资源是 BlobStore key；请配置 blob_public_base_url 或传入完整 URL")
    return f"{str(base).rstrip('/')}/{value.lstrip('/')}"


def public_url(value: str, config: dict[str, Any]) -> str:
    """Deployment-specific CDN rewrites are explicit, never hidden intranet defaults."""
    for source, target in config.get("cdn_replacements", {}).items():
        if value.startswith(source):
            return str(target) + value[len(source) :]
    return value


def assert_extensions(urls: list[str], allowed: set[str]) -> None:
    for url in urls:
        if Path(urlsplit(url).path).suffix.lower().lstrip(".") not in allowed:
            raise ValueError("素材 URL 的文件扩展名不符合工具要求")


def operation(
    tool: ToolBase,
    context: ToolContext,
    arguments: dict[str, Any],
    config: dict[str, Any],
    *,
    namespace: str = "video_clip_v1",
    service_key: str = "clip",
    asset_type: str = "video",
    vendor_extras: dict[str, Any] | None = None,
    service_type: str | None = None,
    scene: int | None = None,
    urls: list[str] | None = None,
    metadata: dict[str, Any] | None = None,
) -> PreparedOperation:
    urls = urls or []
    source_ids: list[int | str] = []
    requested_id = arguments.get("inputAssetId")
    if requested_id is not None:
        explicit = next((a for a in context.assets if str(a.get("id")) == str(requested_id)), None)
        if explicit is None:
            raise ValueError("inputAssetId 对应的素材不存在于当前会话")
        if urls and explicit.get("url") not in urls:
            raise ValueError("inputAssetId 与输入素材 URL 不一致")
    scene = arguments.get("sceneIndex") if scene is None else scene
    for url in dict.fromkeys(urls):
        candidates = [asset for asset in context.assets if asset.get("url") == url]
        if requested_id is not None and any(
            str(a.get("id")) == str(requested_id) for a in candidates
        ):
            candidates = [a for a in candidates if str(a.get("id")) == str(requested_id)]
        if not candidates:
            continue
        ready = [
            asset
            for asset in candidates
            if asset.get("status") not in {"failed", "processing", 0, 2}
        ]
        if not ready:
            raise ValueError("输入素材尚未成功生成")

        def asset_scene(asset):
            metadata = asset.get("metadata") or {}
            return metadata.get("sceneIndex", metadata.get("scene_index"))

        compatible = [
            asset for asset in ready if scene is None or asset_scene(asset) in {None, scene}
        ]
        if not compatible:
            raise ValueError("输入素材与指定分镜不一致")
        if (
            scene is None
            and requested_id is None
            and len({asset_scene(a) for a in compatible} - {None}) > 1
        ):
            raise ValueError("素材URL对应多个分镜，请提供sceneIndex或inputAssetId")
        for asset in compatible:
            if asset.get("id") is not None and asset["id"] not in source_ids:
                source_ids.append(asset["id"])
    details = {
        "tool_name": tool.name,
        "sourceAgent": "video-agent",
        "generationParams": copy.deepcopy(arguments),
        **(metadata or {}),
    }
    if scene is not None:
        details["sceneIndex"] = scene
    return PreparedOperation(
        namespace=namespace,
        service_key=service_key,
        config=config,
        vendor_extras=vendor_extras or {},
        biz=str(context.inputs.get("biz") or "default"),
        channel=str(context.inputs.get("channel") or "default"),
        asset_type=asset_type,
        metadata=details,
        source_ids=source_ids,
        service_type=service_type or namespace,
    )
