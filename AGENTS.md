# 易枢 YiShu 开发规范

## 项目定位
学习驱动的周易术数 Agent 项目：技术学习优先，业务其次。核心流程尽量手写实现以理解原理，不引入高层封装跳过底层。README 与页面必须保留免责声明（仅传统文化学习参考，不构成预测建议）。

## 项目背景与延续上下文（新会话先看）
- 总体架构、8 阶段计划、阶段 1 任务表、全部决策记录在：仓库 `docs/架构设计.md`，新会话开工前先读它
- 模型接入：智谱 open.bigmodel.cn（OpenAI 兼容 v4），key 在环境变量 ZHIPU_API_KEY 或本仓库 .env
- 当前进度：**八阶段全部完成**（2026-12-27 收官）。197 测试全离线。待办：rerank 真实评估待网络恢复补跑（docs/模块设计/17 验收段）。**V2 路线图讨论稿已立**：docs/模块设计/V2-产品路线图-讨论稿.md（个人记忆→应验闭环→多体系参断，各方向已标 ⏳ 待讨论细节清单——**后续会话从 §5 的讨论顺序逐个过**，细节定稿后出 18/19/20 号模块设计存档再施工）
- 协作方式：每模块动工前必须先讲清「①为什么这样干 ②解决什么问题 ③怎么干」，并落盘设计文件到 `docs/模块设计/NN-模块名.md`，用户确认后再写带注释的最小可运行 demo；用户以学习原理为目标，不引入 LangChain 等高层封装（2026-12-26 约定）
- 问题记录：开发中遇到的任何问题（外部服务报错 / 召回效果差 / 规则误伤风险 / 静默失败等）解决后必须记录到 `docs/问题记录.md`：现象 → 原因定位 → 根因 → 解决方案 → 经验教训，编号 P-NNN 递增，新条目放最上（2026-12-26 约定）

## 回复语言
所有回复一律用中文。

## 测试与 lint（改完代码必跑）
- `uv run python -m pytest tests/`
- `uv run ruff check core/ scripts/ tests/ --select E4,E7,E9,F --ignore=E501`

## 端口约定
- 后端 API：`http://127.0.0.1:8100`
- 前端 dev：`http://127.0.0.1:5175`

（避开参考项目 lingshu 的 8000/5174，两者可能同时运行做对照）

## 文档与产物
- 设计文档（架构设计 / 模块设计存档）在仓库 `docs/`，随项目版本化（2026-12-26 起从 ~/docs 迁入）
- 原始古籍语料、测试素材（txt/图片/PDF）放 `docs/corpus/`，**绝不提交进 git**（.gitignore 已排除）
- 项目自身文档（README/AGENTS.md/TODO.md/评估报告样例）留在仓库
- 提交前自查：`git diff --stat --cached` 出现 `data/`、`Bin`、`.env`、`docs/corpus/` 时先停下确认

## 关键路径（随阶段演进）
- 语料管道：`core/corpus/`（cleaning / structure / chunking / pipeline）
- 检索：`core/rag/`（embeddings / vector_store / bm25 / fusion / rerank / retriever）
- Agent：`core/agent/`（llm / react / tools / skills / memory / orchestrator）
- 领域算法：`core/divination/`（六爻 / 梅花 / 小六壬 / 奇门，纯函数，不依赖 LLM）
- 配置：`core/config.py`

## 工作约定
- 不主动 git commit / push，除非明确要求
- 提交前先跑 lint + 测试，stage 仅相关文件，绝不提交 secrets
- 不猜 URL；引入新依赖先说明用途并确认
- 可观测性：Agent 的工具调用、召回结果、思考步骤、耗时必须留痕入库
- 幻觉控制：断卦输出必须引用召回到的原文片段；无典籍支撑的内容显式标注"无典籍原文支撑，属于推理参考"

## 参考项目
`../lingshu-new-version/` 为只读参考实现（RAG / 工作流 / Skill / MCP），仅用于对照复盘，不修改其中代码。
