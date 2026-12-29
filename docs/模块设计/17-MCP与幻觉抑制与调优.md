# 17 · 阶段7：MCP + 幻觉抑制 + RAG 调优（收官技术阶段）

> 状态：🚧 设计已出，**待用户确认**后施工（2026-12-27）
> 前置侦察：①档案引用数据完整（6/5/5 处引用可核对）②本地缓存已有
> bge-small，reranker（bge-reranker-v2-m3，约 2GB）需下载 ③参考项目
> MCP 为"零依赖 JSON-RPC 2.0 over stdio 自实现"——路线与本项目哲学
> 完全一致，采用同款手写方案（对照复盘）。

## 一、为什么这一步、解决什么问题

阶段 7 是收官技术阶段，三件事各堵一个真实的洞：

1. **MCP server——工具从"进程内函数"升级为"协议标准服务"**：现在
   排盘/检索只能被本项目 Agent 调用；暴露成 MCP 后，任何 MCP 客户端
   （Claude Code/Claude Desktop/其他 Agent）都能用《增删卜易》检索与
   六爻排盘——典籍库成为可被生态复用的基础设施。这也是架构文档
   "学习 MCP"目标的兑现；
2. **幻觉抑制——从"要求引用"升级到"校验引用"**：红线目前只是
   prompt 纪律（"必须引用原文"），但模型给出的引用**没人核对**：
   引文是否真在召回里？出处是否真实存在？阶段 6 的断卦输出引用
   6 处——全部真实吗？不知道。要补上**事后校验层**：断卦产出 →
   校验器逐条核对引文与出处 → 校验结果入档案（citations_verified）；
3. **RAG 调优——评估矩阵的最后一列**：阶段 1 九宫格没有 rerank 列。
   接入本地 bge-reranker 后跑 rerank 前后对比，回答"调优带来多少
   提升"——阶段 1 评估框架的直接扩展（考卷/指标/评估器全复用）。

## 二、设计决策（三个模块）

### 模块 1 · MCP server（mcp_server.py，零依赖手写）

**形态：JSON-RPC 2.0 over stdio**（与参考项目同款，spawn 子进程通信）——
不引 mcp SDK，协议裸写一遍（initialize → tools/list → tools/call），
这是"手写吃透协议"的最后一次大练习（之前：HTTP embeddings / chroma /
LLM tool-calling）。

```
scripts/mcp_server.py        # 独立进程：stdin 逐行收 JSON-RPC，stdout 回
tools 暴露（3 个）：
  search_zengshanbuyi    检索典籍（query/k/mode/category → 带 citation 结果）
  cast_liuyao            六爻排盘（coins/auto + 时间 → 完整盘面）
  get_day_ganzhi         日干支/旬空/农历（date → 干支历）
实现：core/agent/tools.py 的注册表**直接复用**——MCP server 只是
  ToolRegistry 之上的协议适配层（工具逻辑零复制）。
```

自实现要点（对照 lingshu 复盘）：行分隔 JSON、id 匹配响应、notification
跳过、initialize 握手（protocolVersion/capabilities/tools）、tools/list
返回 JSON Schema（注册表的 ToolSpec 直接序列化）。测试：不用真 spawn——
**协议适配层抽成纯函数**（request → response dict），server 进程壳单测。

### 模块 2 · 引用校验器（citation_guard.py，幻觉抑制核心）

**两层校验**（断卦回答 → 逐条核对）：

1. **出处校验**：回答中的"《增删卜易》·卷之N·XX章"是否真实存在——
   对 structure.json 的 133 章名清单精确匹配（书名号格式容错）；
2. **引文校验**：回答中被引号/引用块标记的"原文"句，是否真实出现在
   本次检索召回的文本里——字符级包含（容 n 字滑动窗口，处理模型
   复述时的微小改动）。

```
CitationGuard.verify(answer, retrieved_texts) → GuardReport:
    citations_found: list    # 回答里声称的引用（出处+引文抽取）
    verified: list           # 出处真实 + 引文匹配
    unverified: list         # 校验不通过的（出处不存在 or 引文不在召回里）
    verdict: "pass" | "warn"  # 有 unverified → warn（标注，不拦截——
                              # 复述轻微改写不算幻觉，硬拦截误伤大）
```

**接入点**：SkillRunner 的 interpret 节点后新加 `verify` DAG 节点
（liuyao_duan.yaml 增一节点，依赖 interpret+evidence）——校验结果进
档案 citations_verified 字段 + 前端展示"引用已核验 ✓/⚠"。**不进
prompt 前置**（v1 事后校验足够；pre-check 的成本与收益留给后续实验）。

### 模块 3 · Rerank 接入与调优（rerank.py + 评估扩展）

- **本地 reranker**：BAAI/bge-reranker-v2-m3（CrossEncoder，中文强，
  ~2GB 首次下载）；走 sentence-transformers 的 CrossEncoder API（与
  embedding 同库零新依赖）；
- **接入 Retriever**：`mode="rerank"`——两阶段检索（hybrid 召回 top-20
  → reranker 精排 → top-k），挂进既有门面（第六种 mode）；
- **评估矩阵扩展**：eval/run_eval.py 跑 chapter×{vector, hybrid, rerank}
  对比（同考卷 45 条铁律不变，只能加列），回答"rerank 带来多少 Recall/MRR
  提升"——阶段 1 评估器的最后收官；
- 显存预算：Mac 本地推理，2GB 模型 int8 可跑（CrossEncoder 短输入对）。

### 施工顺序（按价值依赖）

1. **引用校验器**（最小成本最大红线价值，无新依赖）
2. **MCP server**（协议手写 + 注册表复用）
3. **Rerank + 评估**（需下载 2GB 模型，最后做）

## 三、施工步骤

1. core/agent/citation_guard.py：出处抽取/章名匹配/引文滑动窗口匹配
   → tests（真实断卦回答样本回放 + 合成幻觉样本必须被抓住）
2. skills liuyao_duan.yaml + orchestrator：verify 节点接入；档案
   citations_verified 字段（db models 加列）；前端引用区显示核验标记
3. scripts/mcp_server.py：stdio JSON-RPC 协议壳 + 注册表复用 →
   tests（纯函数协议层 + 手动 echo 集成测试说明）
4. core/rag/rerank.py：CrossEncoder 封装（懒加载，协议与 Embedder 同款）
   → Retriever 增 mode="rerank" → tests（FakeReranker 注入）
5. eval/run_eval.py：跑 chapter×{vector, hybrid, rerank} → 报告对比段
6. 各 smoke：mcp echo 测试 / rerank 真实查询对比 / 校验器对阶段 6
   三个真档案回放
7. 更新 TODO / 存档 / 架构文档

新依赖：无（CrossEncoder 走 sentence-transformers；MCP 零依赖手写）。
模型下载：bge-reranker-v2-m3 约 2GB（首次评估时下载）。

## 四、验收标准

- 引用校验器：阶段 6 真实档案（#4/5/6）回放——声称的引用逐条给出
  pass/warn；合成幻觉（编造章名/编引文）100% 被 warn
- MCP server：initialize → tools/list（3 工具 schema 正确）→ tools/call
  （检索/排盘真调用成功）——用最小 Python 客户端脚本走通全流程
- Rerank：同考卷评估，rerank vs hybrid 的 Recall@5/MRR 对比出数；
  全套测试绿

## 学习点（预埋）

- MCP 协议本质 = JSON-RPC 2.0 的工具约定（initialize/manifest/call
  三步）——手写一遍后，任何 MCP server 都不再是黑盒
- 幻觉抑制的层次：prompt 要求（软）→ 事后校验（硬数据）→ 前置
  过滤（贵）——v1 取前两层，"标注不拦截"是校验系统的成熟形态
- 两阶段检索（召回+精排）是 RAG 调优的标准范式——本项目的评估框架
  （考卷/指标/矩阵）让"调优值不值"变成可回答的问题
