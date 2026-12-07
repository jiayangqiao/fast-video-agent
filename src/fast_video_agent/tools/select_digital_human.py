import random
import re
from typing import Literal

from ..base.tool_sync import ToolSync
from ..base.types.tool import ToolInput
from ._common import NonEmpty, load_data

LABELS = (
    "Z世代",
    "小镇中年",
    "小镇老年",
    "小镇青年",
    "新锐白领",
    "精致妈妈",
    "资深中产",
    "都市蓝领",
    "都市银发",
)


def gender_bucket(node):
    return isinstance(node, dict) and any(
        isinstance(node.get(gender), list) for gender in ("男", "女")
    )


def resolve_industry_bucket(node, first=None, second=None):
    if not isinstance(node, dict):
        return None
    industries = [
        key for key, value in node.items() if key not in {"男", "女"} and isinstance(value, dict)
    ]
    if not industries:
        return node if gender_bucket(node) else None
    first_node = node.get(first)
    if not isinstance(first_node, dict):
        first_node = node[random.choice(industries)]
    if gender_bucket(first_node):
        return first_node
    children = [value for value in first_node.values() if gender_bucket(value)]
    candidate = first_node.get(second)
    return candidate if gender_bucket(candidate) else random.choice(children) if children else None


class SelectDigitalHumanInput(ToolInput):
    digitalHumanLabel: Literal[
        "Z世代",
        "小镇中年",
        "小镇老年",
        "小镇青年",
        "新锐白领",
        "精致妈妈",
        "资深中产",
        "都市蓝领",
        "都市银发",
    ]
    gender: Literal["男", "女"]
    ttsSuggestion: NonEmpty
    firstIndustryName: str | None = None
    secondIndustryName: str | None = None


class SelectDigitalHumanTool(ToolSync):
    name = "select_digital_human"
    description = "从画像/行业素材库选择数字人，性别必须与TTS策略原文一致，不能从人群标签推断。"
    input_model = SelectDigitalHumanInput
    skill_path = "skills/select-digital-human.md"

    async def execute(self, arguments, context):
        args = self.validate(arguments)
        match = re.search(r"男声|女声|男性|女性|男|女", args["ttsSuggestion"])
        if match and match.group()[0] != args["gender"]:
            raise ValueError("数字人性别与 ttsSuggestion 原文不一致")
        if not args["ttsSuggestion"].strip():
            raise ValueError("ttsSuggestion 必须传入TTS策略原文")
        catalog = load_data(self, "dmp_digital_humans_add.json")
        bucket = resolve_industry_bucket(
            catalog.get(args["digitalHumanLabel"]),
            args.get("firstIndustryName"),
            args.get("secondIndustryName"),
        )
        choices = bucket.get(args["gender"], []) if bucket else []
        if not choices:
            raise ValueError("素材库中没有匹配画像/性别的数字人")
        selected = random.choice(choices)
        url = selected.get("10s_url") or selected.get("5s_url")
        if not url:
            raise ValueError("所选数字人素材缺少视频 URL")
        return {
            "status": "ok",
            "type": "video",
            "asset_type": "video",
            "url": url,
            "data": {"digital_human": selected, "message": "已经完成数字人形象选择"},
            "metadata": {"sourceAgent": "video-agent", "generationParams": args},
            "label": "选择数字人形象",
        }
