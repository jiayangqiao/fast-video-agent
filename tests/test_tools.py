import json
from pathlib import Path

import pytest
from pydantic import ValidationError

from fast_video_agent.base.types.tool import PreparedOperation, ToolContext
from fast_video_agent.tools import get_tools
from fast_video_agent.tools.add_subtitles import infer_bottom_margin, split_scripts
from fast_video_agent.tools.gen_title_sticker import GenTitleStickerTool

VIDEO = "https://example.test/a.mp4"
AUDIO = "https://example.test/a.wav"
IMAGE = "https://example.test/a.png"
SUBTITLE = "https://example.test/a.srt"

SAMPLES = {
    "concat_videos": {"videoUrls": [VIDEO]},
    "add_background_music": {"videoUrl": VIDEO, "bgmUrl": AUDIO},
    "image_frames_2_video": {
        "image_url": IMAGE,
        "duration": 3,
        "video_width": 1080,
        "video_height": 1920,
    },
    "video_tts_speed_match": {"videoUrls": [VIDEO], "audioUrls": [AUDIO], "sceneIndexs": [2]},
    "alter_video_rate": {"videoUrl": VIDEO, "bitrate": 4000},
    "add_image_to_video": {"video_url": VIDEO, "sticker_url": IMAGE},
    "gen_subtitles": {"audioUrls": [AUDIO], "sceneIndexs": [2]},
    "add_subtitles": {
        "videoUrls": [VIDEO],
        "subTitleUrls": [SUBTITLE],
        "scripts": ["你好，世界。"],
        "sceneIndexs": [2],
        "bboxUrls": [None],
    },
    "image_2_image": {"description": "自然光人像", "referenceImageUrls": [IMAGE]},
    "image_2_video": {"startImageUrls": [IMAGE], "endImageUrls": [], "durations": [5]},
    "text_to_video_multi_scenes": {
        "multi_prompt": [{"index": 0, "prompt": "产品特写", "duration": "3"}]
    },
    "gen_big_character_poster": {"title": "标题", "contents": ["一", "二", "三", "四", "五"]},
    "gen_title_sticker": {"title": "标题"},
    "gen_tts_cosyvoice": {
        "clips": ["你好世界"],
        "promptWav": AUDIO,
        "referenceAudioKey": "voice/a.wav",
        "instructText": "自然流畅",
        "sceneIndexs": [2],
        "retryTimes": 0,
        "speed": 1.2,
    },
    "lip_sync": {"ttsUrls": [AUDIO], "videoUrls": [VIDEO], "sceneIndexs": [2]},
    "gen_scripts": {"scriptsRequirements": [{"charNum": 30, "prompt": "介绍产品"}]},
    "modify_script": {
        "clips": [{"text": "你好"}],
        "scriptStrategy": {"script_suggestion": "自然"},
        "retryTimes": 0,
    },
    "select_tts": {"videoInfo": {}, "ttsStrategy": {"tts_suggestion": "女声自然"}},
    "select_background_music": {"videoInfo": {}, "bgmStrategy": {"bgm_suggestion": "轻松"}},
    "select_digital_human": {
        "digitalHumanLabel": "Z世代",
        "gender": "女",
        "ttsSuggestion": "女声自然",
    },
}


@pytest.mark.parametrize("name,arguments", SAMPLES.items())
async def test_all_original_tools_are_executable_and_have_packaged_skills(name, arguments):
    tools = get_tools()
    assert len(tools) == 20
    tool = tools[name]
    assert tool.schema()["function"]["name"] == name
    assert (Path(__file__).parents[1] / "src/fast_video_agent" / tool.skill_path).is_file()
    context = ToolContext(session_id="test-session", inputs={"biz": "test", "channel": "test"})
    if tool.is_async:
        operations = await tool.prepare(arguments, context)
        assert operations
        for op in operations:
            assert op.config
            assert op.biz == "test"
            assert PreparedOperation.model_validate_json(op.model_dump_json()) == op
    else:
        result = await tool.execute(arguments, context)
        assert result["url"]
        assert result["data"]["digital_human"]["gender"] == "女"


async def test_precise_media_routes_and_payloads():
    tools = get_tools()
    context = ToolContext(session_id="payload")
    cases = {
        "alter_video_rate": (
            "video_clip_v1",
            "clip",
            {"video_resolution": "720:1280", "bitrate": 4000},
        ),
        "concat_videos": (
            "video_clip_v1",
            "clip",
            {"concat_type": "normal", "resize_to_first": True, "crossfade_duration": 0},
        ),
        "add_background_music": (
            "video_clip_v1",
            "clip",
            {
                "concat_type": "add_bgm",
                "bgm_volume": 0.1,
                "video_volume": 1,
                "match_audio_duration": False,
            },
        ),
        "image_frames_2_video": (
            "video_clip_v1",
            "clip",
            {"concat_type": "image_frames_2_video", "video_width": 720, "video_height": 1280},
        ),
        "gen_subtitles": (
            "video_clip_v1",
            "clip",
            {
                "concat_type": "generate_subtitles_v2",
                "language": "zh",
                "model_name": "large",
                "subtitle_format": "srt",
            },
        ),
        "image_2_image": (
            "wan_qin_gemini",
            "multimodal",
            {
                "model_name": "gemini-3-pro-image-preview",
                "resolution": "1K",
                "aspect_ratio": "9:16",
            },
        ),
        "image_2_video": (
            "wan_qin_vidu",
            "video_generation",
            {"model": "viduq3-turbo", "images": [IMAGE], "duration": 5},
        ),
        "text_to_video_multi_scenes": (
            "kling_v2:video",
            "text2video-multi-scenes",
            {"model_name": "kling-v3", "mode": "pro", "multi_shot": True, "duration": "3"},
        ),
        "gen_big_character_poster": ("design_ai_v1", "generate_resource", {}),
        "gen_title_sticker": ("design_ai_v1", "generate_resource", {}),
    }
    for name, (namespace, service_key, expected) in cases.items():
        op = (await tools[name].prepare(SAMPLES[name], context))[0]
        assert (op.namespace, op.service_key) == (namespace, service_key)
        assert {key: op.config[key] for key in expected} == expected


async def test_tts_instruction_speed_and_fallback_keep_provider_contract():
    tool = get_tools()["gen_tts_cosyvoice"]
    context = ToolContext(session_id="voice")
    original = SAMPLES["gen_tts_cosyvoice"]
    for retry in (0, 1):
        op = (await tool.prepare({**original, "retryTimes": retry}, context))[0]
        assert (op.namespace, op.service_key) == ("tts_cosyvoice", "dag")
        assert op.config["tts_text"] == "你好世界"
        assert op.config["speed"] == 1.2
        assert op.config["instruct_text"] == "You are a helpful assistant. 自然流畅 <|endofprompt|>"
        assert op.metadata["sceneIndex"] == 2
    op = (await tool.prepare({**original, "retryTimes": 2}, context))[0]
    assert (op.namespace, op.service_key) == ("index_tts_v2", "tts")
    assert op.config["referenceAudioKey"] == "voice/a.wav"
    assert op.config["speed"] == 1.2
    assert op.config["emoVector"] == [0] * 8


async def test_fixed_layout_cannot_be_overridden_by_model():
    tool = get_tools(tool_config={"sticker_param": {"x": 10, "scale": 0.8}})["add_image_to_video"]
    op = (
        await tool.prepare(
            {**SAMPLES[tool.name], "x": 999, "scale": 10}, ToolContext(session_id="layout")
        )
    )[0]
    assert op.config["elements"][0]["x"] == 10
    assert op.config["elements"][0]["y"] == 0
    assert op.config["elements"][0]["scale"] == 0.8
    assert "x" not in tool.schema()["function"]["parameters"]["properties"]


@pytest.mark.parametrize(
    "name,field",
    [
        ("lip_sync", "ttsUrls"),
        ("add_subtitles", "scripts"),
        ("gen_subtitles", "sceneIndexs"),
        ("video_tts_speed_match", "audioUrls"),
    ],
)
async def test_batch_validation_prevents_partially_submitted_mismatched_scenes(name, field):
    tool = get_tools()[name]
    with pytest.raises((ValueError, ValidationError)):
        await tool.prepare({**SAMPLES[name], field: []}, ToolContext(session_id="bad"))


async def test_known_asset_and_scene_consistency():
    tool = get_tools()["alter_video_rate"]
    context = ToolContext(
        session_id="assets",
        assets=[{"id": 7, "url": VIDEO, "status": "ready", "metadata": {"sceneIndex": 3}}],
    )
    op = (await tool.prepare({**SAMPLES[tool.name], "inputAssetId": 7, "sceneIndex": 3}, context))[
        0
    ]
    assert op.source_ids == [7]
    with pytest.raises(ValueError, match="分镜"):
        await tool.prepare({**SAMPLES[tool.name], "inputAssetId": 7, "sceneIndex": 8}, context)
    with pytest.raises(ValueError, match="不存在"):
        await tool.prepare({**SAMPLES[tool.name], "inputAssetId": 8}, context)


async def test_shared_url_selects_correct_scene_asset():
    context = ToolContext(
        session_id="shared",
        assets=[
            {"id": 1, "url": VIDEO, "status": "ready", "metadata": {"sceneIndex": 1}},
            {"id": 2, "url": VIDEO, "status": "ready", "metadata": {"sceneIndex": 2}},
        ],
    )
    tool = get_tools()["alter_video_rate"]
    operation = (await tool.prepare({**SAMPLES[tool.name], "sceneIndex": 2}, context))[0]
    assert operation.source_ids == [2]
    with pytest.raises(ValueError, match="多个分镜"):
        await tool.prepare(SAMPLES[tool.name], context)


async def test_title_expression_payload_keeps_template_metadata(tmp_path):
    document = {
        "a": {
            "id": "123",
            "design_ai_template_items": [
                {
                    "item_type": 2,
                    "item_value": {"$type$": "expression", "scene": 4, "payload": "old"},
                },
                {"item_type": 2, "item_value": "subtitle"},
            ],
        }
    }
    (tmp_path / "title_templates.json").write_text(json.dumps(document))
    tool = GenTitleStickerTool(data_dir=tmp_path)
    op = (await tool.prepare({"title": "new"}, ToolContext(session_id="title")))[0]
    assert op.config["design_ai_template_items"][0]["item_value"] == {
        "$type$": "expression",
        "scene": 4,
        "payload": "new",
    }
    assert op.config["design_ai_template_items"][1]["item_value"] == "subtitle"
    assert document["a"]["design_ai_template_items"][0]["item_value"]["payload"] == "old"


def test_subtitle_margin_prefers_bottom_text_and_preserves_punctuation():
    assert (
        infer_bottom_margin(
            {
                "video_height": 1280,
                "stable_regions": [
                    {"bbox": {"y": 150, "height": 100}},
                    {"bbox": {"y": 1077, "height": 87}},
                ],
            }
        )
        == 116
    )
    assert infer_bottom_margin({}) == 260
    assert split_scripts("今天天气不错，真的好极了！😄") == ["今天天气不错，", "真的好极了！😄"]


async def test_llm_payloads_preserve_postprocess_and_do_not_persist_secret():
    tools = get_tools(
        tool_config={
            "script_model_id": "scripts",
            "tool_model_id": "choices",
            "fallback_model_id": "fallback",
            "llm_base_url": "https://model.test/v1",
            "apiKey": "must-not-persist",
        }
    )
    context = ToolContext(session_id="llm")
    expected = {
        "gen_scripts": "wrap",
        "modify_script": "wrap",
        "select_tts": "parse",
        "select_background_music": "parse-remap",
    }
    for name, kind in expected.items():
        op = (await tools[name].prepare(SAMPLES[name], context))[0]
        assert (op.namespace, op.service_key) == ("async_llm_exec", "invoke")
        assert op.config["resultPostProcess"]["kind"] == kind
        assert "apiKey" not in op.config
        assert "must-not-persist" not in op.model_dump_json()
        assert "${" not in op.config["prompt"]
    op = (await tools["gen_scripts"].prepare({**SAMPLES["gen_scripts"], "retryTimes": 1}, context))[
        0
    ]
    assert op.config["modelId"] == "fallback"


async def test_digital_human_does_not_infer_gender_from_audience_label():
    with pytest.raises(ValueError, match="性别"):
        await get_tools()["select_digital_human"].execute(
            {**SAMPLES["select_digital_human"], "gender": "男"}, ToolContext(session_id="gender")
        )
