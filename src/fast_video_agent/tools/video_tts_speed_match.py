from pydantic import Field

from ..base.tool_async import ToolAsync
from ..base.types.tool import MediaToolInput
from ._common import NonEmpty, operation, output_key, require_parallel


class VideoTtsSpeedMatchInput(MediaToolInput):
    videoUrls: list[NonEmpty] = Field(min_length=1)
    audioUrls: list[NonEmpty] = Field(min_length=1)
    sceneIndexs: list[int]


class VideoTtsSpeedMatchTool(ToolAsync):
    name = "video_tts_speed_match"
    description = "逐分镜对齐视频和TTS音频时长，所有输入列表必须一一对应。"
    input_model = VideoTtsSpeedMatchInput
    skill_path = "skills/video-tts-speed-match.md"

    async def prepare(self, arguments, context):
        args = self.validate(arguments)
        count = require_parallel(args, "videoUrls", "audioUrls", "sceneIndexs")
        return [
            operation(
                self,
                context,
                args,
                {
                    "audio_url": args["audioUrls"][i],
                    "video_url": args["videoUrls"][i],
                    "output_key": output_key("tts_speed_match"),
                    "concat_type": "video_tts_speed_match",
                },
                scene=args["sceneIndexs"][i],
                urls=[args["videoUrls"][i], args["audioUrls"][i]],
            )
            for i in range(count)
        ]
