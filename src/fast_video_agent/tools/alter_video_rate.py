from urllib.parse import urlsplit

from pydantic import Field, field_validator

from ..base.tool_async import ToolAsync
from ..base.types.tool import MediaToolInput
from ._common import NonEmpty, operation, output_key


class AlterVideoRateInput(MediaToolInput):
    videoUrl: NonEmpty
    bitrate: int = Field(ge=1000, le=20000, description="视频码率kbps")
    fps: float | None = Field(default=None, ge=20)
    audioBitrate: float | None = Field(default=None, ge=32)
    videoResolution: str = Field(default="720:1280", min_length=1)

    @field_validator("videoUrl")
    @classmethod
    def valid_url(cls, value):
        if urlsplit(value).scheme not in {"https", "http", "demo"} or not urlsplit(value).netloc:
            raise ValueError("videoUrl 必须是完整 URL")
        return value

    @field_validator("videoResolution")
    @classmethod
    def normalized_resolution(cls, value):
        if value is not None and not value.strip():
            raise ValueError("videoResolution 不能为空")
        return value.strip() if value is not None else None


class AlterVideoRateTool(ToolAsync):
    name = "alter_video_rate"
    description = "按指定码率、可选帧率/音频码率/分辨率重新编码视频。"
    input_model = AlterVideoRateInput
    skill_path = "skills/alter-video-rate.md"

    async def prepare(self, arguments, context):
        args = self.validate(arguments)
        config = {
            "concat_type": "adjust_video_by_attributes",
            "video_url": args["videoUrl"],
            "bitrate": args["bitrate"],
            "output_key": output_key("bitrate"),
        }
        for field, target in [
            ("fps", "fps"),
            ("audioBitrate", "audio_bitrate"),
            ("videoResolution", "video_resolution"),
        ]:
            if field in args:
                config[target] = args[field]
        return [operation(self, context, args, config, urls=[args["videoUrl"]])]
