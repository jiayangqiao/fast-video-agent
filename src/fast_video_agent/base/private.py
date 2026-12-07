"""Small extension point for proprietary or locally hosted models."""
import asyncio
import inspect
from typing import Any

from .types.model import ModelResponse


class PrivateModel:
    def inference(self, request_id: str, prompt: str | list) -> Any:
        raise NotImplementedError("Implement inference(request_id, prompt) in your private model.")

    async def complete(self, messages: list[dict], tools: list[dict] | None = None, **options) -> ModelResponse:
        if tools:
            raise ValueError("This PrivateModel does not implement tool calling; override complete().")
        prompt = messages[0]["content"] if len(messages) == 1 else messages
        request_id = options.get("request_id", "")
        if inspect.iscoroutinefunction(self.inference):
            result = await self.inference(request_id, prompt)
        else:
            result = await asyncio.to_thread(self.inference, request_id, prompt)
        return result if isinstance(result, ModelResponse) else ModelResponse(content=str(result))

    async def stream(self, messages: list[dict], tools: list[dict] | None = None, **options):
        yield await self.complete(messages, tools=tools, **options)

    async def aclose(self) -> None:
        pass
