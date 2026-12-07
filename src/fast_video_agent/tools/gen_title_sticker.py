import copy
import random

from ..base.tool_async import ToolAsync
from ..base.types.tool import ToolInput
from ._common import NonEmpty, load_data, operation


class GenTitleStickerInput(ToolInput):
    title: NonEmpty


class GenTitleStickerTool(ToolAsync):
    name = "gen_title_sticker"
    description = "生成标题贴纸；仅替换模板首个文字位，保留表达式结构和其他占位内容。"
    input_model = GenTitleStickerInput
    skill_path = "skills/gen-title-sticker.md"

    async def prepare(self, arguments, context):
        args = self.validate(arguments)
        if not args["title"].strip():
            raise ValueError("title 不能为空")
        templates = load_data(self, "title_templates.json")
        if not templates:
            raise ValueError("标题贴纸模板清单为空")
        config = copy.deepcopy(random.choice(list(templates.values())))
        items = config.get("design_ai_template_items")
        if not items:
            raise ValueError("标题贴纸模板缺少文字位")
        if isinstance(items[0]["item_value"], dict):
            items[0]["item_value"]["payload"] = args["title"].strip()
        else:
            items[0]["item_value"] = args["title"].strip()
        config = {"id": config["id"], "design_ai_template_items": items}
        return [
            operation(
                self,
                context,
                args,
                config,
                namespace="design_ai_v1",
                service_key="generate_resource",
                asset_type="image",
                vendor_extras={
                    "templateId": str(config["id"]),
                    "creator": self.configuration(context).get(
                        "design_ai_creator", "fast-video-agent"
                    ),
                    "source": "http",
                },
                metadata={"template_id": str(config["id"])},
            )
        ]
