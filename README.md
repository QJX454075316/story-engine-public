# Story Engine — Core Engineering Showcase

[English](README.en.md) · [Architecture](docs/ARCHITECTURE.md) · [Reproducible results](results/showcase.json) · [Test result](results/tests.json) · [Demo report](results/demo.html)

**面向长程任务的 Multi-Agent 运行与上下文管理系统。** 以长篇叙事作为复杂状态、资源冲突、事实一致性和失败恢复的验证场景，而非单纯的小说生成器。

这是从原 Story Engine Python 后端抽取的独立展示候选版。主要编排、Checkpoint、上下文及 MCP 实现来源于现有代码；新增部分是离线演示适配层、公开入口的安全约束、集成测试和复现文档。

## 快速验证

| 能力 | 当前可复现结果（离线、合成场景） |
|---|---|
| 目标驱动规划 | 空作品自动规划 5 个按顺序执行的前置/生成任务 |
| 资源感知调度 | 无读写冲突的 2 个任务同时执行；写冲突与未知意图拆批 |
| 上下文预算 | 启发式估算 193 → 33 tokens，满足本例 40 token 预算 |
| Checkpoint | 5 个阶段 × 3 类异常，15/15 次恢复成功 |
| 恢复重跑 | 相比 75 次阶段全量重跑，跳过 30 次（40%） |
| MCP | 7 项真实工具的 stdio 协议；默认拒绝写入和外部路径 |
| 自动化验证 | 234 项选定测试通过：193 核心 + 37 MCP + 4 公开版集成 |

**指标边界：** 故障注入使用模拟业务阶段，但真实执行原 ChapterPipelineExecutor 与文件 Checkpoint；不代表真实模型成功率、线上 SLA 或耗时提升。上下文数字是内部启发式估算，不是模型厂商实际计费 token。测试总数是本候选版实际执行的选定测试，不是整个原仓库测试覆盖率。

## 1. Run the demo

Python 3.12（已本地验证）；CI 配置计划检查 3.11 / 3.12，尚未在 GitHub 实际运行。首次安装依赖需要网络；之后演示不调用模型，不需要 API Key。

```bash
python -m venv .venv
# macOS/Linux
source .venv/bin/activate
# Windows PowerShell: .venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
python -m showcase --json results/showcase.json
python -m showcase.verify --json results/tests.json
python -m showcase.report
```

打开 `results/demo.html` 即可查看生成的本地工程演示报告，无需启动 Web 服务。报告来自本次命令的 JSON 结果。

## 2. Core architecture

```mermaid
flowchart TD
    U[User goal] --> G[Intent rules / GoalPlanner]
    G --> S[SmartLoop / DAG planning]
    S --> T[Resource-aware batches]
    T --> P[ChapterPipelineExecutor]
    P --> A[Preparation]
    A --> B[Planning]
    B --> C[Context]
    C --> W[Writing]
    W --> E[Postprocess]
    P --- K[(File checkpoints)]
    C --- M[Context OS / memory budgets]
    W --- L[LLM policies / provider adapters]
    E --- D[Canonical JSON / SQLite index]
    X[MCP stdio] --> F[Scoped local fact / consistency tools]
    F --- D
```

图中描述保留的原项目架构关系，并非一次离线 Demo 串联所有路径。公开 Demo 分别验证目标规划、批执行、上下文预算、熔断、阶段恢复及 MCP 协议。

## 3. Explore the implementation

| 技术亮点 | 关键源码 | 演示/验证 |
|---|---|---|
| Goal-driven runtime | [agent_os/goal_runner.py](python_langgraph/agent_os/goal_runner.py)、[task/smart_loop.py](python_langgraph/task/smart_loop.py)、[task/dag_engine.py](python_langgraph/task/dag_engine.py) | 目标前置任务、GoalRunner 测试、实际批执行 |
| Resource governance | [task_resources.py](python_langgraph/task/task_resources.py)、[smart_loop_progress.py](python_langgraph/task/smart_loop_progress.py) | 读写冲突、未知任务串行 |
| Harness & recovery | [chapter_pipeline/executor.py](python_langgraph/chapter_pipeline/executor.py) | [Fault-injection benchmark](showcase/benchmark.py) |
| Context engineering | [context_os/models.py](python_langgraph/context_os/models.py)、[memory/memory_router.py](python_langgraph/memory/memory_router.py)、[memory/context_scorer.py](python_langgraph/memory/context_scorer.py) | 预算裁剪、稳定前缀、动态记忆路由 |
| LLM policy | [llm/policies](python_langgraph/llm/policies)、[llm/service.py](python_langgraph/llm/service.py) | 熔断、重试、流协议单测 |
| Storage consistency | [storage_sync.py](python_langgraph/storage_sync.py)、[core/storage.py](python_langgraph/core/storage.py) | SQLite 派生索引重建、原子写 |
| MCP / facts | [connector/bin/server.py](connector/bin/server.py)、[showcase/mcp.py](showcase/mcp.py) | 7 工具、作用域约束、只读默认 |
| Provenance | [source-manifest.json](docs/source-manifest.json) | 源码哈希与公开版修改记录 |

## 4. MCP playground

仓库附带完全虚构的样例 [examples/beacon](examples/beacon)。从仓库根目录运行：

```bash
python -m showcase.mcp --workspace examples/beacon
```

该命令启动 **stdio MCP 服务**（不是 Web 页面），可由 MCP 客户端启动并发送 JSON-RPC 消息。工具包括：
`list_works`、`list_chapters`、`get_chapter`、`read_canon`、`prepare_chapter_context`、`check_consistency`、`sync_facts`。

客户端配置示例（将绝对路径替换为自己的仓库路径，具体配置文件因客户端而异）：

```json
{
  "mcpServers": {
    "story-engine": {
      "command": "python",
      "args": ["-m", "showcase.mcp", "--workspace", "/absolute/path/story-engine-public/examples/beacon"],
      "cwd": "/absolute/path/story-engine-public"
    }
  }
}
```

无需接入客户端即可通过 `python -m showcase` 验证真实 stdio 协议。MCP 默认仅允许读取/扫描指定工作区，不自动扫描用户目录，不读取全局模型配置。显式 `--allow-fact-write` 才允许更新该工作区的 facts.json，建议先复制样例。不是生产级安全沙箱；不要将其直接暴露给不受信任的远程调用者。

## 5. Public release scope

- **保留**：核心 Python 实现、经过选定的单元测试、独立离线演示、CI 配置、虚构测试样例。
- **移除**：桌面应用与 IPC 启动入口、外部发布平台浏览器驱动/登录功能、内部开发文档、历史运行产物、真实创作夹具、用户数据。
- **可选源码**：完整模型调用、ChromaDB 向量存储、部分领域编排仍保留作为架构参考；本离线安装不含这些扩展依赖，也未验证真实模型全流程。
- **默认不联网**：仅演示和验证入口为离线路径；参考源码里的真实模型适配器不应被误认为禁网沙箱。
- **发布状态**：本仓库为公开工程展示版，暂未添加新的开源许可证。原代码元数据标记 MIT，但最终授权主体与 LICENSE 文件须由原作者确认，见 [Release checklist](docs/RELEASE_CHECKLIST.md)。

## 6. License

参见 [LICENSE-NOTICE.md](LICENSE-NOTICE.md)。作者确认权属与许可前，不作为已完成许可证授权的公开发行版。
