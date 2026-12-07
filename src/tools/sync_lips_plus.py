from pydantic import Field

from ..base.tool_async import ToolAsync
from ..base.types.tool import MediaToolInput
from ._common import NonEmpty, operation, require_parallel


class SyncLipsPlusInput(MediaToolInput):
    ttsUrls: list[NonEmpty] = Field(min_length=1)
    videoUrls: list[NonEmpty] = Field(min_length=1)
    sceneIndexs: list[int]


class SyncLipsPlusTool(ToolAsync):
    name = "lip_sync"
    description = "将逐分镜音频与数字人视频进行HeyGen口型匹配；提交前必须镜像成媒体存储key。"
    input_model = SyncLipsPlusInput
    skill_path = "skills/lip-sync.md"

    async def prepare(self, arguments, context):
        args = self.validate(arguments)
        count = require_parallel(args, "ttsUrls", "videoUrls", "sceneIndexs")
        return [
            operation(
                self,
                context,
                args,
                {"video": args["videoUrls"][i], "audio": args["ttsUrls"][i]},
                namespace="heygen",
                service_key="lip_sync",
                scene=args["sceneIndexs"][i],
                urls=[args["videoUrls"][i], args["ttsUrls"][i]],
                metadata={
                    "required_mirrors": {
                        "video": args["videoUrls"][i],
                        "audio": args["ttsUrls"][i],
                    },
                    "submit_timeout_seconds": 30,
                    "poll_interval_ms": 3000,
                },
            )
            for i in range(count)
        ]
