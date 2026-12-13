# SenseSkin AI

CS2 饰品研究工作区：浏览行情、比较平台、计算租买成本，再通过能调用工具的本地 Agent 形成可追溯报告。

**推荐运行方式：完整静态目录 + 按件真实采集 + 免费本地 Agent。** 保留 Mock 租金与示例事件，真实/演示/过期数据分别标注。项目定位为可验收的单用户本地产品，生产部署缺口见 [工程证据与边界](docs/engineering-evidence.md)。

[最新验收与页面截图](docs/market-research-2026-12-13.md) · [真实报价覆盖与工程边界](docs/engineering-evidence.md)

## 快速启动

要求 Python 3.12+、Node 22.12+，以及 [Ollama](https://ollama.com/download)。

```bash
make setup
ollama serve                  # 单独终端；服务已运行时无需再启动
ollama pull qwen3:4b           # 约 2.5 GB，本地推理，无按量 API 费用
make dev
```

打开 **http://localhost:5173**。启动器默认使用 `backend/senseskin-demo.db`，自动导入 22,607 个皮肤规格，并保留旧演示历史，不覆盖原有 `skinsense.db`。首次启动后进入“连接与数据”，确认模型服务与模型文件实际可用。

如果当前工作区已有 `.runtime/ollama/ollama`，`make dev` 会复用该独立运行时，监听本机 `11435`；模型位于 `.runtime/models`。其他情况默认连接 `127.0.0.1:11434`。可用 `OLLAMA_URL=http://127.0.0.1:11435 make dev` 指定已有服务。

断开模型后仍可浏览、计算和检索。若希望显式使用无模型证据模式，可手动启动后端并设置 `AI_PROVIDER=anthropic`、清空模型密钥。已选择 Ollama 但服务故障时，会保留证据并报告失败，不把它伪装成成功的 AI 回答。

## 用户流程

- **饰品市场**：22,607 个规格、2,246 款基础皮肤；中英文检索、网格与列表、按件采集、自选和跨页对比。内置 15,269 个 BUFF 候选市场名称，可匹配 17,080 个规格。真实报价需逐件核验。
- **详情 / 平台对比 / 租买**：可拖动与键盘操作的 1日–1年价格图、逐件真实采集、采样点与来源说明；真实历史不足不补造，模拟走势须主动切换。
- **AI 研究**：至多三件饰品，四类任务，模型选工具、受限执行、结构化报告、来源引用、一次修复、继续追问、停止和失败恢复。
- **知识库**：19,180 条可检索资料（70 条规则/方法、19,110 条目录事实），36 个来源记录；BM25、字符 TF-IDF 与 RRF，按来源和类型筛选，无需向量模型。
- **研究库**：搜索最近 50 条研究、重命名、归档和恢复；详情内导出 Markdown 报告。
- **自选监控**：浏览器持久化收藏、目标价与备注。仅在页面打开时检查；演示价格触发时注明“演示检查”，过期/未知来源不触发。
- **事件中心**：摘要、来源、发布时间、同步、原文链接；Mock 事件不伪造官方链接。
- **连接与数据**：实际模型健康、数据库运行统计、知识原文检索与可现场执行的 102 题评估。

## Agent 与数据架构

```mermaid
flowchart LR
  UI[React 工作区] --> API[FastAPI 请求校验与会话租约]
  API --> Agent[Ollama 有界工具调用]
  Agent --> Tools[只读工具与范围检查]
  Tools --> Market[Mock 或真实采集适配器]
  Tools --> RAG[BM25 / TF-IDF / 可选 FAISS]
  Tools --> Evidence[本轮证据]
  Evidence --> Schema[Pydantic 报告与引文校验]
  Schema -->|失败最多修复一次| Agent
  Schema --> Store[SQLite 轨迹与报告]
  Store --> UI
```

本地 Agent 使用 Ollama 原生 API 的 JSON Schema 输出选择工具（不依赖模型的原生 function-call 参数输出），最多四轮工具选择，工具参数为受限 schema，用户范围不可由模型扩大。模型报告通过校验后才发布，SSE 在此之前展示真实进度。数字与引文匹配是确定性校验，**不等于语义正确性或投资收益验证**。

保留 Anthropic / OpenAI-compatible 的旧流式综合适配器，但它们不具备新增 Ollama 路径的结构化校验能力。新工具 Agent 推荐使用 `AI_PROVIDER=ollama`。

## 配置

后端配置模板见 [backend/.env.example](backend/.env.example)，模型密钥只保存在后端。`make dev` 会显式覆盖数据模式、数据库和 Provider 为推荐演示环境；自定义服务配置请直接运行 uvicorn。

| 参数 | 用途 |
| --- | --- |
| `DATA_MODE=mock` | 工作区批量刷新读取演示数据。首页、详情页按件采集或研究时勾选 BUFF 会访问指定真实来源 |
| `DATA_MODE=live` | 批量刷新使用 Steam / BUFF；每批最多 5 件，成功与否按来源响应判断 |
| `AI_PROVIDER=ollama` | 免费本地 Agent |
| `OLLAMA_URL` / `OLLAMA_MODEL` | 服务地址 / 模型名称，默认 qwen3:4b |
| `RAG_ENABLE_FAISS=false` | 默认轻量检索，无 embedding 下载；开启语义通道需安装 requirements.txt 并下载真实模型 |
| `ENABLE_MARKET_SYNC=false` | 真实后台采集默认关闭，Mock 模式不会开启 |

业务 API 使用同一套响应契约；Mock 通过种子数据和 provider 分支实现，前端没有隐藏随机数据兜底。接口文档：http://127.0.0.1:8000/docs 。

## 验证

```bash
make check       # Python 测试 + TypeScript + Node 单测 + Vitest 交互测试 + Vite 构建
make evaluate    # 102 题双语检索回归门禁
make smoke       # 已启动 make dev 后：真实本地模型的行情/对比/知识/租买验收
```

`make check` 固定 BLAS/OpenMP 为一个线程，避免部分 macOS 原生 FAISS 环境初始化阻塞。真实 embedding 烟测需显式开启，默认跳过；单测中的固定向量仅用于验证检索逻辑。

GitHub Actions 同时验证后端、前端和检索基线。运行时 token、耗时与成功/失败计数来自实际返回与持久化记录，不填充营销数字。

早期目录导入、行情 API 和知识检索记录见 [2026-12-10 验收记录](docs/catalog-market-knowledge.md)。
此前版本结果保留在 [2026-11-27 验收记录](docs/validation-2026-11-27.md)。
量化卡片、平台价差、租买成本与研究统计的计算口径及截图见 [量化界面验收](docs/quantitative-ui.md)。

## 容器定义

```bash
docker compose up --build
```

Compose 定义内部 Ollama + 自动模型下载 + FastAPI + Nginx 前端，网页仅绑定本机 `8080`。模型与数据库使用命名卷，SSE 代理关闭 buffering。首次下载需要网络。此机器没有 Docker，因此容器启动仍待验收；Mac 原生 Ollama 使用 Metal，容器运行可能更慢。

## 设计参考与能力边界

参考 [88dog](https://www.88dog.com/) 的分类浏览、紧凑公告与快捷入口，以及 [CSFloat](https://csfloat.com/) 的商品信息组织；沿用现有 React/Tailwind 体系，不复制开箱、充值或交易流程。交互检查采用 [Vercel Web Design Guidelines](https://github.com/vercel-labs/agent-skills/tree/main/skills/web-design-guidelines)。

本项目尚无账户隔离、跨设备收藏、后台通知、完整真实租赁 API、云端 AgentCore/Strands 部署或生产监控。当前服务只适合受信任的本地单用户环境。完整的简历对应代码证据和未完成列表见 [工程证据与边界](docs/engineering-evidence.md)。
