# 模块应用开发

Fast Video Agent 将视频 Agent 运行时与通用对话应用分开。视频工具继续放在 `tools/`，Agent 继续放在 `agents/`；本文介绍 `base/` 中参考 TelSale README 重写的模块开发能力。应用可直接在 Python 中调用，也可以通过 FastAPI 或可选 Gradio 访问。

框架不导入 TelSale，不依赖企业网络、Kess、Elasticsearch 或 LangChain。默认模型 `DemoModel` 输出带有“本地演示”标识的确定性内容；真实模型通过 `OpenAICompatibleModel` 接入。

## 最小应用

```python
import asyncio

from fast_video_agent.base.app import ChatApplication
from fast_video_agent.base.http import HttpInterface
from fast_video_agent.base.reply import ReplyModule


class Application(ChatApplication):
    def initialize(self):
        self.add_reply_module(ReplyModule(prompt="请编写视频脚本：{input}"), "draft")
        self.add_http_interface(HttpInterface(), "/chat")


async def main():
    application = Application()
    try:
        print(await application.inference("request-1", {"input": "介绍一杯咖啡"}))
    finally:
        await application.shutdown()


asyncio.run(main())
```

直接启动 HTTP 服务时使用 `Application().run(port=8000)`，或把 `Application().create_app()` 返回的 FastAPI 对象交给 ASGI 服务器。创建 FastAPI 对象不会运行网络请求；其 lifespan 负责 `startup()`、`shutdown()`。模块注册在 `initialize()` 内完成；重复调用 `startup()` 不重复注册模块。测试中直接使用 `httpx.ASGITransport` 时需要显式调用 `startup()`，因为该 transport 不自动运行 lifespan。

完整的离线演示位于 `examples/lifecycle.py`：

```shell
uv run python examples/lifecycle.py
```

## 生命周期与 Store

一次推理依次执行以下步骤：

1. 创建 `set_store_class()` 指定的 Store，执行 `load_store()`。
2. `update_original_chat_stage()` 选择原始阶段。
3. `gen_think_and_query_inputs()` 返回要运行的 Think/Query 模块及输入，同一轮并发执行。
4. `update_store()` 根据思考、检索结果更新 Store。
5. `update_chat_stage()` 选择 Reply 模块。
6. `gen_reply_inputs()` 准备输入，执行 Reply。
7. `gen_evaluate_inputs()` 准备输入，执行 Evaluate。
8. `process_inference_results()` 生成最终业务结果。

`inference(request_id, request_inputs)` 是异步入口。HTTP 和 Gradio 先调用 `dispatch()`，由 `request_preprocess(request_id, request_inputs)` 返回实际的处理方法，默认返回 `self.inference`。需要自定义分流时返回另一个接受这些参数的同步或异步 callable。

所有生命周期 hooks 都允许同步或异步实现。框架只传递 hook 签名明确接收的参数；若 hook 接受 `**kwargs`，则传递全部上下文。可用参数如下：

| Hook | 主要输入 | 返回值 |
| --- | --- | --- |
| `set_store_class` | `request_id` | `Store` 子类 |
| `load_store` | `request_id, store, inference_inputs` | Store 实例 |
| `update_original_chat_stage` | `inference_inputs, store` | 阶段名 |
| `gen_think_and_query_inputs` | `store, inference_inputs, think_results, query_results, current_round_index` | 模块输入字典，或轮次字典列表 |
| `update_store` | `store, think_results, query_results, original_chat_stage, inference_inputs` | Store 实例 |
| `update_chat_stage` | 同上 | 阶段名 |
| `gen_reply_inputs` | `store, current_chat_stage, think_results, query_results, inference_inputs` | Reply 输入字典，或直接回复值 |
| `gen_evaluate_inputs` | `reply_results` 及上下文 | Evaluate 输入字典，或直接评估值 |
| `process_inference_results` | `reply_results, evaluate_results, store` 及上下文 | 任意业务结果 |

除了 `set_store_class`，上下文 hooks 均可接收 `request_id`、`original_chat_stage`、`current_chat_stage`、`store`、`inference_inputs`、`think_results`、`query_results`、`reply_results` 和 `evaluate_results`。

```python
from fast_video_agent.base.store import Store


class VideoStore(Store):
    def __init__(self):
        self.script = ""
        self.assets = []


# 在 Application 中覆盖：
def set_store_class(self):
    return VideoStore

def update_store(self, store, think_results):
    store.script = think_results["script"]
    return store
```

每次请求新建 Store，`InferenceContext` 通过 `ContextVar` 隔离。`self.store` 和 `self.current_stage` 仅引用当前请求，不把请求状态写入应用单例。`Store.to_dict()` 与 `Store.from_dict()` 做深复制；需要保存到数据库时应自行选择可 JSON 序列化的业务字段。生命周期 Store 不自动持久化，多轮会话或视频任务的持久化由运行时 checkpoint 管理。

## 模块注册、模型和检索

| 模块 | 注册 | 执行 |
| --- | --- | --- |
| Think | `add_think_module(module, module_name, white_list=None, black_list=None)` | `await module.async_think(request_id, **inputs)` |
| Query | `add_query_module(module, module_name, variable_name="query_content", query_field="text", top_k=5, result_fields=None, min_score=None, white_list=None, black_list=None)` | `await module.async_query(request_id, query_content, ...)` |
| Reply | `add_reply_module(module, module_name, is_initial_stage=False)` | `await module.async_reply(request_id, **inputs)` |
| Evaluate | `add_evaluate_module(module, module_name, white_list=None, black_list=None)` | `await module.async_evaluate(request_id, **inputs)` |

模块名称全局唯一。首个 Reply 默认是初始阶段，也可显式设置 `is_initial_stage=True`。白名单与黑名单不能同时配置；Think/Query 按原始阶段过滤，Evaluate 按回复阶段过滤。空白名单表示从不运行。未知模块名会立即报错。

应用层也可以独立调用 `await app.think(...)`、`await app.query(...)`、`await app.reply(...)`、`await app.evaluate(...)`，这些方法会确保应用启动并注入默认模型。

Think、Reply、Evaluate 继承 `PromptModule`。构造参数为 `model=None, prompt=None, timeout=60, **model_options`；模块指定的 model 优先于应用默认 model。子类可实现 `initialize_prompt()` 和 `process_inference_results(request_id, inference_results, model_response)`。默认处理器返回模型文本；需要工具调用信息时使用 `model_response.tool_calls`。

`setup(model=...)` 为异步方法，应用自动调用。`think()`、`reply()`、`evaluate()` 是独立同步脚本的便捷入口；已有事件循环中请使用 `async_*`，同步入口会给出明确错误。模型超时和失败向调用方传播，取消同轮任一任务时框架清理其他任务，不用空字符串冒充成功。

```python
from fast_video_agent.base.services.model_provider import OpenAICompatibleModel

model = OpenAICompatibleModel(
    base_url="https://your-model-service.example/v1",
    api_key="read-from-environment",
    model="your-model",
)
application = Application(model=model)
```

`base_url` 可为 API 基址（包含服务要求的 `/v1` 等前缀），也可为完整 `/chat/completions` 地址。自托管无认证服务可使用空字符串 api_key，此时不发 Authorization 头。配置缺失、HTTP 错误、非法模型响应、流意外中断均会抛出明确异常，响应正文不会直接进入错误消息。

运行时的 `thinking` 是内部选项，默认不会发送给标准 Chat Completions API。服务确实支持对应扩展时，可在构造提供方时显式指定 `thinking_parameter="enable_thinking"` 等映射，或通过 `extra_body={...}` 指定服务要求的固定参数；框架不根据模型名称猜测私有参数。`temperature` 等调用参数正常传递。

提供方统一实现 `ModelProvider`：

```python
async def complete(messages: list[dict], tools: list[dict] | None = None,
                   **options) -> ModelResponse: ...

def stream(messages: list[dict], tools: list[dict] | None = None,
           **options) -> AsyncIterator[ModelResponse]: ...

async def aclose() -> None: ...
```

`ModelResponse(content="", tool_calls=[])` 中的 `ToolCall` 具有 `id, name, arguments`。流式 `content` 是增量文本；工具分片按 index 聚合，只在最终块返回完整调用。非法 arguments JSON 保留原始字符串供工具执行器纠错。`request_id` 是本地追踪参数，不会发送成远端 API 请求体字段。

私有模型可以继承 `PrivateModel` 并实现 `inference(request_id, prompt)`；同步实现在线程中调用，异步实现直接 await。若需要模型工具调用或逐 token 流式输出，覆盖 `complete/stream`。默认 PrivateModel 流式适配仅返回一个完整块，明确拒绝未实现的工具调用。

`QueryModule(records=[...])` 提供本地关键词检索，按命中词比例评分；它不是向量数据库。`retriever=` 接受同步或异步检索函数，可替换成向量检索服务。返回值经 `process_query_results()` 处理，查询参数支持字段、top_k、返回字段及最低评分。

## 多轮调度与多模态提示词

```python
def gen_think_and_query_inputs(self, store, think_results, current_round_index):
    if current_round_index == 0:
        return [
            {"plan": {"input": store.brief}, "search": {"query_content": store.brief}},
            {},
        ]
    return [
        {},
        {"refine": {"input": think_results[0]["plan"]}},
    ]
```

返回字典执行一轮；返回列表时由第一轮确定轮数，每一轮重新调用 hook，并选择列表中对应项。前轮结果通过 `think_results/query_results` 列表传入。单个模块输入也可为多个字典组成的列表，此时并发调用该模块并按输入顺序返回结果列表。

文本占位符使用 `{name}`；字面 JSON 的大括号写成 `{{` 和 `}}`。图片使用 `{photo:image}`：

```python
module = ThinkModule(prompt="描述{name}：{photo:image}", model=model)
result = await module.async_think(
    "trace",
    name="产品",
    photo={"base64": "...", "media_type": "image/jpeg"},
)
```

图片也接受 HTTP(S) URL、`data:image/...;base64,...` URL 或 bytes（bytes 默认声明 PNG）。图片转换为消息内容块，不能把任意对象隐式转成图片。缺失变量会报错。

## HTTP、延迟请求和可选前端

`HttpInterface` 的 hooks 为 `define_request_format()`、`get_request_id(req)`、`gen_request(request_id, req)`、`process_inference_results(request_id, req, inference_results)`、`execution_fail_response(request_id, error_message)`。请求模型必须继承 Pydantic `BaseModel`，POST 校验 JSON，GET 校验查询参数。默认错误响应为 HTTP 500 与请求 ID，不包含原始异常；校验失败返回 422。

```python
from pydantic import BaseModel

class Request(BaseModel):
    input: str

class Chat(HttpInterface):
    def define_request_format(self):
        return Request

# initialize() 内：
self.add_http_interface(Chat(), "/chat")
```

`HttpBackendInterface` 使用应用注入的持久化 scheduler。继承后通过 `set_request_execution_delay(req, store, scheduler)` 返回秒数，通过 `set_task_id(...)` 返回任务 ID，通过 `update_scheduler(...)` 在注册后更新调度器；`set_store_class()` 决定调度阶段 Store。实际推理 handler 在启动时注册，HTTP 请求只提交任务。同 ID 可替换仍处于 delayed 的任务；正在执行或已经结束的任务不会被覆盖。

`ChatApplication` 不拥有 scheduler 的消费循环；独立嵌入时应由宿主创建数据库、租约并运行 scheduler tick/恢复流程。视频主应用已由统一运行时负责这些资源。

```shell
uv sync --extra gradio
```

注册 `FrontInterface`：`self.add_front_interface(FrontInterface(), "chat-ui", path="/ui")`。可覆盖 `set_store_class`、`gen_request`、`update_store` 和 `process_inference_results`。前端 Store 由 Gradio session state 保存，各用户会话隔离；不安装可选依赖时，只有显式启用前端才会报安装提示。

依赖范围为 Gradio 5–6，适配器根据构造签名处理 messages 格式参数；已在 Gradio 6.33.0 验证 UI 挂载、HTTP 访问、队列启动和关闭。适配器显式管理子应用生命周期，因此在 FastAPI lifespan 内挂载也会正确启动队列。`ChatApplication` 自动关闭注册的前端；手工调用 `await front.mount(app)` 的宿主必须在关闭时调用 `await front.shutdown()`。

主服务的 `FVA_GRADIO_ENABLED=true` 启用 `/ui`。配置 `FVA_SERVICE_TOKEN` 时，UI 页面和子路由都受全局认证保护，浏览器访问需由受信任反向代理注入 `x-video-agent-service-token` 请求头；不要把服务密钥放进查询参数。

## 日志、测试与迁移差异

`RequestLogger(path=None, capacity=10000, debug=False)` 提供 `write(**record)` 与 `search(request_id=None, text=None, start=None, end=None, limit=100)`。应用自动记录模块及 hooks 的调用状态、request_id 和毫秒耗时。日志默认省略输入、输出与提示词；debug 模式仍进行敏感字段脱敏、文本截断和图片数据隐藏。指定 path 后写 JSONL，重启读取有界文件尾部，不把整个大文件载入内存。

`/log` 支持请求 ID、文本、ISO 日期范围及 1–1000 条结果限制。该接口面向本地开发；公开部署时应由宿主服务配置访问控制。默认文本输出不包括输入和模型回复，排查问题可显式启用 debug。

批量测试使用项目的 `fast-video-agent-batch` 命令；JSON 用例格式保留 TelSale README 的 `{name: {"description": "...", "data": {...}}}`。具体参数见 `fast-video-agent-batch --help`。框架针对性测试：

```shell
uv run pytest tests/test_lifecycle.py tests/test_interfaces.py tests/test_model_provider.py
```

相比 TelSale，保留的是生命周期 hooks、模块注册、阶段过滤、Store、提示词、模型适配、HTTP、延迟任务、可选 Gradio、批量测试和日志查询。实现采用显式异步调度与请求上下文，避免元类隐式修改方法、共享应用状态、异步方法中阻塞 sleep 和嵌套 asyncio.run。

原 README 中的 ES 服务、特定向量数据库、企业 RPC/Kess、物流电销应用和历史 Python 3.8 环境不作为依赖迁移；这些能力应通过 provider/adapter 接口接入。所有模块可在 Python 3.11+ 独立运行。
