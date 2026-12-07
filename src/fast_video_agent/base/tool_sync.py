"""Tool extension API. Business tools never persist tasks directly."""

from abc import ABC, abstractmethod
from pathlib import Path
from typing import Any, ClassVar

from pydantic import BaseModel

from .types.tool import ToolContext


class ToolBase(ABC):
    name: ClassVar[str]
    description: ClassVar[str]
    input_model: ClassVar[type[BaseModel]]
    skill_path: ClassVar[str | None] = None
    is_async: ClassVar[bool] = False

    def __init__(self, *, tool_config: dict[str, Any] | None = None, data_dir: Path | None = None):
        self.tool_config = tool_config or {}
        self.data_dir = data_dir or Path(__file__).resolve().parents[1] / "data"

    def schema(self) -> dict[str, Any]:
        return {
            "type": "function",
            "function": {
                "name": self.name,
                "description": self.description,
                "parameters": self.input_model.model_json_schema(),
            },
        }

    def validate(self, arguments: dict[str, Any]) -> dict[str, Any]:
        return self.input_model.model_validate(arguments).model_dump(mode="json", exclude_none=True)

    def configuration(self, context: ToolContext) -> dict[str, Any]:
        override = context.inputs.get("tool_config", {})
        return {**self.tool_config, **(override if isinstance(override, dict) else {})}


class ToolSync(ToolBase):
    @abstractmethod
    async def execute(self, arguments: dict[str, Any], context: ToolContext) -> dict[str, Any]:
        """Return an asset/result dictionary; persistence belongs to the runner."""
