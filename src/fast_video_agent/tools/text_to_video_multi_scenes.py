from pydantic import BaseModel, Field, field_validator

from ..base.tool_async import ToolAsync
from ..base.types.tool import ToolInput
from ._common import NonEmpty, operation


class ScenePrompt(BaseModel):
    index: int = Field(ge=0)
    prompt: NonEmpty = Field(max_length=512)
    duration: str

    @field_validator("duration")
    @classmethod
    def valid_duration(cls, value):
        if not 0 < float(value) < 15:
            raise ValueError("分镜时长必须大于0且小于15秒")
        return value


class TextToVideoMultiScenesInput(ToolInput):
    multi_prompt: list[ScenePrompt] = Field(min_length=1)


class TextToVideoMultiScenesTool(ToolAsync):
    name = "text_to_video_multi_scenes"
    description = "可灵kling-v3一次生成自定义多镜头视频，输入每镜头提示词和时长。"
    input_model = TextToVideoMultiScenesInput
    skill_path = "skills/text-to-video-multi-scenes.md"

    async def prepare(self, arguments, context):
        args = self.validate(arguments)
        duration = format(sum(float(item["duration"]) for item in args["multi_prompt"]), "g")
        return [
            operation(
                self,
                context,
                args,
                {
                    "model_name": "kling-v3",
                    "prompt": "",
                    "multi_prompt": args["multi_prompt"],
                    "multi_shot": True,
                    "shot_type": "customize",
                    "duration": duration,
                    "mode": "pro",
                    "sound": "on",
                    "aspect_ratio": "9:16",
                    "callback_url": "",
                    "external_task_id": "",
                },
                namespace="kling_v2:video",
                service_key="text2video-multi-scenes",
                service_type="kling_t2v_multi_scenes",
                metadata={"poll_interval_ms": 10000},
            )
        ]
