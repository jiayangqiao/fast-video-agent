---
name: select-tts
description: select_tts 工具使用规则 - 根据视频内容、TTS 修改建议和已选数字人形象选择音色
tags: [tool, tts, voice, orchestrator]
version: 1.0.0
layer: domain
applicable_agents: [Orchestrator]
---

# select_tts 工具

## 触发条件

- 仅当 `tts_strategy.tts_modify_flag == true` 或 `script_strategy.script_modify_flag == true` 时调用。
- 两个 flag 均为 false 时跳过本工具，后续 TTS 音频复用原分镜 `audio_url`。

## 入参

- `videoInfo`: 视频解析摘要，至少包含 scenes、原始文案、画面理解和整体风格信息。
- `ttsStrategy`: 音色选择策略对象（字典类型）。取值必须为 `production_strategy.tts_strategy` 原字典，并在其中**新增一个 `description` 键**，键值为 `select_digital_human` 工具执行结果中 `digital_human.description` 字段的值。严禁只传 `production_strategy.tts_strategy` 原字典而不带 `description` 键。

## ttsStrategy 取值逻辑（务必按此构造，避免 description 缺失）

`ttsStrategy` 是一个字典，必须按以下步骤构造：

1. 取 `production_strategy.tts_strategy` 原字典（含 `tts_modify_flag`、`tts_suggestion` 等字段），作为 `ttsStrategy` 的基础。
2. 从 `select_digital_human` 工具的**真实执行结果**中读取 `digital_human.description` 字段值（该工具返回结构为 `{ "digital_human": { "10s_url": ..., "5s_url": ..., "description": ... }, "message": ... }`）。
3. 在第 1 步的字典上**新增/覆盖一个 `description` 键**，其值为第 2 步读到的 `digital_human.description`。

构造后的 `ttsStrategy` 字典形如：

```json
{
  "tts_modify_flag": true,
  "tts_suggestion": "……（原文，性别/语言/情绪基调为硬约束）",
  "description": "……（来自 select_digital_human 的 digital_human.description 原文）"
}
```

强制校验（调用前自检）：

1. **`description` 键必须存在且非空**：其值必须来自 `select_digital_human` 的真实产物，禁止留空、禁止伪造、禁止用其它文本替代。若尚未执行 `select_digital_human` 或其结果中 `description` 为空，必须先重新获取，不得跳过。
2. **`tts_suggestion` 保留原文**：性别、语言、情绪基调仍为硬约束。
3. `description` 仅用于补充数字人的年龄气质、职业/身份感、地域感、表达风格等形象特征，使音色气质与数字人形象匹配（如"资深中产/精致妈妈"搭配沉稳/温婉音色，"Z世代"搭配年轻活泼音色）；当 `description` 与 `tts_suggestion` 冲突时，性别以 `tts_suggestion` 字面性别为准，`description` 不得推翻性别。

> `videoInfo` 作为辅助依据：视频整体情绪、题材风格作为兜底参考。

## 输出使用

- 返回的 `tts` 是后续 `gen_tts.ttsKey` 的唯一合法来源。
- 不得自行编造音色 key，不得从用户描述中猜测音色 key。

## 失败处理

- 若返回缺少 `tts` 或无法解析，重新调用本工具。
- 若用户没有明确音色偏好，仍由工具按视频情绪、人物气质以及 `digital_human.description` 中的数字人形象特征选择默认音色。
