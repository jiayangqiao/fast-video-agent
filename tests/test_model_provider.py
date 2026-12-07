import json

import httpx
import pytest

from fast_video_agent.base.services.model_provider import (
    DemoModel,
    ModelConfigurationError,
    ModelProviderError,
    OpenAICompatibleModel,
)
from fast_video_agent.base.types.model import ModelResponse


def sse(data):
    return "data: " + json.dumps(data) + "\n\n"


@pytest.mark.asyncio
async def test_interleaved_tool_stream_and_usage():
    frames = [
        {"choices": [{"delta": {"content": "Hello", "tool_calls": [
            {"index": 1, "id": "b", "function": {"name": "second", "arguments": '{"b":'}},
            {"index": 0, "id": "a", "function": {"name": "first", "arguments": '{"a":'}},
        ]}}]},
        {"choices": [{"delta": {"content": " world", "tool_calls": [
            {"index": 0, "function": {"arguments": "1}"}},
            {"index": 1, "function": {"arguments": "2}"}},
        ]}}]},
        {"choices": [{"delta": {}, "finish_reason": "tool_calls"}]},
        {"choices": [], "usage": {"total_tokens": 10}},
    ]

    def handle(request):
        body = json.loads(request.content)
        assert body["stream"] is True
        assert body["tools"] == [{"type": "function"}]
        assert "request_id" not in body
        assert request.headers["Authorization"] == "Bearer test-token"
        return httpx.Response(200, text="".join(map(sse, frames)) + "data: [DONE]\n\n")

    async with httpx.AsyncClient(transport=httpx.MockTransport(handle)) as client:
        model = OpenAICompatibleModel("https://model.test/v1", "test-token", "model", client=client)
        chunks = [chunk async for chunk in model.stream([], tools=[{"type": "function"}], request_id="trace")]
    assert "".join(chunk.content for chunk in chunks) == "Hello world"
    assert all(not chunk.tool_calls for chunk in chunks[:-1])
    assert [(call.id, call.name, call.arguments) for call in chunks[-1].tool_calls] == [
        ("a", "first", {"a": 1}), ("b", "second", {"b": 2})]


@pytest.mark.asyncio
async def test_complete_preserves_invalid_arguments_and_unauthed_host():
    def handle(request):
        assert "Authorization" not in request.headers
        return httpx.Response(200, json={"choices": [{"message": {"content": None, "tool_calls": [
            {"id": "bad", "function": {"name": "retry", "arguments": "{broken"}}]}}]})
    async with httpx.AsyncClient(transport=httpx.MockTransport(handle)) as client:
        model = OpenAICompatibleModel("http://localhost/v1", "", "local", client=client)
        response = await model.complete([])
        await model.aclose()
        assert not client.is_closed
    assert response.content == ""
    assert response.tool_calls[0].arguments == "{broken"


@pytest.mark.asyncio
@pytest.mark.parametrize("body", [sse({"choices": [{"delta": {"content": "partial"}}]}), "data: broken\n\n"])
async def test_stream_rejects_truncation_and_malformed_json(body):
    async with httpx.AsyncClient(transport=httpx.MockTransport(lambda request: httpx.Response(200, text=body))) as client:
        model = OpenAICompatibleModel("https://model.test/v1", "", "test", client=client)
        with pytest.raises(ModelProviderError):
            _ = [chunk async for chunk in model.stream([])]


@pytest.mark.asyncio
async def test_http_failures_do_not_expose_body():
    async with httpx.AsyncClient(transport=httpx.MockTransport(lambda request: httpx.Response(401, text="SECRET"))) as client:
        model = OpenAICompatibleModel("https://model.test/v1", "", "test", client=client)
        with pytest.raises(ModelProviderError, match="HTTP 401") as error:
            await model.complete([])
        assert "SECRET" not in str(error.value)


@pytest.mark.asyncio
async def test_demo_model_has_independent_responses():
    model = DemoModel(response=ModelResponse(content="demo"))
    first = await model.complete([])
    first.content = "changed"
    assert (await model.complete([])).content == "demo"


@pytest.mark.asyncio
async def test_stream_preserves_malformed_tool_json_for_executor_feedback():
    body = sse({"choices": [{"delta": {"tool_calls": [
        {"index": 0, "id": "bad-json", "function": {"name": "repair", "arguments": "{broken"}}
    ]}, "finish_reason": "tool_calls"}]}) + "data: [DONE]\n\n"
    async with httpx.AsyncClient(transport=httpx.MockTransport(lambda request: httpx.Response(200, text=body))) as client:
        model = OpenAICompatibleModel("https://model.test/v1", "", "test", client=client)
        chunks = [chunk async for chunk in model.stream([])]
    assert chunks[-1].tool_calls[0].arguments == "{broken"


def test_missing_configuration():
    with pytest.raises(ModelConfigurationError):
        OpenAICompatibleModel("", "", "")


@pytest.mark.asyncio
async def test_internal_thinking_is_not_sent_without_explicit_mapping():
    bodies = []
    def handle(request):
        bodies.append(json.loads(request.content))
        return httpx.Response(200, json={"choices": [{"message": {"content": "ok"}}]})
    async with httpx.AsyncClient(transport=httpx.MockTransport(handle)) as client:
        standard = OpenAICompatibleModel("https://model.test/v1", "", "test", client=client)
        await standard.complete([], thinking=True, request_id="trace", temperature=0.2)
        mapped = OpenAICompatibleModel("https://model.test/v1", "", "test", client=client,
                                       thinking_parameter="enable_thinking", extra_body={"reasoning_effort": "low"})
        await mapped.complete([], thinking=False)
    assert "thinking" not in bodies[0] and "request_id" not in bodies[0]
    assert bodies[0]["temperature"] == 0.2
    assert bodies[1]["enable_thinking"] is False
    assert bodies[1]["reasoning_effort"] == "low"
