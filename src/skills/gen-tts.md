---
name: gen-tts
description: gen_tts 工具使用规则 - 按 scene_index 批量合成 TTS 音频
tags: [tool, tts, audio, async, orchestrator]
version: 1.0.0
layer: domain
applicable_agents: [Orchestrator]
---

# gen_tts 工具

## 触发条件

- 仅当 `tts_strategy.tts_modify_flag == true` 或 `script_strategy.script_modify_flag == true` 时调用。
- 两个 flag 均为 false 时跳过，`tts_audio_urls` 复用 `scenes[i].audio_url`。

## 入参

- `clips`: 只传需要合成 TTS 的口播文本列表，顺序必须与 `sceneIndexs` 一致。
- `ttsKey`: 必须来自 `select_tts` 的返回值。
- `sceneIndexs`: 与 `clips` 一一对应，使用当前有效分镜的 `scene_index`。

## 合并分镜规则

- 若已执行数字人相邻分镜合并，每个合并分镜只允许传入一条覆盖完整 `merged_duration` 的文本。
- `script_modify_flag == true` 时使用 `gen_script` 为合并分镜生成的整段文案。
- `script_modify_flag == false` 时使用 `merged_transcription_text`。

## 禁止事项

- 不得对合并分镜内部旧分镜分别调用 TTS。
- 不得复用被合并旧分镜的 `audio_url` 作为合并分镜音频。
- 不得对没有口播文案的无人分镜调用 TTS。

## 异步结果

- 本工具返回 `toolType: "async"` 时，由代码层自动进入中断等待，不要主动调用中断工具。
