import json
from typing import Literal
from uuid import uuid4

from pydantic import Field, model_validator

from ..base.tool_async import ToolAsync
from ..base.types.tool import MediaToolInput
from ._common import NonEmpty, operation, require_parallel


class GenTtsCosyvoiceInput(MediaToolInput):
    clips: list[NonEmpty] = Field(min_length=1)
    promptWav: NonEmpty
    referenceAudioKey: NonEmpty
    instructText: str
    sceneIndexs: list[int]
    retryTimes: int = Field(ge=0)
    mode: Literal["cross_lingual", "instruct2", "zero_shot", "sft"] = "instruct2"
    promptText: str | None = None
    speed: float = Field(gt=0, description="原样透传select_tts输出的speed")

    @model_validator(mode="after")
    def zero_shot_text(self):
        if self.mode == "zero_shot" and not self.promptText:
            raise ValueError("zero_shot 模式必须提供 promptText")
        return self


class GenTtsCosyvoiceTool(ToolAsync):
    name = "gen_tts_cosyvoice"
    description = "逐分镜合成语音；明确失败后retryTimes=1继续CosyVoice，>=2使用IndexTTS-V2。"
    input_model = GenTtsCosyvoiceInput
    skill_path = "skills/gen-tts-cosyvoice.md"

    async def prepare(self, arguments, context):
        args = self.validate(arguments)
        count = require_parallel(args, "clips", "sceneIndexs")
        instruction = args["instructText"].strip()
        if not instruction.startswith("You are a helpful assistant."):
            instruction = f"You are a helpful assistant. {instruction}".strip()
        if not instruction.endswith("<|endofprompt|>"):
            instruction = f"{instruction} <|endofprompt|>"
        operations = []
        for i in range(count):
            if args["retryTimes"] >= 2:
                namespace, service_key = "index_tts_v2", "tts"
                config = {
                    "text": args["clips"][i],
                    "referenceAudioKey": args["referenceAudioKey"],
                    "speed": args["speed"],
                    "volume": 1,
                    "pitch": 0,
                    "reverb": False,
                    "emoVector": [0] * 8,
                    "emoAlpha": 0,
                    "useEmoText": False,
                    "emoText": "",
                    "useRandom": False,
                    "intervalSilence": 200,
                    "maxTextTokensPerSegment": 120,
                    "topK": 30,
                    "repetitionPenalty": 10.0,
                    "maxMelTokens": 1500,
                    "temperature": 0.8,
                    "topP": 0.8,
                }
            else:
                namespace, service_key = "tts_cosyvoice", "dag"
                config = {
                    "mode": args["mode"],
                    "tts_text": args["clips"][i],
                    "spk_id": None,
                    "prompt_text": args.get("promptText", ""),
                    "prompt_wav": args["promptWav"],
                    "instruct_text": instruction,
                    "source_wav": None,
                    "zero_shot_spk_id": "",
                    "stream": False,
                    "speed": args["speed"],
                    "text_frontend": True,
                    "extra_params": json.dumps(
                        {
                            "biz": context.inputs.get("biz", "default"),
                            "req_id": f"{context.session_id}_{args['sceneIndexs'][i]}_{uuid4().hex}",
                        }
                    ),
                }
            operations.append(
                operation(
                    self,
                    context,
                    args,
                    config,
                    namespace=namespace,
                    service_key=service_key,
                    asset_type="audio",
                    scene=args["sceneIndexs"][i],
                    metadata={
                        "retryTimes": args["retryTimes"],
                        "submit_timeout_seconds": 150,
                        "poll_interval_ms": 3000 if args["retryTimes"] < 2 else 100,
                    },
                )
            )
        return operations
