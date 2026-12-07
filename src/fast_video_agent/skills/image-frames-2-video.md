---
name: image-frames-2-video
description: image_frames_2_video 工具使用规则 - 将一张静态图片按指定时长与分辨率扩展为视频片段
tags: [tool, image-to-video, video_clip, async, orchestrator]
version: 1.0.0
layer: domain
applicable_agents: [Orchestrator]
---

# image_frames_2_video 工具

## 触发条件

- 大字报兜底链路：在 `gen_big_character_poster` 产出 `poster_image_url` 后立即调用，将海报转为分镜 2 的视频素材。
- 也可用于将其它静态图片（如分镜首帧）扩展为指定时长的视频片段。
- 与 `gen_big_character_poster` 配套使用时，一次任务最多调用 1 次。

## 入参

- `image_url`：需要转为视频的图片 URL，必填；大字报兜底链路下取上一步 `poster_image_url`。
- `duration`：生成视频的播放时长，单位**秒**，必须为正数；应**与对应 TTS 音频时长一致或略长**，避免视频短于音频被截断。
- `video_width`：视频宽度（像素），必须与同任务的数字人分镜分辨率一致，保证拼接时画面尺寸统一。
- `video_height`：视频高度（像素），同上。

## 内部逻辑

- `concat_type='image_frames_2_video'`，网关 namespace=`video_clip_v1`，serviceKey=`clip`。
- 工具内部生成形如 `image_frames_to_video_${sessionId}_${timestamp}.mp4` 的 `output_key`，调用方无需关心。

## 输出

- 异步任务，最终产物为视频 URL（`poster_video_url`）。
- 该 URL 必须作为 `video_tts_speed_match` 的视频输入，与分镜 2 的 TTS 音频做速度匹配。

## 禁止事项

- 不得用于数字人分镜（分镜 1 / 分镜 3）；数字人分镜必须使用 `lip_sync`。
- 不得传入空 `image_url`、非正数 `duration`，或与数字人分镜分辨率不一致的 `video_width / video_height`。
- 不得伪造产出 URL；必须等待异步任务真实完成后再使用。

## 异步结果

- 本工具返回 `toolType: "async"` 时，由代码层自动进入中断等待，不要主动调用中断工具。
