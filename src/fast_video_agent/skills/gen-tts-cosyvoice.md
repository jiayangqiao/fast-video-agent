---
name: gen-tts-cosyvoice
description: gen_tts_cosyvoice 工具使用规则 - 使用 CosyVoice/IndexTTS 按 scene_index 批量合成 TTS 音频
tags: [tool, tts, cosyvoice, audio, async, orchestrator]
version: 1.0.0
layer: domain
applicable_agents: [Orchestrator]
---

# gen_tts_cosyvoice 工具

## 触发条件

- 仅当 `tts_strategy.tts_modify_flag == true` 或 `script_strategy.script_modify_flag == true` 时调用。
- 两个 flag 均为 false 时跳过，`tts_audio_urls` 复用 `scenes[i].audio_url`。

## 入参

- `clips`: 只传需要合成 TTS 的口播文本列表，顺序必须与 `sceneIndexs` 一致。
- `promptWav`: 必须来自 `select_tts` 输出的完整参考音频 URL（`prompt_wav` 字段）。
- `referenceAudioKey`: 必须来自 `select_tts` 输出的相对音频 key（`url` 字段），用于降级链路。
- `instructText`: 音色/情绪/口播风格指令，必须与 `select_tts` 和用户建议一致。
- `sceneIndexs`: 与 `clips` 一一对应，使用当前有效分镜的 `scene_index`。
- `retryTimes`: 首次调用传 0；同一批失败后递增重试。
- `speed`: **必填**。必须直接透传 `select_tts` 工具返回的同一条 tts 记录中的 `speed` 字段（tts_v2.json 中每条音色已预置好对应语速）。严禁自行编造数值；严禁省略。
- `mode`、`promptText` 可选；未明确需要时不要随意填写。

## 合并分镜规则

- 若已执行数字人相邻分镜合并，每个合并分镜只允许传入一条覆盖完整 `merged_duration` 的文本。
- `script_modify_flag == true` 时使用新生成的整段文案。
- `script_modify_flag == false` 时使用 `merged_transcription_text`。

## 禁止事项

- 不得对合并分镜内部旧分镜分别调用 TTS。
- 不得复用被合并旧分镜的 `audio_url` 作为合并分镜音频。
- 不得对没有口播文案的无人分镜调用 TTS。
- 不得自行编造 `promptWav` 或 `referenceAudioKey`。

## 异步结果

- 本工具返回 `toolType: "async"` 时，由代码层自动进入中断等待，不要主动调用中断工具。
