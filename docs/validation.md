# 验证记录

验证日期：2026-12-07。环境：macOS arm64，Python 3.11.11。本记录已在源码平铺到 `src/`、Python 导入改为 `src.*` 后重新验证，区分本地功能、协议契约和真实供应商联调。

## 自动化检查

| 检查 | 结果 |
|---|---|
| `pytest -q` | **100 passed in 32.81s**，无跳过用例 |
| `ruff check .` | **All checks passed!** |
| `uv build --offline` | 成功生成 wheel 和源码包 |
| `uv sync --frozen --extra gradio --offline` | 锁文件安装通过；Gradio 6.33.0 |
| wheel 资源检查 | 工具目录 23 个文件、Skill 22 个文件、Prompt 3 个文件、data 10 个文件 |
| wheel 内容检查 | 未包含 `.env`、`.configs` 或 `__pycache__` |
| 目录与入口检查 | 源码和 wheel 均直接包含 `src/` 包；生命周期示例、`main.py` 和批量 CLI 入口正常 |

测试由以下文件覆盖，可使用 `uv run pytest tests/文件名.py -q` 单独执行：

| 范围 | 测试文件与验证内容 |
|---|---|
| 模块生命周期 | `test_lifecycle.py`：执行顺序、Think/Query 并发、多轮执行、阶段过滤、模型覆盖、并发 Store 隔离、多模态、异常清理、重复启动 |
| 模型协议 | `test_model_provider.py`：普通响应、交错工具调用分片、流式截断、非法 JSON、超时与错误信息处理 |
| 接口与可选前端 | `test_interfaces.py`：输入校验、后台接口、会话 Store、日志脱敏与重启查询、未导入 Gradio 的路径、真实 Gradio 挂载、队列生命周期与鉴权 |
| 20 个业务工具 | `test_tools.py`：全部工具注册与执行、包内 Skill、输入约束、场景对齐、资产依赖、服务路由、请求参数与结果转换 |
| 媒体与存储 | `test_media_gateway.py`：原 HTTP 协议、临时凭据注入、未知提交、状态查询、模拟网关重建、本地存储、HeyGen 提交前镜像 |
| 持久化运行 | `test_runtime.py`：V1/V2/V3、版本固化、批次完成、部分重试、场景重排去重、超时、取消、澄清、重启、消费租约、Skill 复核、可信视频信息与最终资产关系 |
| 故障恢复 | `test_runtime.py`：提交预约时 Checkpoint 写入失败回滚、消费时 Checkpoint 写入失败回滚、确认外部 ID 后恢复、重复唤醒、不确定提交不重提、缺失 Checkpoint 明确失败 |
| 延迟任务 | `test_scheduler.py`：持久化、重启、同 ID 待执行任务替换、执行中任务取消、失败重试上限 |
| HTTP/SSE | `test_api.py`：202 提交与终态、健康检查、鉴权、输入校验、幂等提交、取消、SSE 补发与历史过期快照、真实模式配置检查 |
| 批量执行 | `test_batch.py`：用例选择、并发限制、失败与超时报告、非法用例格式 |

## 独立安装与实际 HTTP 服务

在源码目录以外创建临时虚拟环境，仅安装构建出的 `fast_video_agent-0.1.0-py3-none-any.whl` 及其默认依赖。分发包名称保持不变，wheel 内的 Python 包为 `src/`。验证进程使用 Python 隔离模式，清除 `PYTHONPATH`、开发虚拟环境和 `FVA_*` 环境配置，确认 `src` 导入位置位于新环境的 `site-packages`，旧 `fast_video_agent` 包不可导入，且没有安装 Gradio。

初次交付时通过公开 PyPI 安装依赖；本次目录调整后的独立验证使用已有依赖缓存，离线安装成功。安装完成后的演示流程无需内网、模型凭据或媒体服务。

使用安装后的 `fast-video-agent` 命令启动实际 Uvicorn 子进程，以随机本地端口和临时 SQLite 数据库完成以下验证：

- `/health` 返回 `ok`，20 个业务工具注册成功。
- `/examples/lifecycle` 执行成功，返回模拟标识。
- 视频任务提交返回 202，经过工具提交、Checkpoint、休眠和恢复后到达 `completed`。
- 登记 10 个资产，最终地址以 `demo://` 开头。
- 实际 HTTP SSE 收到 77 条事件，ID 严格递增，包含 `task_submitted`、`interrupted`、`resumed`、`completed`。
- 使用 `Last-Event-ID` 重新连接，正确补发后续事件。
- 按生命周期请求 ID 查询本地日志成功。

验证完成后，子进程已退出，临时虚拟环境、数据库和日志已清理。SSE 事件条数仅记录本次运行结果，不作为固定协议约束。

## 尚未验证的外部能力

- **真实模型与媒体供应商未联调。** 模型和 AIGC Gateway 的协议使用 `httpx.MockTransport` 验证；本地演示不会生成可播放视频，也不能作为供应商可用性或生成质量的证据。
- **真实数字人口型链路尚需供应商兼容的存储适配器。** 已验证镜像及提交契约，未接入企业 BlobStore/CDN。
- **Docker 容器未构建或运行。** 本机有 Docker 命令，但 Docker daemon socket 不可用；`BaseDockerfile` 和 `Dockerfile` 均已提供，需在启动 Docker 的环境中验证。
- 当前测试环境为 Python 3.11.11；没有把 Python 3.12+、其他操作系统、多主机部署或生产负载测试视为已验证结果。SQLite 默认按单主动 worker 使用。

功能边界与迁移方式见 [迁移说明](migration.md)，配置和启动方式见 [README](../README.md)。
