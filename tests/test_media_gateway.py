import asyncio
import json

import httpx
import pytest

from fast_video_agent.base.services.artifact_storage import LocalArtifactStorage, StoredArtifact
from fast_video_agent.base.services.media_gateway import (
    DemoMediaGateway,
    HttpMediaGateway,
    MediaGatewayError,
    SubmissionUncertainError,
)
from fast_video_agent.base.types.tool import PreparedOperation


async def test_http_submit_query_encoding_and_transient_secret_injection():
    seen = []

    def handler(request):
        seen.append(request)
        if request.method == "POST":
            return httpx.Response(202, json={"taskId": "supplier/id"})
        return httpx.Response(
            200, json={"id": "supplier/id", "status": "completed", "result": '{"scripts":"demo"}'}
        )

    op = PreparedOperation(
        namespace="async_llm_exec", service_key="invoke", config={"prompt": "text"}
    )
    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        gateway = HttpMediaGateway(
            "https://gateway.test/api/",
            client=client,
            llm_api_key="secret",
            token="service-secret",
            token_header="x-aigc-gateway-token",
        )
        submitted = await gateway.submit(op)
        result = await gateway.query(submitted.external_task_id, op)
    assert json.loads(seen[0].content)["config"]["apiKey"] == "secret"
    assert seen[0].headers["x-aigc-gateway-token"] == "service-secret"
    assert "Authorization" not in seen[0].headers
    assert "secret" not in op.model_dump_json()
    assert seen[1].url.raw_path.endswith(b"supplier%2Fid")
    assert result.status == "completed"
    assert result.data["scripts"] == "demo"
    assert result.output_urls == []


@pytest.mark.parametrize("mode", ["timeout", "server_error", "invalid_json", "missing_id"])
async def test_uncertain_submission_never_retries(mode):
    calls = 0

    def handler(request):
        nonlocal calls
        calls += 1
        if mode == "timeout":
            raise httpx.ReadTimeout("timeout", request=request)
        if mode == "server_error":
            return httpx.Response(502)
        if mode == "invalid_json":
            return httpx.Response(200, text="not-json")
        return httpx.Response(202, json={})

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        with pytest.raises(SubmissionUncertainError):
            await HttpMediaGateway("https://gateway.test", client=client).submit(
                PreparedOperation(namespace="video", service_key="create")
            )
    assert calls == 1


async def test_query_errors_preserve_original_task_and_success_requires_media():
    responses = [
        httpx.Response(503),
        httpx.Response(200, json={"status": "completed", "result": "not a URL"}),
    ]
    requests = []

    def handler(request):
        requests.append(request)
        return responses.pop(0)

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        gateway = HttpMediaGateway("https://gateway.test", client=client)
        op = PreparedOperation(namespace="kling_v2:video", service_key="create", asset_type="video")
        with pytest.raises(MediaGatewayError):
            await gateway.query("existing-id", op)
        result = await gateway.query("existing-id", op)
    assert result.status == "failed"
    assert all(request.method == "GET" for request in requests)
    assert b"kling_v2%3Avideo" in requests[0].url.raw_path


async def test_provider_timeout_is_not_confirmed_failure_eligible_for_resubmission():
    async with httpx.AsyncClient(
        transport=httpx.MockTransport(
            lambda request: httpx.Response(200, json={"status": "timeout"})
        )
    ) as client:
        gateway = HttpMediaGateway("https://gateway.test", client=client)
        with pytest.raises(MediaGatewayError):
            await gateway.query("still-uncertain", PreparedOperation(asset_type="video"))


async def test_mirroring_finishes_before_heygen_submission():
    events = []

    class Storage:
        async def mirror(self, source_url, *, key=None):
            await asyncio.sleep(0)
            events.append(source_url)
            return StoredArtifact(key="bucket/" + source_url.rsplit("/", 1)[-1], url=source_url)

    def handler(request):
        assert len(events) == 2
        config = json.loads(request.content)["config"]
        assert config == {"video": "bucket/a.mp4", "audio": "bucket/a.wav"}
        return httpx.Response(202, json={"taskId": "heygen"})

    op = PreparedOperation(
        namespace="heygen",
        service_key="lip_sync",
        config={"video": "https://media.test/a.mp4", "audio": "https://media.test/a.wav"},
        metadata={
            "required_mirrors": {
                "video": "https://media.test/a.mp4",
                "audio": "https://media.test/a.wav",
            }
        },
    )
    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        gateway = HttpMediaGateway(
            "https://gateway.test", artifact_storage=Storage(), client=client
        )
        assert (await gateway.submit(op)).external_task_id == "heygen"
    assert op.config["video"].startswith("https:")


async def test_missing_storage_prevents_supplier_submission():
    def handler(request):
        pytest.fail("supplier must not be called before mirror is configured")

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        gateway = HttpMediaGateway("https://gateway.test", client=client)
        with pytest.raises(MediaGatewayError, match="ArtifactStorage"):
            await gateway.submit(
                PreparedOperation(
                    metadata={"required_mirrors": {"audio": "https://media.test/a.wav"}}
                )
            )


async def test_demo_task_survives_gateway_recreation_without_network():
    op = PreparedOperation(
        namespace="video_clip_v1",
        service_key="clip",
        asset_type="video",
        metadata={"tool_name": "concat_videos"},
    )
    first = DemoMediaGateway(delay_seconds=0)
    task = await first.submit(op)
    await first.aclose()
    restored = PreparedOperation.model_validate_json(op.model_dump_json())
    result = await DemoMediaGateway().query(task.external_task_id, restored)
    assert result.status == "completed"
    assert result.output_urls[0].startswith("demo://")
    assert result.data["simulated"] is True
    with pytest.raises(MediaGatewayError):
        await DemoMediaGateway().query(
            task.external_task_id, op.model_copy(update={"namespace": "different"})
        )


async def test_local_storage_copies_actual_content_and_rejects_path_escape(tmp_path):
    source = tmp_path / "source.mp4"
    source.write_bytes(b"actual bytes for copy test")
    storage = LocalArtifactStorage(tmp_path / "artifacts")
    result = await storage.mirror(source.as_uri(), key="video/copy.mp4")
    assert (tmp_path / "artifacts/video/copy.mp4").read_bytes() == source.read_bytes()
    assert result.metadata["size"] == source.stat().st_size
    with pytest.raises(ValueError, match="越过"):
        await storage.mirror(source.as_uri(), key="../escape.mp4")
    with pytest.raises(ValueError, match="模拟"):
        await storage.mirror("demo://video.mp4")
