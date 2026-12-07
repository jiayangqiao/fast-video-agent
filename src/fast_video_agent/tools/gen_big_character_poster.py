import copy
import random

from pydantic import Field

from ..base.tool_async import ToolAsync
from ..base.types.tool import ToolInput
from ._common import NonEmpty, load_data, operation


class GenBigCharacterPosterInput(ToolInput):
    title: NonEmpty
    contents: list[str] = Field(min_length=5, max_length=5)


class GenBigCharacterPosterTool(ToolAsync):
    name = "gen_big_character_poster"
    description = "将标题和五条文案按换行合并，填入大字报模板的全部文字位。"
    input_model = GenBigCharacterPosterInput
    skill_path = "skills/gen-big-character-poster.md"

    async def prepare(self, arguments, context):
        args = self.validate(arguments)
        if not args["title"].strip():
            raise ValueError("title 不能为空")
        templates = load_data(self, "sticker_templates.json")
        if not templates:
            raise ValueError("大字报模板清单为空")
        config = copy.deepcopy(random.choice(list(templates.values())))
        merged = "\n".join([args["title"], *args["contents"]]).rstrip("\r\n")
        for item in config["design_ai_template_items"]:
            if int(item["item_type"]) == 2:
                item["item_value"] = merged
        config = {
            "id": config["id"],
            "design_ai_template_items": config["design_ai_template_items"],
        }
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
