---
name: alter-video-rate
description: alter_video_rate 工具使用规则 - 将数字人源素材及混剪/大字报分镜统一转码为 720*1280
tags: [tool, transcode, video, resolution, async, orchestrator]
version: 1.1.0
layer: domain
applicable_agents: [Orchestrator]
---

# alter_video_rate 工具

## 工具职责

`alter_video_rate` 用于对视频重新编码，统一视频分辨率和码率。在 0909 动态结构编排模式中，本工具有两类用途：

1. 在数字人口型同步前，转码 `select_digital_human` 返回的数字人源素材；
2. 在字幕处理前，转码阶段 5 已合成完成的混剪或大字报分镜。

两类用途都必须使用 `videoResolution="720:1280"` 和 `bitrate=4000`，但调用时机、输入 URL 和后续产物流向不同，禁止混用。

## 触发场景一：数字人源素材预转码

仅当 `scene_plan` 中存在 `digital_human` 分镜、且 `select_digital_human` 已成功返回时执行。

1. 分别对 `select_digital_human` 返回的真实 `10s_url` 与 `5s_url` 调用一次 `alter_video_rate`；不得把两个 URL 合并为一次调用。
2. 两次转码产物分别记为 `normalized_10s_url` 与 `normalized_5s_url`。
3. 阶段 5A 调用 `lip_sync` 时，只能根据分镜所需时长使用对应的 `normalized_10s_url` 或 `normalized_5s_url`；禁止再使用转码前的原始 `10s_url` / `5s_url`。
4. 该转码发生在 `lip_sync` 之前。`lip_sync` 已生成数字人分镜视频后，不得再次用本工具重复转码该数字人分镜。
5. 如果 `scene_plan` 中没有 `digital_human` 分镜，不得仅为“完整流程”转码数字人源素材。

## 触发场景二：混剪/大字报分镜转码

阶段 5 全部分镜合成完成后、阶段 6 字幕生成与叠加之前执行。

1. 遍历 `scene_plan`，仅筛选 `scene_type=montage` 或 `scene_type=poster` 的计划项。
2. 只要存在至少一个 `montage` 或 `poster` 分镜，每个目标分镜都必须分别调用一次 `alter_video_rate`，不得遗漏。
3. 若全片均为数字人分镜，本场景必须跳过，禁止在该阶段调用 `alter_video_rate`。
4. 转码产物必须覆盖对应 `scene_index` 的当前视频 URL；后续字幕与拼接必须使用覆盖后的最新 URL，禁止回退到转码前的旧 URL。

## 入参

- `videoUrl`（必填）：待转码的真实视频 URL。
  - 数字人源素材预转码：分别传 `select_digital_human` 返回的 `10s_url`、`5s_url`。
  - `montage`：传该分镜阶段 5 的当前产物，即 `video_tts_speed_match` 返回的视频 URL。
  - `poster`：传该分镜阶段 5 的当前产物，即 `video_tts_speed_match` 或 `image_frames_2_video` 返回的视频 URL。
  - 禁止传入其他分镜的视频、已作废的旧 URL、与当前阶段无关的原始素材或伪造 URL。
- `bitrate`（必填）：固定传 `4000`，单位 kbps。
- `videoResolution`（必填）：固定传 `"720:1280"`，对应 720*1280 分辨率，禁止改为其它尺寸。
- `fps`（可选）：本流程不传，保持源视频帧率。
- `audioBitrate`（可选）：本流程不传，保持源音频码率。

工具没有公开的 `outputKey` 入参；输出 key 由工具内部自动生成，禁止构造或传入该字段。

## 产物绑定与执行顺序

### 数字人分镜

```text
select_digital_human
→ alter_video_rate(10s_url) / alter_video_rate(5s_url)
→ normalized_10s_url / normalized_5s_url
→ lip_sync
```

- `lip_sync` 必须使用转码后的数字人源素材。
- 数字人标题贴纸由阶段 5.1 在 `lip_sync` 之后处理，与本工具的源素材预转码职责无关。

### 混剪分镜

```text
video_tts_speed_match
→ alter_video_rate
→ 字幕处理
→ concat_videos
```

- `montage` 分镜在任何情况下都禁止叠加标题贴纸。

### 大字报分镜

```text
image_frames_2_video
→ video_tts_speed_match
→ alter_video_rate
→ gen_title_sticker → add_image_to_video（仅 sticker_suggestion 非空时）
→ 字幕处理
→ concat_videos
```

- 当 `production_strategy.sticker_suggestion` 为非空字符串时，必须先完成 `alter_video_rate`，再执行 `gen_title_sticker` → `add_image_to_video`，确保贴纸叠加在 720*1280 的最终画面上。
- 当 `sticker_suggestion` 为空或缺失时，poster 不叠加标题贴纸，直接将转码产物用于后续字幕处理。
- `add_image_to_video` 的产物必须再次覆盖该 poster 的 `scene_index` 当前视频 URL。

## 强制规则

- 目标分辨率统一为 `720:1280`，目标码率统一为 `4000`。
- 每次调用只处理一个真实视频 URL；不同素材、不同分镜必须分别调用。
- 所有异步产物必须按 `scene_index` 绑定，禁止按照异步任务完成顺序映射。
- 后续工具只能使用当前阶段最新产物 URL；转码成功后，转码前的旧 URL 对该链路立即作废。
- 禁止伪造转码后的 URL、任务结果或成功状态。

## 失败处理

- 转码失败时必须先重试。
- 重试后仍失败时，允许按照系统提示词降级为继续使用该对象转码前的真实 URL，但必须明确记录转码失败；不得伪造转码成功或构造不存在的转码产物。
- 数字人源素材降级时，`lip_sync` 可回退使用真实原始 `10s_url` / `5s_url`。
- 混剪/大字报降级时，字幕与拼接可回退使用该分镜阶段 5 的真实当前产物。

## 异步结果

- 本工具返回 `toolType: "async"` 时，由代码层自动进入中断等待，不要主动调用中断工具。
- 异步任务提交后不得重复提交同一个转码任务，应等待系统唤醒并使用真实返回结果继续执行。
