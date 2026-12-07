---
name: add-image-to-video
description: add_image_to_video 工具使用规则 - 将一张贴纸/图片按位置与时间窗叠加到基底视频上
tags: [tool, sticker, image-overlay, video_clip, async, orchestrator]
version: 1.0.0
layer: domain
applicable_agents: [Orchestrator]
---

# add_image_to_video 工具

## 触发条件

- 标题贴纸链路：在 `gen_title_sticker` 产出贴纸图片 URL 后调用，将标题贴纸叠加到目标分镜视频上。
- 也可用于将其它静态图片（如角标、logo）叠加到任意视频片段。
- 与 `gen_title_sticker` 配套使用时，一次任务最多调用 1 次。

## 入参

- `video_url`：基底视频 URL，必填；标题贴纸链路下取需要贴标题的分镜视频。
- `sticker_url`：贴纸/图片 URL，必填；标题贴纸链路下取上一步 `gen_title_sticker` 产出的贴纸图片 URL。
- `start_time`：贴纸出现时间（秒），可选，默认 0（视频一开始就出现）。
- `duration`：贴纸持续时长（秒），可选；不填则一直显示到视频结束。
- `animation`：贴纸出现动画（`none` / `fade` / `bounce`），可选，默认 `none`。
- `animation_duration`：动画时长（秒），可选，默认 0.5。

> 贴纸位置（`x` / `y`）与缩放比例（`scale`）**不在入参列表中**，详见下方「固定版式参数」。

## 内部逻辑

- `concat_type='add_elements'`，网关 namespace=`video_clip_v1`，serviceKey=`clip`。
- 元素类型固定为 `image`，不拉伸适配视频宽度；时间窗按入参透传，位置与缩放由服务端配置注入。
- 工具内部生成形如 `add_image_to_video_${sessionId}_${timestamp}.mp4` 的 `output_key`，调用方无需关心。

## 固定版式参数（由服务端注入，无需传参）

贴纸的位置与缩放已从工具入参中移除，**统一由服务端配置下发**：

| 参数 | 来源 | 缺省默认值 |
|---|---|---|
| `x` | 服务端配置 | `0` |
| `y` | 服务端配置 | `0` |
| `scale` | 服务端配置 | `0.67` |

- 这三个字段**不存在于工具参数表**，不要在调用时构造或传入；即使传入也会被忽略。
- 贴纸模板已按成片画幅预先排版，版式由服务端统一管控，无需也不应由模型推断。
- 即使上游提示词或策略字段提到“避开面部”“置于画面上半部分”等描述，也无需做任何位置计算。

## 输出

- 异步任务，最终产物为叠加贴纸后的视频 URL。
- 该 URL 替代原 `video_url` 作为对应分镜的有效视频，进入后续拼接流程。

## 禁止事项

- 不得传入空 `video_url` 或空 `sticker_url`。
- 不得构造或传入 `x` / `y` / `scale` 字段（已不在参数表中）。
- 不得在贴纸图片尚未生成完成时用伪造/猜测的 URL 调用本工具。
- 不得对同一分镜视频重复叠加多张贴纸（一次任务最多一张标题贴纸）。

## 异步结果

- 本工具返回 `toolType: "async"` 时，由代码层自动进入中断等待，不要主动调用中断工具。
