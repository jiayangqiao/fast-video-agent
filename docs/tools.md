# 视频工具与真实服务接入

源码直接放在 `src/`，Python 导入使用 `src.*`。`src.tools.get_tools()` 注册原项目的 20 个外部工具名。`src/tools/` 保持一工具一文件；`src/skills/`、`src/data/`、`src/assets/` 与原业务目录对应。文件名可以是 Python 风格，模型调用名称保持原值，例如 `start_end_to_video.py` 对外仍为 `image_2_video`。

`ToolSync.execute()` 返回结果；`ToolAsync.prepare()` 只生成 `PreparedOperation`，不创建供应商任务。运行时先保存操作、资产、异步任务与 Checkpoint，再调用 `MediaGateway.submit()`，后续使用原任务 ID 轮询。创建自己的工具时应遵守同样边界，避免在 `prepare()` 中执行收费生成。

## 20 个工具

表中列出必填业务参数。保留原接口的大小写、下划线和 `sceneIndexs` 拼写，不把它们自动转换为 Python 字段命名。JSON Schema 可通过各工具的 `schema()` 获取；运行时按 Pydantic 模型校验。

| 对外名称 | 必填参数 | 服务 namespace / serviceKey | 主要行为 |
|---|---|---|---|
| `select_digital_human` | `digitalHumanLabel`, `gender`, `ttsSuggestion` | 本地同步查询 | 画像、行业、性别筛选数字人；可选 `firstIndustryName`、`secondIndustryName`；性别须符合 TTS 策略原文 |
| `select_tts` | `videoInfo`, `ttsStrategy` | `async_llm_exec / invoke` | 从音色目录选择音色、指令和语速 |
| `image_2_image` | `description`, `referenceImageUrls` | `wan_qin_gemini / multimodal` | Gemini 图生图，9:16、1K |
| `gen_big_character_poster` | `title`, `contents` | `design_ai_v1 / generate_resource` | 大字海报；`contents` 恰好 5 条 |
| `alter_video_rate` | `videoUrl`, `bitrate` | `video_clip_v1 / clip` | 转码；可选 `fps`、`audioBitrate`；缺省 `videoResolution="720:1280"` |
| `video_tts_speed_match` | `videoUrls`, `audioUrls`, `sceneIndexs` | `video_clip_v1 / clip` | 按分镜匹配视频和生成语音的时长 |
| `add_image_to_video` | `video_url`, `sticker_url` | `video_clip_v1 / clip` | 叠加图片；可选 `start_time`、`duration`、`animation`、`animation_duration` |
| `modify_script` | `clips`, `scriptStrategy`, `retryTimes` | `async_llm_exec / invoke` | 按策略修改已有分镜文案 |
| `image_2_video` | `startImageUrls`, `endImageUrls`, `durations` | `wan_qin_vidu / video_generation` | Vidu 图生视频或首尾帧；无尾帧的对应项传空字符串，全部无尾帧也可传空列表 |
| `add_background_music` | `videoUrl`, `bgmUrl` | `video_clip_v1 / clip` | 完整视频混入背景音乐，保留原音轨 |
| `select_background_music` | `videoInfo`, `bgmStrategy` | `async_llm_exec / invoke` | 从背景音乐目录选择音乐 |
| `gen_subtitles` | `audioUrls`, `sceneIndexs` | `video_clip_v1 / clip` | 按分镜生成中文 SRT，`model_name=large` |
| `gen_title_sticker` | `title` | `design_ai_v1 / generate_resource` | 标题贴纸，保留设计模板表达式 |
| `gen_scripts` | `scriptsRequirements` | `async_llm_exec / invoke` | 每项包含 `charNum`、`prompt`；可选 `retryTimes`，默认 0 |
| `lip_sync` | `ttsUrls`, `videoUrls`, `sceneIndexs` | `heygen / lip_sync` | 按分镜口型同步；真实请求前必须完成素材镜像 |
| `concat_videos` | `videoUrls` | `video_clip_v1 / clip` | 严格按输入顺序拼接视频 |
| `add_subtitles` | `videoUrls`, `subTitleUrls`, `scripts`, `sceneIndexs`, `bboxUrls` | `video_clip_v1 / clip` | 逐分镜烧录字幕；缺少 bbox 时对应项为 `null` |
| `text_to_video_multi_scenes` | `multi_prompt` | `kling_v2:video / text2video-multi-scenes` | 每项为 `index`、`prompt`、字符串 `duration`；Kling V3、多镜头、有声 |
| `image_frames_2_video` | `image_url`, `duration`, `video_width`, `video_height` | `video_clip_v1 / clip` | 静态图片成片；兼容宽高参数，实际固定 720×1280 |
| `gen_tts_cosyvoice` | `clips`, `promptWav`, `referenceAudioKey`, `instructText`, `sceneIndexs`, `retryTimes`, `speed` | `tts_cosyvoice / dag`；回退 `index_tts_v2 / tts` | 逐分镜合成；可选 `mode`、`promptText`，明确失败后的第 2 次重试起走 IndexTTS |

工具支持可选 `sceneIndex` / `sceneIndexs`；表中指定必填的分镜列表必须显式传入。逐分镜一一对应的主输入列表必须非空且等长；`image_2_video` 的尾帧列表允许整体为空。媒体工具还支持 `inputAssetId`，用于同一 URL 对应多个资产时指定输入；批量场景优先通过 `sceneIndexs` 区分。

原项目保留的处理约定包括：背景音乐默认音量 0.1、视频音量 1、不按 BGM 长度截取；贴纸默认 `x=0,y=0,scale=0.67`，布局只读服务配置；字幕底边距根据 bbox 推导并限制在 0–500，无法取得 bbox 时用 260；语音语速原样透传选音结果。Python 修正了原 TTS `zero_shot` 输入未传入底层 `prompt_text` 的问题：现在必须提供 `promptText` 并实际传给供应商。

## HTTP 网关与认证

真实模式需要部署方可访问的模型服务和媒体网关。默认媒体适配器使用现有 HTTP 契约：

```text
POST {base_url}/api/aigc-gateway/services/{namespace}/{serviceKey}/tasks
GET  {base_url}/api/aigc-gateway/services/{namespace}/{serviceKey}/tasks/{taskId}
```

路由参数按单个路径段编码。`base_url` 可以以 `/api` 结尾；配置不含凭据、查询串的 HTTP(S) 地址。提交 JSON 为 `config`、`biz`、`channel`、`vendorExtras`；响应必须包含有效 `taskId`。查询响应使用 `status`、`result` 和可选 `outputUrls`；文本结果允许 JSON 字符串，媒体成功结果必须提供可用 URL。

```dotenv
FVA_MODE=real
FVA_MODEL_BASE_URL=https://model.example.com/v1
FVA_MODEL_NAME=your-model-id
FVA_MODEL_API_KEY=your-model-key
FVA_GATEWAY_BASE_URL=https://gateway.example.com
FVA_GATEWAY_TOKEN=your-gateway-token
FVA_GATEWAY_TOKEN_HEADER=Authorization
```

默认 `Authorization` 头使用 `Bearer <token>`。若原网关要求 `x-aigc-gateway-token`，设置 `FVA_GATEWAY_TOKEN_HEADER=x-aigc-gateway-token`，此时发送原始 token。此认证独立于保护本应用接口的 `FVA_SERVICE_TOKEN` / `x-video-agent-service-token`。

四个 LLM 工具仍走 `async_llm_exec/invoke`，因此真实媒体网关还需要提供该服务及其后处理契约。主编排模型可访问不代表这些工具已经接通。工具的持久化配置不包含模型 API key；HTTP 适配器只在提交前复制配置并注入 key。不要在 `tool_config`、工具业务输入或自定义 metadata 中存入密钥。

提交超时、网络断开、5xx、408、409、重定向或成功响应缺少任务 ID，都归类为结果未知，阻止自动重新生成。查询异常只继续查询原任务；轮询超时不被当作供应商明确失败。只有明确失败的任务才允许在预算内重试。

## 服务配置与资源目录

通过 `Settings(tool_config={...})`、`get_tools(tool_config={...})` 或环境变量 `FVA_TOOL_CONFIG` 的 JSON 对象设置业务参数。以下为规范键名；原有部分 camelCase 键仅为迁移兼容。

| 配置键 | 用途 |
|---|---|
| `script_model_id`, `tool_model_id` | 文案工具和选音/选乐工具分别使用的模型 ID |
| `fallback_model_id` | 文案明确失败重试时的回退模型 |
| `llm_base_url` | 异步 LLM 工具使用的模型 API 根地址 |
| `async_llm_stream_config` | 覆盖 `streamTotalTimeoutMs`、`streamIdleTimeoutMs`、`streamHardTimeoutMs`、`streamMaxChunks`、`streamMaxTextChars` |
| `bgm_volume` | 0–1 之间的背景音乐音量，默认 0.1 |
| `sticker_param` | 图片叠加的 `x`、`y`、`scale` |
| `design_ai_creator` | 设计服务创建者，默认 `fast-video-agent` |
| `blob_public_base_url` | 把字幕/bbox 等资源 key 解析成可访问 URL |
| `cdn_replacements` | 显式 URL 前缀替换映射，不隐式使用原企业 CDN |

`get_tools(data_dir=Path("/your/catalogs"))` 可替换素材目录。目录应包含 `background_music.json`、`tts_v2.json`、`dmp_digital_humans_add.json`、`sticker_templates.json`、`title_templates.json` 和对应 prompt 文本。随包目录保留原素材数据结构；其中历史链接的访问权限和有效期需要真实环境验证。本地 demo 不下载它们。

## 资产关联与 lip_sync 存储

`PreparedOperation.source_ids` 保存当前操作实际使用的会话资产 ID。运行时将其持久化为 `parent_asset_ids`。同 URL 的多个分镜只能匹配当前分镜，尚未完成的资产不能作为输入；跨会话 ID 或 ID 与 URL 不一致会被拒绝。允许用户传入此前未登记的外部素材 URL，这类输入没有会话内父资产。

`ArtifactStorage.mirror(source_url, *, key=None)` 返回 `StoredArtifact(key, url, metadata)`。`LocalArtifactStorage` 可把真实本地/HTTP 文件流式复制到指定目录，并可构造公开 URL；配置公开地址并不自动开启文件服务。它明确标记 `provider_compatible=False`，不能冒充供应商 BlobStore。

真实 `lip_sync` 要求部署方实现兼容供应商的存储适配器，返回供应商可读取的 `key`，并设置 `provider_compatible=True`。通过 `create_app(artifact_storage=your_storage)` 或 `HttpMediaGateway(..., artifact_storage=your_storage)` 注入。网关先镜像视频和 TTS，两个 key 都取得后再提交 `heygen/lip_sync`；缺少适配器、本地存储或镜像失败都会在创建供应商任务之前停止。

`DemoMediaGateway` 返回带 `simulated=True` 的 `demo://` 地址。它用于验证编排、持久化、轮询、恢复和事件流程，不包含可播放视频，也不声称调用了真实媒体服务。真实网关联调与本地验证的边界见 [迁移说明](migration.md)。
