from typing import Any

from ..base.tool_async import ToolAsync
from ..base.types.tool import ToolInput
from ._common import load_data
from ._llm import json_text, llm_operation, template


class SelectTtsAsyncInput(ToolInput):
    videoInfo: dict[str, Any]
    ttsStrategy: dict[str, Any]


class SelectTtsAsyncTool(ToolAsync):
    name = "select_tts"
    description = "从音色清单选择一条完整记录，保留speed和参考音频地址，匹配原TTS策略与数字人描述。"
    input_model = SelectTtsAsyncInput
    skill_path = "skills/select-tts.md"

    async def prepare(self, arguments, context):
        args = self.validate(arguments)
        suggestion = "".join(
            value for value in args["ttsStrategy"].values() if isinstance(value, str)
        )
        prompt = template(
            self,
            "select_param_prompt.txt",
            {
                "candidates": json_text(json_text(load_data(self, "tts_v2.json"))),
                "suggestion": suggestion,
            },
        )
        return [llm_operation(self, context, args, prompt, {"kind": "parse"})]
