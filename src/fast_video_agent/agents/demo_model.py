"""An explicitly simulated planner exercising the real durable tool/task pipeline."""

from __future__ import annotations

import json
from uuid import uuid4

from ..base.types.model import ModelResponse, ToolCall


class VideoDemoModel:
    async def complete(self, messages, tools=None, **options):
        state = {}
        for message in messages:
            if message.get("role") == "system" and str(message.get("content", "")).startswith(
                "RUNTIME_FACTS:"
            ):
                state = json.loads(message["content"].split(":", 1)[1])
        if state.get("pending_review"):
            return ModelResponse(
                tool_calls=[
                    ToolCall(id=uuid4().hex, name=call["name"], arguments=call["arguments"])
                    for call in state["pending_review"]
                ]
            )
        assets = [item for item in state.get("assets", []) if item["status"] == "ready"]
        by_name = {item["label"]: item for item in assets}
        video_info = state.get("video_info", {"total_scenes": 0})

        def call(name, arguments):
            return ToolCall(id=uuid4().hex, name=name, arguments=arguments)

        if not all(
            name in by_name for name in ("gen_scripts", "select_tts", "select_background_music")
        ):
            requests = [
                call(
                    "gen_scripts",
                    {
                        "scriptsRequirements": [
                            {"charNum": 50, "prompt": "演示视频：介绍产品价值，邀请进一步了解。"}
                        ],
                        "retryTimes": 0,
                    },
                ),
                call(
                    "select_tts",
                    {"videoInfo": video_info, "ttsStrategy": {"tts_suggestion": "清晰自然"}},
                ),
                call(
                    "select_background_music",
                    {"videoInfo": video_info, "bgmStrategy": {"bgm_suggestion": "轻快柔和"}},
                ),
            ]
            return ModelResponse(tool_calls=[item for item in requests if item.name not in by_name])
        if "gen_tts_cosyvoice" not in by_name:
            return ModelResponse(
                tool_calls=[
                    call(
                        "gen_tts_cosyvoice",
                        {
                            "clips": ["这是一段本地模拟视频，欢迎进一步了解。"],
                            "promptWav": "demo://reference.wav",
                            "referenceAudioKey": "demo-reference",
                            "instructText": "自然清晰",
                            "sceneIndexs": [1],
                            "retryTimes": 0,
                            "speed": 1.0,
                        },
                    )
                ]
            )
        if "gen_big_character_poster" not in by_name:
            return ModelResponse(
                tool_calls=[
                    call(
                        "gen_big_character_poster",
                        {
                            "title": "本地演示",
                            "contents": [
                                "清晰表达",
                                "真实流程",
                                "可靠恢复",
                                "可扩展工具",
                                "了解更多",
                            ],
                            "sceneIndex": 1,
                        },
                    )
                ]
            )
        if "image_frames_2_video" not in by_name:
            return ModelResponse(
                tool_calls=[
                    call(
                        "image_frames_2_video",
                        {
                            "image_url": by_name["gen_big_character_poster"]["url"],
                            "duration": 5,
                            "video_width": 720,
                            "video_height": 1280,
                            "sceneIndex": 1,
                        },
                    )
                ]
            )
        if "video_tts_speed_match" not in by_name:
            return ModelResponse(
                tool_calls=[
                    call(
                        "video_tts_speed_match",
                        {
                            "videoUrls": [by_name["image_frames_2_video"]["url"]],
                            "audioUrls": [by_name["gen_tts_cosyvoice"]["url"]],
                            "sceneIndexs": [1],
                        },
                    )
                ]
            )
        if "gen_subtitles" not in by_name:
            return ModelResponse(
                tool_calls=[
                    call(
                        "gen_subtitles",
                        {"audioUrls": [by_name["gen_tts_cosyvoice"]["url"]], "sceneIndexs": [1]},
                    )
                ]
            )
        if "add_subtitles" not in by_name:
            return ModelResponse(
                tool_calls=[
                    call(
                        "add_subtitles",
                        {
                            "videoUrls": [by_name["video_tts_speed_match"]["url"]],
                            "subTitleUrls": [by_name["gen_subtitles"]["url"]],
                            "scripts": ["这是一段本地模拟视频，欢迎进一步了解。"],
                            "sceneIndexs": [1],
                            "bboxUrls": [None],
                        },
                    )
                ]
            )
        if "add_background_music" not in by_name:
            bgm = by_name["select_background_music"].get("url") or "demo://background.mp3"
            return ModelResponse(
                tool_calls=[
                    call(
                        "add_background_music",
                        {"videoUrl": by_name["add_subtitles"]["url"], "bgmUrl": bgm},
                    )
                ]
            )
        return ModelResponse(content=f"模拟流程已完成：{by_name['add_background_music']['url']}")

    async def stream(self, messages, tools=None, **options):
        yield await self.complete(messages, tools, **options)

    async def aclose(self):
        pass
