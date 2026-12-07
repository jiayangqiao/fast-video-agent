# 运行机制与迁移对照

## 从 TypeScript 项目迁移

| 原实现 | Python 实现 |
|---|---|
| NestJS Module、Provider | `src.application.create_app` 显式装配；可注入 model/gateway/tools/service |
| `run-agent.ts` | `src.run_agent.AgentService` |
| Agent 手写循环 | `src/base/services/runtime.py`，`asyncio` 循环 |
| ToolSync/ToolAsync、Zod | Python 工具基类与 Pydantic 模型 |
| TypeORM 四实体 | SQLAlchemy session/video task/asset/async task 实体及恢复辅助表 |
| Redis Checkpoint/SSE | SQLite 版本化 Checkpoint 与有界事件历史 |
| Redis 互斥/续租 | SQLite CAS 消费者租约，单 worker，运行时续租 |
| KConf Agent 分流 | `FVA_AGENT_VERSION_WEIGHTS`，选定版本固化会话 |
| AIGC Gateway gRPC | 已有 HTTP 协议的可替换适配器 |
| Skill/Prompt/素材 | 随 Python wheel 打包的包内资源 |

原 `magic-video-agent/src/magic-video-agent/` 下的业务与框架目录直接对应新项目的 `src/`，Python 导入使用 `src.*`；分发包和命令名称为 `fast-video-agent`。Python 保留任务提交/查询路径、外部工具名称和关键业务输入字段。新增 HTTP 会话入口实际消费用户输入，不复刻 TS 代码中被注释的事件逻辑和固定 `demo_inputs` 调试入口。原目录说明中的 LangGraph、Remix/Compiler 与当前代码不一致，因此没有引入这些未使用模块。

视频输入沿用现有业务语义：`clip_label=3` 作为混剪分镜，`clip_label=1/2` 的转写用于参考文案；V2/V3 缺省三段结构，清空暂未启用的贴纸建议与个性化额外信息。V1/V2/V3 使用原编排 Prompt，媒体副作用通过明确工具执行，不能由模型宣称已完成。

新服务使用独立数据库，不直接消费原 MySQL/Redis 数据，不兼容 JS LangChain 对象序列化。部署切换应等待旧任务结束，或单独开发明确的数据迁移器；不要把新消费者接到旧生产队列当作无缝替换。

## 从 TelSale 迁移

README 对应能力在 Python 中实际实现；不依赖 TelSale 空文件或旧版 LangChain。`ChatApplication` 的模块注册、Store、生命周期回调、Prompt 初始化/后处理、模型覆盖、HTTP 和前端适配均保留概念，调用改为显式 `await`。

- 应用级 Store 改为请求上下文；前端 Store 按会话传递。
- 继承 `initialize()` 注册模块，用 `startup()/shutdown()` 管理资源。
- `request_preprocess` 返回处理函数；直接推理使用 `inference()`，包含预处理用 `dispatch()`。
- 业务 hook 可以同步或异步；同步 I/O 适配到线程，不能在异步方法中使用 `time.sleep()`。
- 同步 `think()/reply()/query()/evaluate()` 仅供没有运行事件循环的脚本使用；异步代码调用 `async_*`。
- 同轮 Think/Query 并发，多轮列表顺序执行；后轮输入可用前轮结果。
- 用 `retriever` 替换企业知识库、`ModelProvider` 替换旧模型客户端；日志默认本地 JSONL。
- `HttpBackendInterface` 使用可持久化调度器；同 ID 只替换尚未执行任务，执行中不能覆盖。

具体签名和完整可运行示例见 [模块开发指南](modules.md)。

## 持久化与恢复保证

提交媒体之前，事务保存操作身份、参数、待生成资产、任务记录和 Checkpoint。得到外部任务 ID 后再记录已提交。进程在这两步之间退出时，外部是否接收无法确定；重启后标记未知并阻止盲目重提。此处选择避免重复生成，不能声称对不支持幂等键的供应商实现 exactly-once。

轮询仅访问已经持久化的原外部 ID。批次全部进入终态后，事务一起更新消费标记、工具结果、Checkpoint 和可运行状态。事务失败可再次消费；事务成功后崩溃可从新 Checkpoint 继续。已终态主任务不再推进，取消不会承诺撤回供应商已接受的请求。

单个数据库只有一个主动执行者；第二个主动服务启动失败。`worker_enabled=False` 可作为不自动消费的实例；手动 `tick()` 仍必须获得数据库租约。租约丢失后旧执行者停止推进，需要外部副作用的适配器遵守超时与取消约定。

Checkpoint、资产与任务历史用于审计与恢复，暂不自动删除。SSE 事件受 `event_history_limit` 限制；迟到客户端通过快照重新建立当前视图。任务输入/素材业务数据保存在数据库中，运维备份应与自身数据访问策略一致。

## 明确延期的集成

企业 KESS 服务发现、KConf、MySQL/Redis、ES、BlobStore/公共 CDN 插件、现有 gRPC 服务平替、数字人口播专用页面、Dashboard 与队列运维均未宣称完成。本地示例、HTTP 契约 Mock、纯 Python 框架和真实环境联调是不同层次的验证，见 [验证记录](validation.md)。
