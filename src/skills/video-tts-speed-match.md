---
name: video-tts-speed-match
description: video_tts_speed_match 工具使用规则 - 无人分镜视频与口播音频时长对齐
tags: [tool, speed-match, video, audio, async, orchestrator]
version: 1.0.0
layer: domain
applicable_agents: [Orchestrator]
---

# video_tts_speed_match 工具

## 触发条件

- 仅对 `clip_label == 2` 的无人分镜调用。
- 仅当该无人分镜有对应口播文案和 TTS 音频时调用。

## 入参

- `videoUrls`: 无人分镜视频，优先 `erased_video_url`，不可用回退 `video_url`。
- `audioUrls`: 对应 TTS 音频。
- `sceneIndexs`: 与以上数组一一对应。

## 跳过规则

- 无人分镜没有文案或没有 TTS 音频时，不调用本工具，直接用原视频参与最终拼接。
- 有人分镜严禁调用本工具，除非 `lip_sync` 内部降级。

## 异步结果

- 本工具返回 `toolType: "async"` 时，由代码层自动进入中断等待，不要主动调用中断工具。
