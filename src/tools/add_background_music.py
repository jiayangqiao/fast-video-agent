from ..base.tool_async import ToolAsync
from ..base.types.tool import MediaToolInput
from ._common import NonEmpty, number_config, operation, output_key


class AddBackgroundMusicInput(MediaToolInput):
    videoUrl: NonEmpty
    bgmUrl: NonEmpty


class AddBackgroundMusicTool(ToolAsync):
    name = "add_background_music"
    description = "为完整视频添加背景音乐，保留原视频人声。"
    input_model = AddBackgroundMusicInput
    skill_path = "skills/add-background-music.md"

    async def prepare(self, arguments, context):
        args = self.validate(arguments)
        volume = number_config(
            self.configuration(context), "bgm_volume", "BGM_VOLUME", 0.1, low=0, high=1
        )
        return [
            operation(
                self,
                context,
                args,
                {
                    "bgm_url": args["bgmUrl"],
                    "end_delay": 0,
                    "video_url": args["videoUrl"],
                    "bgm_volume": volume,
                    "output_key": output_key("bgm"),
                    "concat_type": "add_bgm",
                    "start_delay": 0,
                    "video_volume": 1,
                    "match_audio_duration": False,
                },
                urls=[args["videoUrl"], args["bgmUrl"]],
            )
        ]
