---
name: lip-sync
description: lip_sync 工具使用规则 - 有人分镜口型同步
tags: [tool, lip-sync, video, async, orchestrator]
version: 1.0.0
layer: domain
applicable_agents: [Orchestrator]
---

# lip_sync 工具

## 触发条件

- 只要当前有效分镜中存在 `clip_label == 1` 的有人分镜就必须调用。
- 调用与 `tts_modify_flag` / `script_modify_flag` 取值无关：无论其为 true 还是 false，调用 lip_sync 前都必须已对相关有人分镜执行 `gen_tts`，音频只能是 agent 自身合成的 TTS，永不使用原始输入视频的音频。

## 入参

- `videoUrls`: 有人分镜视频列表。
  - `person_modify_flag == true`: 使用 `image_2_video` 输出的视频。
  - `person_modify_flag == false`: 使用 `erased_video_url`，不可用时回退 `video_url`。
  - 已合并数字人分镜时，使用 `merged_erased_video_url`。
- `ttsUrls`: 与 `videoUrls` 一一对应。
  - 必须且只能使用 `gen_tts` 输出的音频。
  - 严禁使用分镜原始 `audio_url`（原始输入视频自带的音频）。若尚未合成，须先调用 `gen_tts` 生成后再调用本工具。
- `sceneIndexs`: 与以上数组一一对应。

## 重试策略

- 仅走 HeyGen 主链路，不再有 kling / video_tts_speed_match 降级。
- 工具返回 `status: "failed"` 时按一般工具调用规则处理：同一批最多重试 3 次，仍失败则报错终止任务。
- 不再接受 `retryTimes` 入参，传也无效。

## 禁止事项

- 不得对无人分镜调用。
- 合并分镜必须作为一个整体调用，不得拆回旧分镜。
- 严禁将原始输入视频的 `audio_url`（或任何非 `gen_tts` 合成的音频）作为 `ttsUrls` 传入；`ttsUrls` 只能来自 `gen_tts` 输出。

## 异步结果

- 本工具返回 `toolType: "async"` 时，由代码层自动进入中断等待，不要主动调用中断工具。
