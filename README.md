# fast-video-agent

一套面向视频生成和模块化 AI 应用的 Python 开发框架。业务目录、Agent/Tool/Skill 的扩展边界来自 `magic-video-agent`，应用生命周期与 Think、Query、Reply、Evaluate 的开发方式参考 TelSale README，底层使用显式 `asyncio`、FastAPI、Pydantic 2、SQLAlchemy 2 和 SQLite。

默认 **demo 模式不需要模型凭据、Redis、MySQL 或内网连接**。演示任务经过真正的持久化、异步提交、休眠、轮询、恢复和 SSE 推送；媒体结果使用 `demo://`，不会产生可播放视频。real 模式通过配置的模型与 AIGC Gateway 执行真实任务，不会因配置缺失回退演示。

## 安装与启动

需要 Python 3.11 或更高版本，推荐使用 uv。

```bash
cd fast-video-agent
uv sync --frozen
uv run fast-video-agent
```

默认地址为 `http://127.0.0.1:8015`，接口文档在 `/docs`，健康检查在 `/health`。也可以运行 `uv run python main.py`。首次启动会在 `.runtime/` 创建 SQLite 数据库与 JSONL 请求日志。不要同时启动多个消费进程；数据库租约会拒绝第二个主动 worker。

使用 pip 的开发安装方式：

```bash
python -m venv .venv
source .venv/bin/activate
pip install -e .
fast-video-agent
```

安装需要网络获取依赖；安装完成后默认演示不访问外网。

## 两个完整示例

通用模块示例展示 Think/Query 并发、Store、Reply 和 Evaluate：

```bash
uv run python examples/lifecycle.py
curl -sS http://127.0.0.1:8015/examples/lifecycle \
  -H 'Content-Type: application/json' \
  -d '{"message":"产品 视频"}'
```

视频任务示例需要先启动服务，脚本会提交任务并读取 SSE，直到任务完成：

```bash
uv run python examples/video_task.py
```

也可以直接提交：

```bash
curl -sS http://127.0.0.1:8015/magic-video-agent/video-tasks/submit \
  -H 'Content-Type: application/json' \
  -d '{"videoUrl":"demo://input.mp4","productionStrategy":{},"videoResult":{"scenes":[]}}'
```

返回 HTTP 202，包含 `taskId`、`sessionId` 和 `status`。用返回的 ID 查询或订阅：

```bash
curl -sS http://127.0.0.1:8015/magic-video-agent/video-tasks/1
curl -N http://127.0.0.1:8015/magic-video-agent/sessions/SESSION_ID/events
# 断线重连时传上次收到的 SSE id
curl -N http://127.0.0.1:8015/magic-video-agent/sessions/SESSION_ID/events \
  -H 'Last-Event-ID: 12'
```

示例任务依次进行文案/音色/背景音乐选择、TTS、大字报、图片成视频、音画匹配、字幕及背景音乐合成，最终返回明确标识的模拟 URL。修改演示输入不会让模拟模型具备真实智能；要使用模型规划，请配置 real 模式。

## 目录与扩展边界

```text
fast-video-agent/
├── pyproject.toml / uv.lock       依赖、命令入口、打包配置
├── main.py / Dockerfile         运行与容器入口
├── examples/                    可运行示例和批量用例
├── docs/                        开发、接口与迁移说明
├── tests/                       单元、契约和集成测试
└── src/                         Python 包与源码入口
    ├── application.py           FastAPI 装配
    ├── run_agent.py             AgentService 门面
    ├── agents/                  V1/V2/V3 和演示模型
    ├── tools/                   20 个视频业务工具
    ├── skills/                  工具说明与复核提示
    ├── prompts/                 原业务 Prompt 及展开后的编排 Prompt
    ├── data/                    素材目录与模板
    ├── assets/                  资源约定
    ├── constants/ / utils/      业务常量和辅助工具
    ├── controllers/             HTTP/SSE 传输辅助
    ├── digital_human/           独立数字人流程扩展边界说明
    └── base/                   通用框架
        ├── app.py / store.py / module.py
        ├── think.py / query.py / reply.py / evaluate.py
        ├── private.py / http.py / http_backend.py / front.py / log.py
        ├── agent.py / tool_sync.py / tool_async.py
        ├── entities/            数据库实体
        ├── types/               类型与协议
        ├── services/            持久化、租约、Checkpoint、调度、模型与媒体适配
        └── constants/ / controllers/
```

源码直接放在 `src/`，业务扩展主要修改 `src/agents/`、`src/tools/`、`src/skills/`、`src/prompts/`、`src/data/`；`src/base/` 是框架实现。Python 导入使用 `src.*`，分发包和命令名称为 `fast-video-agent`，不依赖两个参考项目的源码或环境。

## TelSale 模块开发能力

生命周期：

```text
request_preprocess
  → load_store → update_original_chat_stage
  → gen_think_and_query_inputs → Think + Query
  → update_store → update_chat_stage
  → gen_reply_inputs → Reply
  → gen_evaluate_inputs → Evaluate
  → process_inference_results
```

应用继承 `ChatApplication`，在 `initialize()` 注册模块。每次推理创建独立 Store，通过 ContextVar 隔离请求；应用实例不持有可串扰的请求级状态。支持模块级模型覆盖、阶段白名单/黑名单、同轮并发、多轮串行、同步或异步 hook。

```python
from src.base.app import ChatApplication
from src.base.reply import ReplyModule

class MyApplication(ChatApplication):
    def initialize(self):
        self.add_reply_module(ReplyModule(prompt="为 {product} 写一条简短文案"), "draft")

app = MyApplication()
# 在异步函数内：
# result = await app.inference("request-1", {"product": "咖啡"})
# await app.shutdown()
```

完整 API、模块开发、私有模型、图片提示词、HTTP/延迟接口、Gradio 和迁移示例见 [模块开发指南](docs/modules.md)。本地 Query 是关键词检索；向量数据库通过 `retriever` 注入，不伪装为已接入的知识服务。

## 视频 Agent 与工具

保留 V1、V2、V3 编排版本，默认 V2。会话首次选定版本后持久化；配置变更只影响新会话。V3 在工具执行前进行严格 Skill 复核，并由服务端注入可信 `videoInfo`。

- 文案与选材：`gen_scripts`、`modify_script`、`select_digital_human`、`select_tts`、`select_background_music`。
- 媒体生成：`gen_tts_cosyvoice`、`gen_subtitles`、`gen_big_character_poster`、`gen_title_sticker`、`image_2_image`、`image_frames_2_video`、`image_2_video`、`text_to_video_multi_scenes`。
- 视频处理：`lip_sync`、`video_tts_speed_match`、`alter_video_rate`、`add_subtitles`、`add_image_to_video`、`add_background_music`、`concat_videos`。

每个工具提供 Pydantic 输入模型；`ToolSync.execute()` 产生同步结果，`ToolAsync.prepare()` 产生可持久化的 `PreparedOperation`，由网关统一提交。参数校验、来源检查、去重、任务登记和恢复由框架执行。完整工具路由与配置见 [工具与媒体接入](docs/tools.md)。

## 任务恢复与事件

视频任务状态为 `created → running → sleep → running → completed`，也可进入 `failed` 或 `cancelled`。会话另有 `awaiting_clarification`，资产与外部任务分别保存状态，不能相互代用。

SQLite 持久化会话、主任务、资产、外部任务、执行预约、版本化 Checkpoint、延迟任务、消费者租约和 SSE 历史。提交前先保存操作意图；唤醒时，结果消费标记和恢复后的 Checkpoint 在同一个事务提交。

- 已确认的外部任务在重启后继续查询，不重新提交。
- 网络超时、进程退出等导致提交结果不确定时，阻止自动重提并明确失败，需与供应商核对。
- 相同操作及重排批次不会再次生成已有成功素材；仅明确失败项允许有限重试。
- 取消停止框架推进，已提交的供应商任务可能继续执行；首版网关没有外部取消协议。
- 延迟任务按至少一次语义恢复，业务 handler 应自行实现幂等；媒体提交额外使用操作预约记录。
- SSE 历史有上限，过期游标返回带 `historyReset` 的会话快照，再继续实时事件。

恢复机制与迁移差异见 [运行与迁移说明](docs/migration.md)。

## HTTP 接口

| 方法 | 路径 | 用途 |
|---|---|---|
| POST | `/magic-video-agent/video-tasks/submit` | 提交视频任务，202 |
| GET | `/magic-video-agent/video-tasks/{taskId}` | 查询状态与结果 |
| POST | `/magic-video-agent/video-tasks/{taskId}/cancel` | 取消后续执行 |
| POST | `/magic-video-agent/sessions` | 创建会话，201 |
| GET | `/magic-video-agent/sessions/{sessionId}` | 会话快照 |
| POST | `/magic-video-agent/sessions/{sessionId}/messages` | 持久化追加消息，202 |
| POST | `/magic-video-agent/sessions/{sessionId}/clarify` | 提交澄清回复，202 |
| GET | `/magic-video-agent/sessions/{sessionId}/assets` | 查询资产 |
| GET | `/magic-video-agent/sessions/{sessionId}/assets/{assetId}` | 查询指定会话的资产 |
| GET | `/magic-video-agent/sessions/{sessionId}/events` | SSE 与游标补发 |
| DELETE | `/magic-video-agent/sessions/{sessionId}` | 取消会话对应任务，不删除历史 |
| GET | `/magic-video-agent/background-tasks/{taskId}` | 查询通用延迟任务 |
| POST | `/magic-video-agent/background-tasks/{taskId}/cancel` | 取消通用延迟任务 |
| POST | `/examples/lifecycle` | 通用模块演示 |
| GET | `/log` | 请求日志查询 |
| GET | `/health` | SQLite 与运行状态检查 |

配置 `FVA_SERVICE_TOKEN` 后业务 API、SSE、日志与可选 UI 需要 `x-video-agent-service-token`；健康检查和接口文档保留访问。浏览器 UI 需要由代理注入认证头，或仅在未设 token 的本地开发环境使用。

`sessionId` 可用作视频提交幂等标识；同一会话只对应一个视频任务。普通提交重试请复用同一个标识。参数错误返回 422，不存在返回 404，运行/终态冲突返回 409。发送消息的返回值是任务受理结果，流式内容从 SSE 获取。

## 配置真实模型与媒体

把 `.env.example` 复制为 `.env`，或由部署环境注入变量。优先级为：显式 Settings 参数 > 进程环境变量 > `.env` > 默认值。

```dotenv
FVA_MODE=real
FVA_MODEL_BASE_URL=https://your-model-host/v1
FVA_MODEL_NAME=your-model-name
FVA_MODEL_API_KEY=
FVA_GATEWAY_BASE_URL=https://your-media-gateway
FVA_GATEWAY_TOKEN=
```

模型使用 OpenAI 兼容的 Chat Completions 协议，支持文本增量和按 index 汇总工具调用分片。模型名称由用户配置，不内置付费模型默认值；无认证的自托管服务可留空 key。协议实现参考 [官方工具调用文档](https://developers.openai.com/api/docs/guides/function-calling)。

媒体适配器调用原服务已有的 HTTP 协议：

```text
POST /api/aigc-gateway/services/{namespace}/{serviceKey}/tasks
GET  /api/aigc-gateway/services/{namespace}/{serviceKey}/tasks/{taskId}
```

四个异步文本/选择工具继续使用网关 `async_llm_exec/invoke`，不是在本进程中伪造远端结果。认证与模型 key 只在出站请求时注入，不进入工具持久化配置。数字人口型的真实 HeyGen 路径还需要通过 Python 装配注入能产生供应商 BlobStore key 的 `ArtifactStorage`；本地文件存储不能代替该能力。

更多配置见 `.env.example` 和 `Settings`。真实模式健康检查验证本地数据库与配置，不发送计费的探测任务；`externalServices=configured_not_probed` 明确表示没有验证外部可用性。

## 批量测试与日志

用例遵循 TelSale README 的 `{名称: {description, data}}` 格式：

```bash
uv run fast-video-agent-batch examples/batch_cases.json \
  --url http://127.0.0.1:8015/examples/lifecycle \
  --prefix 视频/ --concurrency 3 --output .runtime/batch-results.json
curl -sS 'http://127.0.0.1:8015/log?text=inference&limit=20'
```

Python `run_batch()` 支持直接异步调用，也支持 HTTP、指定用例名/前缀、并发限制、超时、结果与耗时汇总。HTTP 批量执行统计请求是否成功；对视频提交的 202 结果，如需验证终态，应在自定义 `call` 中继续轮询。

日志自动记录请求 ID、模块、方法、状态、耗时；默认不记录 Prompt/输入输出正文，调试模式仍脱敏和限长。JSONL 日志在重启后可查询有限尾部；没有连接 ES，也不提供无限量日志扫描。

## 可选 Gradio 与容器

```bash
uv sync --frozen --extra gradio
FVA_GRADIO_ENABLED=true uv run --extra gradio fast-video-agent
# 访问 /ui
```

Gradio 仅用于通用模块示例，独立数字人口播页面不在首版范围内。默认安装和服务启动不导入 Gradio。

```bash
docker build -f BaseDockerfile -t fast-video-agent .
docker run --rm -p 8015:8015 -v fast-video-data:/data fast-video-agent
```

`BaseDockerfile` 参考 TelSale 的基础 Dockerfile，使用 Python 3.11、公开依赖和 `uv.lock` 安装生产依赖；不包含企业私有源、`infra-framework` 或与本项目无关的音频开发库。容器以普通用户和单 worker 运行，`/data` 用于持久化。真实模式通过运行时环境注入配置；`.env`、`.configs`、数据库、缓存与日志均排除于构建上下文。仓库中的 `Dockerfile` 仍可作为等价的 Python 3.12 构建入口。

需要把可选 Gradio 一起装入镜像时使用：

```bash
docker build -f BaseDockerfile --build-arg INSTALL_GRADIO=true -t fast-video-agent:gradio .
```

## 验证与实现边界

```bash
uv run pytest -q
uv run ruff check .
uv build
```

测试覆盖生命周期、多模态、模型流式协议、20 工具契约、HTTP 网关、SQLite 延迟任务、异步批次、未知提交、恢复与事件补发。安装包包含 skills、prompts 和静态素材，不能只凭源码目录中运行成功判断打包成功。

首版不包含企业 KESS/KConf、MySQL/Redis 部署适配、ES、独立数字人网页、Dashboard、运维队列后台、RPC 平替或历史 TypeScript Checkpoint 读取。真实模型、媒体供应商、CDN/BlobStore 尚需使用部署环境进行联调；模拟和 MockTransport 测试不代表真实视频已经生成。具体执行记录见 [验证记录](docs/validation.md)。
