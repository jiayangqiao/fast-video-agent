"""Local demonstration and configurable OpenAI-compatible HTTP providers."""
import inspect
import json
from collections.abc import AsyncIterator, Callable
from typing import Any

import httpx

from ..types.model import ModelResponse, ToolCall


class ModelConfigurationError(ValueError):
    """Required model connection settings are missing or invalid."""


class ModelProviderError(RuntimeError):
    """The model endpoint returned an invalid or unsuccessful response."""


class DemoModel:
    """Deterministic local model; never represents an external generation result."""
    def __init__(self, response: str | ModelResponse | None = None,
                 responder: Callable[..., Any] | None = None):
        self.response = response
        self.responder = responder

    async def complete(self, messages: list[dict], tools: list[dict] | None = None,
                       **options: Any) -> ModelResponse:
        result = self.response
        if self.responder is not None:
            result = self.responder(messages, tools=tools, **options)
            if inspect.isawaitable(result):
                result = await result
        if isinstance(result, ModelResponse):
            return result.model_copy(deep=True)
        if result is None:
            content = messages[-1].get("content", "") if messages else ""
            if isinstance(content, list):
                content = " ".join(part.get("text", "") for part in content
                                   if part.get("type") == "text")
            result = f"[本地演示] {content}"
        return ModelResponse(content=str(result))

    async def stream(self, messages: list[dict], tools: list[dict] | None = None,
                     **options: Any) -> AsyncIterator[ModelResponse]:
        yield await self.complete(messages, tools=tools, **options)

    async def aclose(self) -> None:
        pass


class OpenAICompatibleModel:
    def __init__(self, base_url: str, api_key: str, model: str,
                 timeout: float = 60, client: httpx.AsyncClient | None = None,
                 thinking_parameter: str | None = None, extra_body: dict | None = None):
        if not base_url or not model:
            raise ModelConfigurationError("Model requires base_url and model; use DemoModel for offline work.")
        if not base_url.startswith(("http://", "https://")):
            raise ModelConfigurationError("Model base_url must be an HTTP(S) URL.")
        if timeout <= 0:
            raise ModelConfigurationError("Model timeout must be positive.")
        self.url = base_url.rstrip("/")
        if not self.url.endswith("/chat/completions"):
            self.url += "/chat/completions"
        self.api_key, self.model, self.timeout = api_key, model, timeout
        self.thinking_parameter = thinking_parameter
        self.extra_body = dict(extra_body or {})
        self.client = client or httpx.AsyncClient(timeout=timeout)
        self._owns_client = client is None

    @property
    def headers(self) -> dict[str, str]:
        return {"Authorization": f"Bearer {self.api_key}"} if self.api_key else {}

    def _ensure_client(self) -> None:
        if self.client.is_closed:
            if not self._owns_client:
                raise ModelConfigurationError("The supplied model HTTP client is closed.")
            self.client = httpx.AsyncClient(timeout=self.timeout)

    def _body(self, messages: list[dict], tools: list[dict] | None, stream: bool,
              options: dict[str, Any]) -> dict:
        body = {**options, "model": self.model, "messages": messages, "stream": stream}
        body.pop("request_id", None)  # Local tracing metadata is not a provider API parameter.
        thinking = body.pop("thinking", None)
        body.update(self.extra_body)
        if self.thinking_parameter is not None and thinking is not None:
            body[self.thinking_parameter] = thinking
        if tools:
            body["tools"] = tools
        return body

    @staticmethod
    def _parse_call(raw: dict) -> ToolCall:
        function = raw.get("function", {})
        if not raw.get("id") or not function.get("name"):
            raise ModelProviderError("Model tool call is missing its id or function name.")
        arguments = function.get("arguments", "{}")
        if isinstance(arguments, str):
            try:
                parsed = json.loads(arguments)
                if isinstance(parsed, dict):
                    arguments = parsed
            except json.JSONDecodeError:
                pass  # The tool executor reports invalid arguments with the call id.
        return ToolCall(id=raw["id"], name=function["name"], arguments=arguments)

    @staticmethod
    def _check_response(response: httpx.Response) -> None:
        if response.is_error:
            # Do not expose response bodies that may contain credentials or user prompts.
            raise ModelProviderError(f"Model endpoint returned HTTP {response.status_code}.")

    async def complete(self, messages: list[dict], tools: list[dict] | None = None,
                       **options: Any) -> ModelResponse:
        self._ensure_client()
        try:
            response = await self.client.post(self.url, headers=self.headers,
                                             json=self._body(messages, tools, False, options), timeout=self.timeout)
            self._check_response(response)
            data = response.json()
            message = data["choices"][0]["message"]
            return ModelResponse(content=message.get("content") or "",
                                 tool_calls=[self._parse_call(c) for c in message.get("tool_calls", [])])
        except httpx.HTTPError as error:
            raise ModelProviderError(f"Model request failed ({type(error).__name__}).") from error
        except (KeyError, IndexError, TypeError, ValueError) as error:
            raise ModelProviderError("Model endpoint returned an invalid chat completion.") from error

    async def stream(self, messages: list[dict], tools: list[dict] | None = None,
                     **options: Any) -> AsyncIterator[ModelResponse]:
        self._ensure_client()
        calls: dict[int, dict] = {}
        finished = False
        try:
            async with self.client.stream("POST", self.url,
                                          headers=self.headers,
                                          json=self._body(messages, tools, True, options), timeout=self.timeout) as response:
                self._check_response(response)
                async for line in response.aiter_lines():
                    if not line.startswith("data:"):
                        continue
                    payload = line[5:].strip()
                    if not payload:
                        continue
                    if payload == "[DONE]":
                        finished = True
                        break
                    data = json.loads(payload)
                    if "error" in data:
                        raise ModelProviderError("Model endpoint returned a streaming error.")
                    choices = data.get("choices", [])
                    if not choices:  # Usage-only stream frames.
                        continue
                    choice = choices[0]
                    delta = choice.get("delta", {})
                    if delta.get("content"):
                        yield ModelResponse(content=delta["content"])
                    for part in delta.get("tool_calls", []):
                        index = int(part["index"])
                        call = calls.setdefault(index, {"id": "", "function": {"name": "", "arguments": ""}})
                        call["id"] += part.get("id", "")
                        function = part.get("function", {})
                        call["function"]["name"] += function.get("name", "")
                        call["function"]["arguments"] += function.get("arguments", "")
                    if choice.get("finish_reason") is not None:
                        finished = True
                if not finished:
                    raise ModelProviderError("Model stream ended before a completion marker.")
                if calls:
                    yield ModelResponse(tool_calls=[self._parse_call(calls[index]) for index in sorted(calls)])
        except httpx.HTTPError as error:
            raise ModelProviderError(f"Model stream failed ({type(error).__name__}).") from error
        except (KeyError, TypeError, ValueError) as error:
            raise ModelProviderError("Model endpoint returned an invalid stream frame.") from error

    async def aclose(self) -> None:
        if self._owns_client:
            await self.client.aclose()
