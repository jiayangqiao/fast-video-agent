from pydantic import Field

from ..base.tool_async import ToolAsync
from ..base.types.tool import MediaToolInput
from ._common import NonEmpty, operation, output_key


class ConcatVideosInput(MediaToolInput):
    videoUrls: list[NonEmpty] = Field(min_length=1, description="按拼接顺序排列的分镜视频 URL")


class ConcatVideosTool(ToolAsync):
    name = "concat_videos"
    description = "按照输入顺序拼接分镜视频，生成完整视频。"
    input_model = ConcatVideosInput
    skill_path = "skills/concat-videos.md"

    async def prepare(self, arguments, context):
        args = self.validate(arguments)
        return [
            operation(
                self,
                context,
                args,
                {
                    "output_key": output_key("concat"),
                    "video_urls": args["videoUrls"],
                    "concat_type": "normal",
                    "resize_to_first": True,
                    "crossfade_duration": 0,
                },
                urls=args["videoUrls"],
            )
        ]
