---
name: add-background-music
description: add_background_music 工具使用规则 - 为完整成片添加背景音乐
tags: [tool, bgm, video, async, orchestrator]
version: 1.0.0
layer: domain
applicable_agents: [Orchestrator]
---

# add_background_music 工具

## 触发条件

- `concat_videos` 输出完整视频后调用。
- 这是最终输出前的最后一个合成工具。

## 入参

- `videoUrl`: 完整拼接视频 URL，必须来自最终 `concat_videos`。
- `bgmUrl`: 必须来自 `select_background_music` 的 `background_music`。

## 输出使用

- 工具完成后的 URL 是最终成片 URL。
- 最终回答只能输出这个 URL 字符串，不输出 JSON、解释或 Markdown。

## 异步结果

- 本工具返回 `toolType: "async"` 时，由代码层自动进入中断等待，不要主动调用中断工具。
