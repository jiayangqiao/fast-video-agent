---
name: concat-videos
description: concat_videos 工具使用规则 - 按 scene_index 拼接分镜视频
tags: [tool, concat, video, async, orchestrator]
version: 1.0.0
layer: domain
applicable_agents: [Orchestrator]
---

# concat_videos 工具

## 触发场景

- 最终拼接：所有有效分镜处理完成后调用一次。
- 可选预处理：当 `person_modify_flag == false` 且需要修改 TTS 或文案时，可用于合并相邻有人分镜的视频。

## 入参

- `videoUrls`: 按当前有效分镜的 `scene_index` 升序排列。

## 规则

- 最终拼接时必须包含所有应该进入成片的分镜。
- 无字幕无人分镜可直接使用原视频 URL 进入拼接。
- 合并预处理只允许在 `person_modify_flag == false` 时发生；`person_modify_flag == true` 时严禁产生任何 `merged_*` 分镜。

## 异步结果

- 本工具返回 `toolType: "async"` 时，由代码层自动进入中断等待，不要主动调用中断工具。
