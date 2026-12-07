---
name: gen-title-sticker
description: gen_title_sticker 工具使用规则 - 基于随机模版生成标题贴纸图片（标题提炼自广告核心卖点）
tags: [tool, sticker, title, image, design_ai, async, orchestrator]
version: 1.0.0
layer: domain
applicable_agents: [Orchestrator]
---

# gen_title_sticker 工具

## 触发条件

- 需要给分镜视频叠加标题贴纸时调用，产出贴纸图片后立即调用 `add_image_to_video` 贴到目标分镜视频上。
- 适用分镜范围：`digital_human` 数字人分镜（默认叠加）；以及 `poster` 大字报分镜——**仅当 `production_strategy.sticker_suggestion` 为非空字符串时**才对 poster 叠加，且必须在 poster 完成 `alter_video_rate` 转码之后进行。`montage` 混剪分镜在任何情况下都不叠加标题贴纸。
- 每个需要贴纸的分镜各调用一次；不同分镜（多个数字人分镜、或数字人 + poster）分别独立调用，不要用一次调用覆盖多个分镜。

## 入参

- `title`：字符串，贴纸标题，必填。取值优先级如下：
  - **最高优先级**：当 `production_strategy.sticker_suggestion` 非空（去除首尾空白后不为空字符串）时，`title` 必须**直接取 `production_strategy.sticker_suggestion` 的原文值**，不得改写、删减或重新提炼，此时**不受 6~8 字限制**（如 `"加盟有风险 投资需谨慎"` 应原样传入）。
  - **兜底**：仅当 `production_strategy.sticker_suggestion` 为空或缺失时，才自行提炼标题——**6~8 个字**，精准体现广告核心卖点（如价格/折扣/福利/身份利益点），提炼自分镜文案或 `personalized_creatives.extra_info`。

## 相关输入字段（ProductionStrategy）

除 `title` 入参外，本工具在提炼/校验标题时可参考 `production_strategy` 中的以下字段：

- `sticker_suggestion`：字符串数组（可选），运营指定的贴纸建议，非空时其内容优先作为 `title`（见「入参」）。
- `first_industry_name`：字符串（**非必传**），一级行业名称。可用于兜底提炼标题时作为行业背景参考，帮助卖点表述贴合行业语境。
- `second_industry_name`：字符串（**非必传**），二级行业名称。用途同上，粒度更细。

说明：`first_industry_name` / `second_industry_name` 仅作行业背景参考，**不得**直接作为标题原文写入 `title`，也不得当作人群画像/投放策略术语出现在贴纸文字中。

## 内部逻辑（调用方无需自行处理）

- 工具会从 `src/fast_video_agent/data/title_templates.json` 中**随机**选择一个模版。
- 标题固定填入模版的标题文字位（`design_ai_template_items` 第 0 个元素的 `item_value`）：
  - `item_value` 为字符串 → 直接整体替换；
  - `item_value` 为对象（expression 形态）→ 仅替换其 `payload` 字段。
- 模版其余文字位（如副标题位）保持模版默认值，调用方无需关心。
- 网关 namespace=`design_ai_v1`，serviceKey=`generate_resource`。

## 输出

- 异步任务，最终产物为标题贴纸图片 URL（`title_sticker_image_url`）。
- 该 URL 必须传递给下一步 `add_image_to_video` 作为 `sticker_url`。

## 禁止事项

- 不得传入空 `title`。当 `production_strategy.sticker_suggestion` 非空时，禁止改写或用自行提炼的标题替换它；仅在该字段为空的兜底场景，才要求标题贴合 6~8 字。
- 不得自行猜测/伪造 `template_id` 或模版字段；模版选择与填充由工具内部完成。
- 不得为**同一个分镜**重复调用本工具生成多张标题贴纸；但不同分镜（多个数字人分镜或数字人 + poster）应各自独立调用一次，这是允许且必要的。

## 异步结果

- 本工具返回 `toolType: "async"` 时，由代码层自动进入中断等待，不要主动调用中断工具。
