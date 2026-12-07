from pydantic import Field

from ..base.tool_async import ToolAsync
from ..base.types.tool import MediaToolInput
from ._common import NonEmpty, operation, public_url, require_parallel


class StartEndToVideoInput(MediaToolInput):
    startImageUrls: list[NonEmpty] = Field(min_length=1)
    endImageUrls: list[str]
    durations: list[int]


class StartEndToVideoTool(ToolAsync):
    name = "image_2_video"
    description = "逐分镜以首帧和可选尾帧合成视频；无尾帧时走单图生成。"
    input_model = StartEndToVideoInput
    skill_path = "skills/image-2-video.md"

    async def prepare(self, arguments, context):
        args = self.validate(arguments)
        count = require_parallel(args, "startImageUrls", "durations")
        if len(args["endImageUrls"]) not in {0, count}:
            raise ValueError("endImageUrls 应为空列表或与首帧列表长度一致（缺少尾帧用空字符串）")
        if any(duration <= 0 for duration in args["durations"]):
            raise ValueError("durations 必须为正整数")
        scenes = args.get("sceneIndexs")
        if scenes is not None and len(scenes) != count:
            raise ValueError("sceneIndexs 必须与首帧列表长度一致")
        prompt = (self.data_dir / "vidu_prompt.txt").read_text(encoding="utf-8")
        result = []
        for i, start in enumerate(args["startImageUrls"]):
            end = args["endImageUrls"][i] if args["endImageUrls"] else ""
            images = (
                [
                    public_url(start, self.configuration(context)),
                    public_url(end, self.configuration(context)),
                ]
                if end
                else [start]
            )
            result.append(
                operation(
                    self,
                    context,
                    args,
                    {
                        "images": images,
                        "prompt": prompt,
                        "model": "viduq3-turbo",
                        "duration": args["durations"][i],
                    },
                    namespace="wan_qin_vidu",
                    service_key="video_generation",
                    vendor_extras={"taskType": "start-end2video" if end else "img2video"},
                    scene=scenes[i] if scenes else None,
                    urls=[start, end] if end else [start],
                    metadata={"poll_interval_ms": 15000},
                )
            )
        return result
