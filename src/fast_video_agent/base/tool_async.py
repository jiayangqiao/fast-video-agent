"""Async tools prepare durable requests; the runner owns all submission effects."""

from abc import abstractmethod
from typing import Any, ClassVar

from .tool_sync import ToolBase
from .types.tool import PreparedOperation, ToolContext


class ToolAsync(ToolBase):
    is_async: ClassVar[bool] = True

    @abstractmethod
    async def prepare(
        self, arguments: dict[str, Any], context: ToolContext
    ) -> list[PreparedOperation]:
        """Validate and build requests without submitting chargeable work."""
