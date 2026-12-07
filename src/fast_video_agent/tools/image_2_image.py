from pydantic import Field

from ..base.tool_async import ToolAsync
from ..base.types.tool import MediaToolInput
from ._common import NonEmpty, assert_extensions, operation


class Image2ImageInput(MediaToolInput):
    description: NonEmpty
    referenceImageUrls: list[NonEmpty] = Field(min_length=1)


class Image2ImageTool(ToolAsync):
    name = "image_2_image"
    description = "基于参考图和描述生成一张竖屏图像。"
    input_model = Image2ImageInput
    skill_path = "skills/image-2-image.md"

    async def prepare(self, arguments, context):
        args = self.validate(arguments)
        assert_extensions(
            args["referenceImageUrls"], set("jpg jpeg png gif webp bmp svg tiff tif".split())
        )
        return [
            operation(
                self,
                context,
                args,
                {
                    "prompt": "**生成一张图片**\n\n" + args["description"],
                    "reference_images": args["referenceImageUrls"],
                    "model_name": "gemini-3-pro-image-preview",
                    "aspect_ratio": "9:16",
                    "resolution": "1K",
                },
                namespace="wan_qin_gemini",
                service_key="multimodal",
                asset_type="image",
                vendor_extras={"taskType": "image2image"},
                urls=args["referenceImageUrls"],
            )
        ]
