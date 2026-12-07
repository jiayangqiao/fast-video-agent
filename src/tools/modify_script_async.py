from typing import Any

from pydantic import Field

from ..base.tool_async import ToolAsync
from ..base.types.tool import ToolInput
from ._llm import json_text, llm_operation, template


class ModifyScriptAsyncInput(ToolInput):
    clips: list[dict[str, Any]] = Field(min_length=1)
    scriptStrategy: dict[str, Any]
    retryTimes: int = Field(ge=0)


class ModifyScriptAsyncTool(ToolAsync):
    name = "modify_script"
    description = "保留原分镜结构和非文本字段，按策略改写各分镜口播。"
    input_model = ModifyScriptAsyncInput
    skill_path = "skills/modify-script.md"

    async def prepare(self, arguments, context):
        args = self.validate(arguments)
        prompt = template(
            self,
            "modify_script_prompt.txt",
            {
                "clips": json_text(args["clips"]),
                "scriptSuggestion": args["scriptStrategy"].get("script_suggestion", ""),
            },
        )
        return [
            llm_operation(
                self,
                context,
                args,
                prompt,
                {
                    "kind": "wrap",
                    "textField": "scenes",
                    "extraFields": {"message": "口播文案生成完成！文案内容已替换字段text的值！"},
                },
                script=True,
            )
        ]
