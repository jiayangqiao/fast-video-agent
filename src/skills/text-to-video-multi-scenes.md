---
name: text-to-video-multi-scenes
description: text_to_video_multi_scenes 工具使用规则 - 使用多分镜 prompt 生成 10 秒开场视频
tags: [tool, text-to-video, opening, multi-scenes, async, orchestrator]
version: 1.0.0
layer: domain
applicable_agents: [Orchestrator]
---

# text_to_video_multi_scenes 工具

## 触发条件

- 用于添加 10 秒开场或其它需要一次生成多镜头短视频的场景。
- 常规原视频重剪、数字人替换、图生视频分镜不要使用本工具。

## 入参

- `multi_prompt`: 分镜设计数组，不能为空。
- 每项必须包含：
  - `index`: 分镜序号，按 1、2、3 递增。
  - `prompt`: 该分镜画面描述，包含主体、动作、场景、镜头和风格。
  - `duration`: 字符串秒数，单段小于 15 秒。

## 顺序规则

- `multi_prompt` 顺序就是生成视频的镜头顺序。
- 若用于 10 秒开场，总时长应接近 10 秒，并与后续字幕/口播文案长度匹配。

## 禁止事项

- 不得传空 prompt 或只有抽象情绪的 prompt。
- 不得把原视频分镜 URL 传入本工具。
- 不得在同一次任务中同时生成开场和主体分镜。

## 异步结果

- 本工具返回 `toolType: "async"` 时，由代码层自动进入中断等待，不要主动调用中断工具。
