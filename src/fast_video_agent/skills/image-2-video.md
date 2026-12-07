---
name: image-2-video
description: image_2_video 工具使用规则 - 基于首尾帧生成数字人分镜视频
tags: [tool, video, digital-human, async, orchestrator]
version: 1.0.0
layer: domain
applicable_agents: [Orchestrator]
---

# image_2_video 工具

## 触发条件

- 仅当 `person_strategy.person_modify_flag == true` 且存在有人分镜时调用。
- `person_modify_flag == false` 时严禁调用。

## 入参

- `startImageUrls`: 每个有人分镜的新首帧图，必须来自逐分镜 `image_2_image` 输出。
- `endImageUrls`: 与 `startImageUrls` 一一对应；下一分镜是数字人时使用下一数字人分镜首帧，否则置空字符串。
- `durations`: 与分镜一一对应，使用分镜期望时长的整数秒。

## 禁止事项

- 不得使用 `digital_human_ref_image` 作为首帧。
- 不得传入原始 `video_url` 或 `erased_video_url`。
- 不得遗漏任何有人分镜。

## 异步结果

- 本工具返回 `toolType: "async"` 时，由代码层自动进入中断等待，不要主动调用中断工具。
