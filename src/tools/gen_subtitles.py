from uuid import uuid4

from pydantic import Field

from ..base.tool_async import ToolAsync
from ..base.types.tool import MediaToolInput
from ._common import NonEmpty, assert_extensions, operation, require_parallel


class GenSubtitlesInput(MediaToolInput):
    audioUrls: list[NonEmpty] = Field(min_length=1)
    sceneIndexs: list[int]


class GenSubtitlesTool(ToolAsync):
    name = "gen_subtitles"
    description = "根据逐分镜音频或视频生成中文字幕SRT文件。"
    input_model = GenSubtitlesInput
    skill_path = "skills/gen-subtitles.md"

    async def prepare(self, arguments, context):
        args = self.validate(arguments)
        count = require_parallel(args, "audioUrls", "sceneIndexs")
        assert_extensions(
            args["audioUrls"],
            set(
                "mp3 wav wma aac flac ogg m4a alac mp4 mov avi mkv webm flv wmv m4v mpeg mpg 3gp ts mts m2ts".split()
            ),
        )
        return [
            operation(
                self,
                context,
                args,
                {
                    "language": "zh",
                    "audio_url": args["audioUrls"][i],
                    "model_name": "large",
                    "output_key": f"subtitles/{uuid4().hex}.srt",
                    "concat_type": "generate_subtitles_v2",
                    "subtitle_format": "srt",
                },
                asset_type="subtitle",
                scene=args["sceneIndexs"][i],
                urls=[args["audioUrls"][i]],
            )
            for i in range(count)
        ]
