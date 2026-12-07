---
name: gen-subtitles
description: gen_subtitles 工具使用规则 - 根据 TTS 音频生成字幕文件
tags: [tool, subtitle, audio, async, orchestrator]
version: 1.0.0
layer: domain
applicable_agents: [Orchestrator]
---

# gen_subtitles 工具

## 触发条件

- 对所有有口播音频的分镜调用。
- 无人分镜没有对应口播文案或音频时跳过，后续也跳过字幕叠加。

## 入参

- `audioUrls`: 当前有效分镜的音频 URL 列表；必须是音频链接。
- `sceneIndexs`: 与 `audioUrls` 一一对应。

## 对齐规则

- 顺序必须与后续 `add_subtitles` 的 `videoUrls`、`subTitleUrls`、`scripts` 一致。
- 合并分镜只生成一条覆盖完整合并时长的字幕，不得为旧分镜拆分生成。

## 异步结果

- 本工具返回 `toolType: "async"` 时，由代码层自动进入中断等待，不要主动调用中断工具。
