---
name: gen-script
description: gen_script 工具使用规则 - 按分镜时长和修改建议生成口播文案
tags: [tool, script, copywriting, orchestrator]
version: 1.0.0
layer: domain
applicable_agents: [Orchestrator]
---

# gen_script 工具

## 触发条件

- 仅当 `script_strategy.script_modify_flag == true` 时调用。
- `script_modify_flag == false` 时跳过，`scripts` 直接复用各分镜 `transcription.text`；若分镜已合并，则复用 `merged_transcription_text`。
- **例外（动态结构编排场景，最高优先级）**：当 Orchestrator 走的是由 `structure_suggestion` 驱动的动态结构分镜重组编排时，上述"flag=false 复用 `transcription.text`"的规则**整体失效**——该场景是对原视频的重组与主题重构，**所有分镜（含混剪）文案都必须重新生成，禁止复用原 `transcription.text`**，无论 `script_modify_flag` 取值如何。此场景应使用 `gen_scripts` 一次性为全部分镜批量生成文案。

## 入参

- `clips`: 当前有效 scenes 列表。若已执行数字人分镜合并，必须传入合并后的 scenes，不得传入被合并旧分镜。
- `scriptStrategy`: `production_strategy.script_strategy` 原对象。

## 文案规则

- 每条文案必须和对应 `scene_index` 一一对应。
- 字数按 5 字/秒匹配 `duration` 或 `merged_duration`。
- 有合并分镜时，每个合并分镜只能生成一条覆盖完整合并时长的整段文案。
- 无人分镜没有口播内容时可保留空文案，后续跳过 TTS、字幕和速度匹配。

## 禁止事项

- 不得为合并分镜内部旧分镜分别生成多条文案。
- 不得改写 `script_modify_flag == false` 的原文案（**动态结构编排场景除外**：该场景下所有分镜文案必须重写，见「触发条件」例外）。
- 不得打乱 `scene_index` 顺序。
