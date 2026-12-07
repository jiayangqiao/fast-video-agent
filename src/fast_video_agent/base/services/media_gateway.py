"""Media task transports: explicit HTTP integration and restartable simulations."""

import asyncio
import base64
import copy
import hashlib
import json
import time
from typing import Any, Protocol, runtime_checkable
from urllib.parse import quote, urlsplit

import httpx

from ..types.tool import MediaTaskResult, PreparedOperation, SubmittedTask
from .artifact_storage import ArtifactStorage


class SubmissionUncertainError(RuntimeError):
    """The provider may have accepted this submission; never automatically resubmit."""


class MediaGatewayError(RuntimeError):
    pass


@runtime_checkable
class MediaGateway(Protocol):
    async def submit(self, operation: PreparedOperation) -> SubmittedTask: ...
    async def query(self, task_id: str, operation: PreparedOperation) -> MediaTaskResult: ...
    async def aclose(self) -> None: ...


def _parse_result(value):
    if isinstance(value, str):
        try:
            return json.loads(value)
        except (ValueError, TypeError):
            return value
    return value


def _urls(value) -> list[str]:
    value = _parse_result(value)
    if isinstance(value, str):
        return [value] if urlsplit(value).scheme in {"http", "https", "demo"} else []
    if isinstance(value, list):
        return list(dict.fromkeys(url for item in value for url in _urls(item)))
    if isinstance(value, dict):
        for key in (
            "outputUrls",
            "output_urls",
            "resultUrl",
            "url",
            "outputUrl",
            "cdnURL",
            "audio_url",
            "local_audio_url",
            "video_url",
        ):
            result = _urls(value.get(key))
            if result:
                return result
    return []


class HttpMediaGateway:
    def __init__(
        self,
        base_url: str,
        *,
        token: str | None = None,
        token_header: str = "Authorization",
        llm_api_key: str | None = None,
        artifact_storage: ArtifactStorage | None = None,
        client: httpx.AsyncClient | None = None,
        submit_timeout: float = 120,
        query_timeout: float = 30,
    ):
        parsed = urlsplit(base_url)
        if (
            parsed.scheme not in {"http", "https"}
            or not parsed.netloc
            or parsed.username
            or parsed.password
        ):
            raise ValueError("媒体网关必须显式配置不含凭据的HTTP(S) base_url")
        if parsed.query or parsed.fragment:
            raise ValueError("媒体网关 base_url 不能含查询参数或fragment")
        self.base_url = base_url.rstrip("/").removesuffix("/api")
        self.token = token
        if not token_header or any(char in token_header for char in "\r\n: "):
            raise ValueError("token_header 必须是有效HTTP头名称")
        self.token_header = token_header
        self.llm_api_key = llm_api_key
        self.artifact_storage = artifact_storage
        self.submit_timeout = submit_timeout
        self.query_timeout = query_timeout
        self._owns_client = client is None
        self.client = client or httpx.AsyncClient(follow_redirects=False)

    def _url(self, operation, task_id=None):
        path = f"{self.base_url}/api/aigc-gateway/services/{quote(operation.namespace, safe='')}/{quote(operation.service_key, safe='')}/tasks"
        return path if task_id is None else f"{path}/{quote(str(task_id), safe='')}"

    def _headers(self):
        if not self.token:
            return {}
        value = (
            f"Bearer {self.token}" if self.token_header.lower() == "authorization" else self.token
        )
        return {self.token_header: value}

    async def _submission_config(self, operation):
        config = copy.deepcopy(operation.config)
        if operation.namespace == "async_llm_exec" and self.llm_api_key:
            config["apiKey"] = self.llm_api_key
        mirrors = operation.metadata.get("required_mirrors", {})
        if mirrors:
            if (
                not self.artifact_storage
                or getattr(self.artifact_storage, "provider_compatible", True) is False
            ):
                raise MediaGatewayError(
                    "lip_sync 需要兼容供应商 BlobStore key 的 ArtifactStorage；本地存储不能代替"
                )
            try:
                uploaded = await asyncio.wait_for(
                    asyncio.gather(
                        *(self.artifact_storage.mirror(source) for source in mirrors.values())
                    ),
                    timeout=90,
                )
            except Exception as exc:
                raise MediaGatewayError(
                    "媒体镜像失败；供应商任务尚未提交，可重试镜像原素材"
                ) from exc
            for field, artifact in zip(mirrors, uploaded, strict=True):
                if not artifact.key:
                    raise MediaGatewayError("媒体镜像未返回有效key；供应商任务尚未提交")
                config[field] = artifact.key
        return config

    async def submit(self, operation):
        config = await self._submission_config(operation)
        payload = {
            "config": config,
            "biz": operation.biz,
            "channel": operation.channel,
            "vendorExtras": operation.vendor_extras,
        }
        timeout = float(operation.metadata.get("submit_timeout_seconds", self.submit_timeout))
        try:
            response = await self.client.post(
                self._url(operation), json=payload, headers=self._headers(), timeout=timeout
            )
        except httpx.HTTPError as exc:
            # Deliberately do not include request URLs, response bodies or config in errors.
            raise SubmissionUncertainError(
                "媒体提交连接异常或超时；结果尚未确认，禁止自动重提"
            ) from exc
        if (
            response.status_code >= 500
            or response.status_code in {408, 409}
            or response.is_redirect
        ):
            raise SubmissionUncertainError(
                f"媒体提交返回HTTP {response.status_code}，无法确认是否创建任务"
            )
        if response.is_error:
            raise MediaGatewayError(f"媒体提交被拒绝：HTTP {response.status_code}")
        try:
            body = response.json()
            task_id = body.get("taskId")
            if (
                not isinstance(task_id, (str, int))
                or isinstance(task_id, bool)
                or not str(task_id).strip()
            ):
                raise ValueError("missing taskId")
        except (ValueError, TypeError, AttributeError) as exc:
            raise SubmissionUncertainError("媒体提交响应缺少有效taskId，禁止自动重提") from exc
        return SubmittedTask(external_task_id=str(task_id))

    async def query(self, task_id, operation):
        try:
            response = await self.client.get(
                self._url(operation, task_id), headers=self._headers(), timeout=self.query_timeout
            )
            response.raise_for_status()
            body = response.json()
            if not isinstance(body, dict):
                raise ValueError("not an object")
        except (httpx.HTTPError, ValueError) as exc:
            raise MediaGatewayError("媒体状态查询失败，可继续查询原任务，不能重新提交") from exc
        status = str(body.get("status", "")).lower()
        if status in {"completed", "success", "succeeded", "2"}:
            normalized = "completed"
        elif status in {
            "failed",
            "error",
            "cancelled",
            "canceled",
            "risk_controlled",
            "3",
            "4",
            "5",
        }:
            normalized = "failed"
        elif status in {
            "created",
            "pending",
            "queued",
            "running",
            "processing",
            "submitted",
            "0",
            "1",
        }:
            normalized = "pending"
        else:
            raise MediaGatewayError("媒体网关返回未知任务状态，继续查询原任务")
        result = _parse_result(body.get("result"))
        data = {
            **(result if isinstance(result, dict) else {}),
            "result": result,
            **{
                key: body[key]
                for key in ("id", "status", "createdAt", "updatedAt", "completedAt")
                if key in body
            },
        }
        urls = _urls(body.get("outputUrls")) or _urls(result)
        if operation.asset_type == "text":
            urls = []
        if normalized == "completed" and operation.asset_type != "text" and not urls:
            return MediaTaskResult(
                status="failed", data=data, error="供应商报告成功，但没有有效媒体URL"
            )
        return MediaTaskResult(
            status=normalized,
            output_urls=urls,
            data=data,
            error=str(body["errorMessage"]) if body.get("errorMessage") else None,
        )

    async def aclose(self):
        if self._owns_client:
            await self.client.aclose()


class DemoMediaGateway:
    """An explicit simulation. IDs carry the completion time, so restarts need no cache."""

    def __init__(self, delay_seconds: float = 0.05):
        if delay_seconds < 0:
            raise ValueError("delay_seconds must be nonnegative")
        self.delay_seconds = delay_seconds

    @staticmethod
    def _fingerprint(operation):
        return hashlib.sha256(operation.model_dump_json().encode()).hexdigest()[:24]

    async def submit(self, operation):
        payload = json.dumps(
            {
                "v": 1,
                "ready": time.time() + self.delay_seconds,
                "operation": self._fingerprint(operation),
            },
            separators=(",", ":"),
        )
        task_id = "demo_" + base64.urlsafe_b64encode(payload.encode()).decode().rstrip("=")
        return SubmittedTask(external_task_id=task_id, metadata={"simulated": True})

    async def query(self, task_id, operation):
        try:
            if not task_id.startswith("demo_"):
                raise ValueError("not a demo task")
            encoded = task_id.removeprefix("demo_")
            info = json.loads(base64.urlsafe_b64decode(encoded + "=" * (-len(encoded) % 4)))
            if info["v"] != 1 or info["operation"] != self._fingerprint(operation):
                raise ValueError("operation mismatch")
        except (ValueError, KeyError, TypeError) as exc:
            raise MediaGatewayError("无效演示任务ID或任务参数不一致") from exc
        if time.time() < info["ready"]:
            return MediaTaskResult(status="pending", data={"simulated": True})
        name = operation.metadata.get("tool_name", "media")
        arguments = operation.metadata.get("generationParams", {})
        data: dict[str, Any] = {"simulated": True, "message": "演示结果；未调用模型或生成媒体"}
        urls = []
        if operation.asset_type != "text":
            extension = {"video": "mp4", "audio": "wav", "image": "png", "subtitle": "srt"}[
                operation.asset_type
            ]
            urls = [f"demo://fast-video-agent/{info['operation']}/{name}.{extension}"]
            data.update({"url": urls[0], "outputUrls": urls})
        elif name == "gen_scripts":
            scripts = [
                {
                    "index": i + 1,
                    "charNum": item["charNum"],
                    "text": ("这是演示口播内容" + str(item["prompt"]))[: int(item["charNum"])],
                }
                for i, item in enumerate(arguments.get("scriptsRequirements", []))
            ]
            data["scripts"] = json.dumps(scripts, ensure_ascii=False)
        elif name == "modify_script":
            data["scenes"] = json.dumps(arguments.get("clips", []), ensure_ascii=False)
        elif name == "select_tts":
            data.update(
                {
                    "text": "演示普通话音色",
                    "url": "demo/voice.mp3",
                    "prompt_wav": "demo://fast-video-agent/voice.mp3",
                    "speed": 1.0,
                }
            )
        elif name == "select_background_music":
            data.update(
                {
                    "background_music": "demo://fast-video-agent/background.mp3",
                    "url": "demo://fast-video-agent/background.mp3",
                }
            )
        return MediaTaskResult(status="completed", output_urls=urls, data=data)

    async def aclose(self):
        pass
