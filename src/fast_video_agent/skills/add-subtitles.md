---
name: add-subtitles
description: add_subtitles 工具使用规则 - 将字幕烧录到对应分镜视频
tags: [tool, subtitle, video, async, orchestrator]
version: 1.0.0
layer: domain
applicable_agents: [Orchestrator]
---

# add_subtitles 工具

## 触发条件

- 对所有有字幕文件和字幕文本的分镜调用。
- 无人分镜没有口播文案时跳过字幕叠加，直接使用该分镜视频进入拼接。

## 入参

- `videoUrls`: 当前有效分镜的视频 URL。
- `subTitleUrls`: 与 `videoUrls` 一一对应的字幕文件 URL。
- `scripts`: 与分镜一一对应的字幕文本。
- `sceneIndexs`: 与以上数组一一对应。
- `bboxUrls`: 与 `videoUrls` 一一对应的 bbox JSON URL（取自 `scenes[i].bbox_url`）。

## 文本来源

- `script_modify_flag == true`: 使用 `gen_script` 输出的对应文本。
- `script_modify_flag == false`: 使用 `scenes[i].transcription.text`。
- 合并分镜使用整段合并文案或 `merged_transcription_text`。

## 禁止事项

- 不得将新文案错配到其它 `scene_index`。
- 不得传入空字幕文本。
- 不得为没有字幕的无人分镜构造伪字幕。

## 异步结果

- 本工具返回 `toolType: "async"` 时，由代码层自动进入中断等待，不要主动调用中断工具。
