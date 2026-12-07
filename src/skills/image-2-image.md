---
name: image-2-image
description: image_2_image 工具使用规则 - 生成统一数字人形象或逐分镜首帧图
tags: [tool, image, digital-human, async, orchestrator]
version: 1.0.0
layer: domain
applicable_agents: [Orchestrator]
---

# image_2_image 工具

## 触发条件

- 仅当存在 `clip_label == 1` 的有人分镜且 `person_strategy.person_modify_flag == true` 时调用。
- `person_modify_flag == false` 或不存在有人分镜时跳过。

## 两类用途

1. 统一数字人形象图：
   - 全流程只调用一次。
   - `description` 必须包含 `person_suggestion`，并固定透明背景、正面站立、无特殊动作。
   - 输出记为 `digital_human_ref_image`。

2. 逐分镜新首帧图：
   - 对每个有人分镜按 `scene_index` 升序单独调用一次。
   - `referenceImageUrls[0]` 必须是 `digital_human_ref_image`。
   - `referenceImageUrls[1]` 必须是当前分镜 `first_frame_url`。
   - `description` 必须要求只替换人物外观，背景、构图、光影、姿态、尺寸比例与原始首帧保持一致。

## 禁止事项

- 不得批量处理多个有人分镜。
- 不得颠倒两张参考图顺序。
- 不得直接把 `digital_human_ref_image` 传给 `image_2_video` 或 `lip_sync` 替代分镜首帧。

## 异步结果

- 本工具返回 `toolType: "async"` 时，由代码层自动进入中断等待，不要主动调用中断工具。
