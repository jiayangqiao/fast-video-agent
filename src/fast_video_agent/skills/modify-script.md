---
name: modify-script
description: modify_script 工具使用规则 - 按分镜时长和修改建议改写口播文案
tags: [tool, script, copywriting, async, orchestrator]
version: 1.0.0
layer: domain
applicable_agents: [Orchestrator]
---

# modify_script 工具

## 触发条件

- 仅当 `script_strategy.script_modify_flag == true` 时调用。
- `script_modify_flag == false` 时跳过，`scripts` 直接复用各分镜 `transcription.text`；若分镜已合并，则复用 `merged_transcription_text`。

## 入参

- `clips`: 当前有效 scenes 列表。若已执行数字人分镜合并，必须传入合并后的 scenes，不得传入被合并旧分镜。
- `scriptStrategy`: `production_strategy.script_strategy` 原对象。
- `retryTimes`: **必传**。首次调用必须传 `0`；如果上一次本工具调用失败、需要重试，必须把上一次的值自增 1 再传入。
  - `retryTimes == 0`：使用默认 LLM（SCRIPT_LLM_MODEL_ID）。
  - `retryTimes >= 1`：自动切换到 **qwen-plus 兜底模型**（`ep-v0zqn5-1773644151773356624`），用于规避默认模型偶发不稳定。
  - agent-loop 仍保留 3 次连续失败硬上限：失败第 1 次重试时传 1（即触发兜底），如果兜底再失败则传 2，第 3 次失败任务将被判 FAILED。

## 文案规则

- 每条文案必须和对应 `scene_index` 一一对应。
- 字数按 3-4 字/秒匹配 `duration` 或 `merged_duration`。
- 有合并分镜时，每个合并分镜只能生成一条覆盖完整合并时长的整段文案。
- 无人分镜没有口播内容时可保留空文案，后续跳过 TTS、字幕和速度匹配。

## 禁止事项

- 不得为合并分镜内部旧分镜分别生成多条文案。
- 不得改写 `script_modify_flag == false` 的原文案。
- 不得打乱 `scene_index` 顺序。

## 异步结果

- 本工具返回 `toolType: "async"` 时，由代码层自动进入中断等待，不要主动调用中断工具。
