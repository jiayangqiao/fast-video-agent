from pydantic import BaseModel, Field

from ..base.tool_async import ToolAsync
from ..base.types.tool import ToolInput
from ._common import NonEmpty
from ._llm import llm_operation, template


class ScriptRequirement(BaseModel):
    charNum: float = Field(gt=0, description="字符上限，中文和标点均按一个字符计")
    prompt: NonEmpty


class GenScriptsAsyncInput(ToolInput):
    scriptsRequirements: list[ScriptRequirement] = Field(min_length=1)
    retryTimes: int = Field(default=0, ge=0)


class GenScriptsAsyncTool(ToolAsync):
    name = "gen_scripts"
    description = "按顺序生成符合各段描述和字符上限的口播文案；明确失败后可配置备用模型。"
    input_model = GenScriptsAsyncInput
    skill_path = "skills/gen-scripts.md"

    async def prepare(self, arguments, context):
        args = self.validate(arguments)
        requirements = args["scriptsRequirements"]
        lines = "\n\n".join(
            f"### 第 {i + 1} 段\n- charNum（字符上限，硬约束）：{item['charNum']:g}\n- prompt（内容描述）：{item['prompt']}"
            for i, item in enumerate(requirements)
        )
        prompt = template(
            self, "gen_scripts_prompt.txt", {"total": len(requirements), "requirementLines": lines}
        )
        return [
            llm_operation(
                self,
                context,
                args,
                prompt,
                {
                    "kind": "wrap",
                    "textField": "scripts",
                    "extraFields": {"message": "批量口播文案生成完成！"},
                },
                script=True,
            )
        ]
