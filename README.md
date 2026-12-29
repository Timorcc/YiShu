# 易枢 YiShu

> 以周易术数为业务载体，系统学习 LLM Agent 全栈技术的个人开源项目。
> RAG · Function Call · ReAct · Skill · DAG 编排 · 记忆 · MCP —— 核心流程手写实现，不用高层框架封装跳过原理。

> ⚠️ **免责声明**：本项目仅用于传统文化学习与大模型 Agent 技术研究演示。所有输出（包括但不限于断卦思路、典籍解读）均**不构成任何预测或决策建议，不具备任何预测效力**。术数内容仅作为传统文化文本的研究对象。

## 为什么做这个项目

市面上的 Agent 教程大多在教"怎么调框架"。本项目反其道而行：以一套真实业务（典籍检索 + 起卦 + 断卦推理辅助）为载体，把 RAG、ReAct、工具调用、记忆、编排这些核心流程**逐个手写一遍**，理解原理后再与成熟框架（LangChain 等）对照复盘。学习过程与对比实验结论全部沉淀在项目文档里。

## 项目现状（2026-12-27）

**八个阶段全部完成**（阶段 7 的 rerank 真实评估因网络挂起待补跑，代码与离线测试就绪）。一条端到端可用的完整链路：

```
《增删卜易》语料 → 清洗/章节解析/三策略分片 → Chroma 向量库
→ BM25+RRF 混合检索（九宫格评估：chapter×vector 最优）
→ 六爻排盘纯函数（4 个原书卦例黄金断言，公历/农历起卦）
→ ReAct Agent + 九步思维链 Skill（YAML DAG 编排）
→ 引用核验（出处+引文两层校验）→ SQLite 记忆/档案/trace
→ FastAPI + Vue3 Web 界面（SSE 断卦进度、卦盘渲染、档案复盘）
→ MCP server（检索/排盘能力可被 Claude Desktop 等外部客户端调用）
```

| 能力 | 用法 |
|---|---|
| Web 断卦 | `uv run uvicorn app.main:app --port 8100` → 浏览器 http://127.0.0.1:8100 |
| 前端开发模式 | `cd frontend && npm run dev`（5175，代理 8100） |
| CLI 检索 | `uv run python scripts/search.py 财爻持世 --mode hybrid` |
| CLI 排盘 | `uv run python scripts/cast_liuyao.py --auto`（或 `--manual "拆 拆 单 拆 拆 单" --date 2026-12-26`） |
| MCP 接入 | `scripts/mcp_server.py`（JSON-RPC 2.0 over stdio，工具：get_current_time / cast_liuyao / search_corpus） |
| 测试 | `uv run python -m pytest tests/ -q`（197 个测试） |

## 架构

```
yishu/
├── app/                # FastAPI 薄路由层（chat/divination SSE/history/search）
├── frontend/           # Vue 3 + Vite（断卦/对话/检索/档案四页）
├── core/
│   ├── corpus/         # 古籍数据管道（cleaning/structure/chunking/models）
│   ├── rag/            # 检索（embeddings/vector_store/bm25/fusion/rerank/retriever）
│   ├── agent/          # llm/react/tools/skills/orchestrator/memory/citation_guard
│   ├── divination/     # 领域算法层（六爻排盘纯函数：tables/ganzhi/lunar/installer/caster）
│   ├── db/             # SQLAlchemy 三表（sessions/divinations/trace_events）
│   ├── obs/            # trace 记录器（JSONL 落痕）
│   └── config.py       # 全局配置
├── eval/               # 评估集 jsonl（45 条考卷）+ run_eval.py 九宫格评估器
├── scripts/            # 清洗/解析/入库/检索/排盘/MCP server 等 CLI
├── tests/              # 197 个测试（全离线：MockTransport/Fake 注入法）
└── docs/               # 设计存档 17 份 / 问题记录 13 条 / 实验报告 4 份
```

四条分层原则：

1. **领域算法与智能体解耦**：`core/divination/` 是确定性纯函数（六掷+时间 → 卦盘），不 import 任何 LLM 代码，可完整单测；Agent 只通过 function call 调用它。
2. **管道组件全部可插拔**：Cleaner / Parser / Chunker / Embedder / VectorStore / Reranker / LLMClient 都是 Protocol 接口，做实验 = 换实现 + 跑同一份评估集。
3. **trace 第一天就落痕**：每次检索、工具调用、LLM 调用的输入输出与耗时都留痕（JSONL + SQLite），"看见 Agent 内部"靠数据不靠猜。
4. **存储从简**：SQLite + Chroma 起步（SQLAlchemy 写法随时平移 Postgres，向量侧预留 pgvector 迁移）。

自研 / 用库分界：

- **手写**：清洗、章节解析、三种分片、BM25、RRF、农历历表、六爻排盘、ReAct 循环、工具注册调度、YAML DAG 编排、记忆、引用校验、MCP 协议、评估脚本
- **直接用库**：FastAPI、pydantic、SQLAlchemy、Chroma 原生 client、httpx、pytest、sentence-transformers
- **学习期不用**：LangChain / LangGraph 高层封装，仅作对照阅读

## 实验结论速览（详见 docs/报告/）

- **分片策略**：chapter 感知分片断层最优（MRR 0.651 vs fixed 0.419）——"按用神组织章节的书，章节感知分片就是正确粒度"的架构假设被评估验证
- **检索方式**：无万能 mode——专名精配 bm25 独享 100%（vector 仅 60%），口语化查询 vector 独享 67%（bm25 全灭）；hybrid 兜底 4/5
- **断卦质量**：九步思维链 Skill 输出（推理链要素 5/6、格式五小节 4/4）显著优于 ReAct 自由循环（3/6、0/4）——方法论 prompt 的价值被双路径对比量化
- **幻觉抑制**：引用核验器（出处对照 133 章名 + 引文模糊匹配）对断卦回答逐条出 pass/warn 入档案

## 快速开始

```bash
uv sync                                  # 安装依赖
export ZHIPU_API_KEY=...                 # 或 cp .env.example .env 并填入（chat 用；embedding 已本地化无需 key）
uv run python -m pytest tests/ -q        # 197 个测试（全离线）
uv run uvicorn app.main:app --port 8100  # 起服 → 浏览器 http://127.0.0.1:8100
```

## 模型接入

- **chat**：自备[智谱开放平台](https://open.bigmodel.cn) API Key（OpenAI 兼容 v4，glm-4.6）。所有模型参数集中在 `core/config.py`。
- **embedding**：本地 BAAI/bge-small-zh-v1.5（sentence-transformers，免费离线）——智谱 embedding 不在套餐内，项目全部实验用本地模型完成，Embedder Protocol 保证随时可换云端模型对比。

## 语料说明

《增删卜易》为清代古籍（公有领域）。原始语料文件不入 git（`.gitignore` 已排除 `data/`、`docs/corpus/`），入库的是清洗分片后的结构化数据。

## 文档地图（学习项目的另一半产出）

- `docs/架构设计.md`：总体架构、八阶段决策记录、验收结论
- `docs/模块设计/`：**17 份模块设计存档**——每个模块的"为什么/解决什么/怎么干/实测结果"，含被推翻的设计（如 P-004"第又十五"误判）
- `docs/问题记录.md`：**13 条踩坑实录**（P-001~P-013）——现象/定位/根因/解决/经验，含 429 计费之谜、truthy 字符串陷阱、TestClient 装配权冲突等
- `docs/报告/`：清洗/章节/分片/评估四份实验报告（评估含九宫格矩阵与负例分析）

## 路线图（下一阶段方向，见 docs/架构设计.md §路线图 v2）

- **个人记忆**：persons 命主档案（八字体系）+ 摇卦人字段（代占用神取法的学理参数）
- **应验闭环**：断语结构化抽取 → 到期反馈/自动验证（MCP 天气等）→ 应验率统计——把《增删卜易》的"果于某日"传统数字化
- **多体系参断**：DAG 多排盘并行 + 仲裁节点骨架先行（六爻双卦验证），奇门/六壬排盘引擎渐进补充

## 致谢

架构参考了开源项目 Lingshu Agent（本机保留只读副本用于对照学习），评估集格式亦受其启发；本项目核心实现均为手写。
