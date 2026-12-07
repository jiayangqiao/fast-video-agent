from pydantic import Field

from ..base.tool_async import ToolAsync
from ..base.types.tool import MediaToolInput
from ._common import NonEmpty, operation, output_key


class ImageFrames2VideoInput(MediaToolInput):
    image_url: NonEmpty
    duration: float = Field(gt=0, description="片段播放秒数")
    video_width: int = Field(description="兼容原接口；输出固定为720×1280")
    video_height: int = Field(description="兼容原接口；输出固定为720×1280")


class ImageFrames2VideoTool(ToolAsync):
    name = "image_frames_2_video"
    description = "将静态图片扩展为指定时长的竖屏视频，固定分辨率720×1280。"
    input_model = ImageFrames2VideoInput
    skill_path = "skills/image-frames-2-video.md"

    async def prepare(self, arguments, context):
        args = self.validate(arguments)
        return [
            operation(
                self,
                context,
                args,
                {
                    "concat_type": "image_frames_2_video",
                    "image_url": args["image_url"],
                    "video_width": 720,
                    "video_height": 1280,
                    "duration": args["duration"],
                    "output_key": output_key("image_frames_to_video"),
                },
                urls=[args["image_url"]],
            )
        ]
