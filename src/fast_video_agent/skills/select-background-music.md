---
name: select-background-music
description: select_background_music 工具使用规则 - 根据视频内容和 BGM 修改建议选择背景音乐
tags: [tool, bgm, music, orchestrator]
version: 1.0.0
layer: domain
applicable_agents: [Orchestrator]
---

# select_background_music 工具

## 触发条件

- 每次完整视频合成都必须调用，用于获得最终 `add_background_music.bgmUrl`。
- `bgm_modify_flag == false` 时也调用，由工具按原视频情绪和节奏选择默认 BGM。

## 入参

- `videoInfo`: 视频解析摘要，包含主题、情绪、节奏和分镜内容。
- `bgmStrategy`: `production_strategy.bgm_strategy` 原对象。

## 输出使用

- 返回的 `background_music` 是最终背景音乐 URL。
- 不得自行编造 BGM URL。

## 失败处理

- 若返回缺少 URL，重新调用本工具。
- 若建议与视频风格冲突，优先满足用户建议，同时保持音乐不压过口播。
