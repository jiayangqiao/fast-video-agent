import asyncio
import math
import unicodedata
from typing import Any

import httpx
from pydantic import Field

from ..base.tool_async import ToolAsync
from ..base.types.tool import MediaToolInput
from ._common import NonEmpty, operation, require_parallel, resolve_resource_url


def infer_bottom_margin(document: dict[str, Any]) -> int:
    height = document.get("video_height")
    if not isinstance(height, (int, float)) or not math.isfinite(height) or height <= 0:
        return 260
    margins = []
    for region in document.get("stable_regions", []):
        box = region.get("bbox") or {}
        if all(
            isinstance(box.get(k), (int, float)) and math.isfinite(box[k]) for k in ("y", "height")
        ):
            margins.append(height - box["y"] - box["height"])
    if not margins:
        return 260
    candidates = [margin for margin in margins if margin < height / 2] or margins
    return max(0, min(500, math.floor(min(candidates) + 0.5)))


def split_scripts(text: str) -> list[str]:
    """Keep punctuation/symbol runs attached to the preceding phrase, as in TS."""
    segments, current = [], ""
    previous_symbol = False
    for char in text:
        symbol = unicodedata.category(char)[0] in {"P", "S"}
        if previous_symbol and not symbol:
            if current.strip():
                segments.append(current.strip())
            current = ""
        current += char
        previous_symbol = symbol
    if current.strip():
        segments.append(current.strip())
    return segments


class AddSubtitlesInput(MediaToolInput):
    videoUrls: list[NonEmpty] = Field(min_length=1)
    subTitleUrls: list[NonEmpty] = Field(min_length=1)
    scripts: list[str] = Field(min_length=1)
    sceneIndexs: list[int]
    bboxUrls: list[str | None]


class AddSubtitlesTool(ToolAsync):
    name = "add_subtitles"
    description = "逐分镜烧录字幕，优先恢复原画面底部字幕位置，按标点切分口播文本。"
    input_model = AddSubtitlesInput
    skill_path = "skills/add-subtitles.md"

    async def _margin(self, value, context):
        if not value:
            return 260
        for asset in context.assets:
            if asset.get("url") == value and isinstance(asset.get("data"), dict):
                return infer_bottom_margin(asset["data"])
        try:
            url = resolve_resource_url(value, self.configuration(context))
            if url.startswith("demo:"):
                return 260
            async with httpx.AsyncClient(timeout=15, follow_redirects=True) as client:
                response = await client.get(url)
                response.raise_for_status()
                return infer_bottom_margin(response.json())
        except (ValueError, TypeError, KeyError, httpx.HTTPError):
            return 260

    async def prepare(self, arguments, context):
        args = self.validate(arguments)
        count = require_parallel(
            args, "videoUrls", "subTitleUrls", "scripts", "sceneIndexs", "bboxUrls"
        )
        try:
            margins = await asyncio.wait_for(
                asyncio.gather(*(self._margin(value, context) for value in args["bboxUrls"])), 20
            )
        except TimeoutError:
            margins = [260] * count
        return [
            operation(
                self,
                context,
                args,
                {
                    "position": "bottom",
                    "font_name": "ZhanKuKuaiLeTi2016XiuDingBan-1",
                    "font_size": 50,
                    "video_url": args["videoUrls"][i],
                    "subtitle_urls": [
                        resolve_resource_url(args["subTitleUrls"][i], self.configuration(context))
                    ],
                    "font_color": "white",
                    "concat_type": "add_subtitles",
                    "bottom_margin": margins[i],
                    "scripts": split_scripts(args["scripts"][i]),
                },
                scene=args["sceneIndexs"][i],
                urls=[args["videoUrls"][i], args["subTitleUrls"][i]],
                metadata={"bottomMargin": margins[i], "bboxUrl": args["bboxUrls"][i]},
            )
            for i in range(count)
        ]
