"""Provider-independent model messages and tool calls."""
from collections.abc import AsyncIterator
from typing import Any, Protocol, runtime_checkable

from pydantic import BaseModel, Field


class ToolCall(BaseModel):
    id: str
    name: str
    arguments: dict[str, Any] | str


class ModelResponse(BaseModel):
    content: str = ""
    tool_calls: list[ToolCall] = Field(default_factory=list)


@runtime_checkable
class ModelProvider(Protocol):
    async def complete(self, messages: list[dict], tools: list[dict] | None = None,
                       **options: Any) -> ModelResponse: ...

    def stream(self, messages: list[dict], tools: list[dict] | None = None,
               **options: Any) -> AsyncIterator[ModelResponse]: ...

    async def aclose(self) -> None: ...
