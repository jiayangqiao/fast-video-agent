from typing import Any

from ..base.tool_async import ToolAsync
from ..base.types.tool import ToolInput
from ._common import load_data
from ._llm import json_text, llm_operation, template


class SelectBackgroundMusicAsyncInput(ToolInput):
    videoInfo: dict[str, Any]
    bgmStrategy: dict[str, Any]


class SelectBackgroundMusicAsyncTool(ToolAsync):
    name = "select_background_music"
    description = "从背景音乐清单中选择符合视频和音乐修改策略的一条素材。"
    input_model = SelectBackgroundMusicAsyncInput
    skill_path = "skills/select-background-music.md"

    async def prepare(self, arguments, context):
        args = self.validate(arguments)
        prompt = template(
            self,
            "select_param_prompt.txt",
            {
                "candidates": json_text(json_text(load_data(self, "background_music.json"))),
                "suggestion": args["bgmStrategy"].get("bgm_suggestion", ""),
            },
        )
        return [
            llm_operation(
                self,
                context,
                args,
                prompt,
                {
                    "kind": "parse-remap",
                    "pick": {"background_music": "url"},
                    "extraFields": {"message": "背景音乐选择完成！"},
                },
            )
        ]
