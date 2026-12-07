from typing import Literal

from pydantic import Field

from ..base.tool_async import ToolAsync
from ..base.types.tool import MediaToolInput
from ._common import NonEmpty, number_config, operation, output_key


class AddImageToVideoInput(MediaToolInput):
    video_url: NonEmpty
    sticker_url: NonEmpty
    start_time: float = Field(default=0, ge=0)
    duration: float | None = Field(default=None, gt=0)
    animation: Literal["none", "fade", "bounce"] = "none"
    animation_duration: float = Field(default=0.5, ge=0.1, le=5)


class AddImageToVideoTool(ToolAsync):
    name = "add_image_to_video"
    description = "将贴纸叠加到视频；位置和缩放来自服务配置，模型不可覆盖。"
    input_model = AddImageToVideoInput
    skill_path = "skills/add-image-to-video.md"

    async def prepare(self, arguments, context):
        args = self.validate(arguments)
        settings = self.configuration(context)
        layout = settings.get("sticker_param", settings.get("stickerParam", {}))
        layout = layout if isinstance(layout, dict) else {}
        element = {
            "element_url": args["sticker_url"],
            "element_type": "image",
            **{
                key: number_config(layout, key, key, default)
                for key, default in [("x", 0), ("y", 0), ("scale", 0.67)]
            },
            **{
                key: args[key]
                for key in ["start_time", "duration", "animation", "animation_duration"]
                if key in args
            },
        }
        return [
            operation(
                self,
                context,
                args,
                {
                    "concat_type": "add_elements",
                    "base_video_url": args["video_url"],
                    "elements": [element],
                    "stretch_to_video_width": False,
                    "output_key": output_key("add_image_to_video"),
                },
                urls=[args["video_url"], args["sticker_url"]],
            )
        ]
