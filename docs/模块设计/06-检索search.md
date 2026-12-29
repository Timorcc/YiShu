# 06 · 检索 demo search.py（阶段1 · 任务#6）

> 状态：✅ 已完成并全量验收（2026-12-26）。本文件为设计存档，实测结果见文末。
> 前置已就绪：data/chroma 三 collection（fixed 449 / chapter 417 / semantic 401，
> 幂等+元数据过滤验证过）；Embedder 协议（查询侧 is_query=True 加 bge 指令前缀）

## 一、为什么这一步

入库只证明了"数据放得进去、元数据滤得动"（#5 自检是工程验收）；
检索 demo 要证明的是**"语义查得准、出处报得出"**——这是 RAG 面向用户的
第一扇门：用户提问 → 召回相关典籍原文 → 每条结果带《增删卜易》卷/章出处
与相似度。任务表验收就一句话：top-k 带出处。

同时它是 **#9 评估的检索原型**：评估脚本要复用的正是这里沉淀的检索门面
（core/rag/retriever.py）——检索入口只写一次，CLI 和评估器都是它的调用方。
后面 #7 的 BM25+RRF 也挂进同一个门面（策略参数化），评估矩阵的"检索方式"
维度即此展开。

## 二、解决什么问题（三个设计决策）

### 1. 检索门面 Retriever（core/rag/retriever.py，不再让调用方拼装零件）

#5 的 VectorStore.query 已经能查，但调用方每次都要自己 embed(查询) →
query(向量) → 拼出处字符串。这些步骤里藏着两个必须统一的纪律：

- **查询侧必须 is_query=True**（bge 指令前缀）——散落在调用方一定会漏；
- **出处格式统一**："《增删卜易》卷之三·求财章第六十八 · 相似度 0.71"
  从一处函数产出，CLI 展示与 #9 报告一致。

```python
class Retriever:
    """检索门面：查询文本 → top-k 带出处。调用方不碰向量、不碰拼装。"""
    def __init__(self, embedder, store: VectorStore): ...
    def search(self, query: str, k: int = 5, where: dict | None = None) -> list[RetrievedChunk]

@dataclass
class RetrievedChunk:
    hit: Hit                    # chunk_id/text/similarity/metadata（#5 契约）
    citation: str               # "《增删卜易》卷之三·求财章第六十八"
    def __str__(self):           # 带 text 摘要的一行展示（CLI 直接打印）
```

### 2. 三库并查（对比视角默认打开）

同一次查询同时打三个 collection，并排展示——分片策略差异（#4 报告 71.3% vs
43.7% vs 29.9% 卦例完整率）在检索端的体感，一屏看全。这是给用户（你）的
对比实验台，也是 #9 报告"策略×指标"矩阵的雏形。

单库模式保留（--strategy chapter），评估器批量跑时用。

### 3. 过滤参数透传（元数据是阶段1 埋的线，这里收线）

```
--category 求财      → where={"category": "求财"}
--is-case           → where={"is_case": True}
--juan 卷之三        → where={"juan": "卷之三"}
```

这三条就是 models.py 设计时埋的检索价值线：断卦 Agent（阶段3）将来问
"求财章有哪些卦例"这类**结构化问题**，走的就是这条过滤通道而不是纯语义。

## 三、怎么干

### 数据流

```
用户查询 ──→ Retriever.search(query, k, where)
                │ ① embedder.embed([query], is_query=True)   ← 查询侧前缀（协议锁）
                │ ② store.query(向量, k, where)               ← #5 VectorStore
                │ ③ hit → RetrievedChunk（citation 从 metadata 拼）
                ▼
            CLI 并排打印三策略结果（或单库）
```

### CLI（scripts/search.py）

```
uv run python scripts/search.py 财爻持世，求财易得否
uv run python scripts/search.py 用神两现取何为用 --k 5 --strategy chapter
uv run python scripts/search.py 求财卦例 --category 求财 --is-case
```

输出（每条：相似度 + 出处 + 是否卦例 + 文本摘要 60 字）：

```
查询：财爻持世，求财易得否 ── 三策略对比（k=3）
[fixed]    0.72 《增删卜易》卷之三·求财章第六十八 | 方法论
           世遇兄临，必难求望。古以卦身临兄爻，难于求望…
[chapter]  0.71 《增删卜易》卷之三·求财章第六十八 | 卦例
           如酉月戊午日占求财得革卦 …
[semantic] 0.69 …
```

### 测试（tests/test_retriever.py）

复用 #5 的测试手法（EphemeralClient + collection 后缀 + 2 维假向量）+
新增 FakeEmbedder（记录 is_query 传参）：

- **is_query=True 协议锁**：search 内部对查询的 embed 调用必须带
  is_query=True（用记录型假向量器断言）——这行错了整库语义错位，测试锁死
- citation 拼装正确（juan/chapter 空值时的降级格式）
- where 透传（category 过滤生效）
- k=0 / 空查询边界
- 三库并查 helper：三策略结果互不串（各自后缀隔离）

### 验收（任务表："top-k 带出处"）

- demo 实跑 ≥3 个真实查询（求财/用神两现/卦例），每条结果含 书/卷/章/相似度
- 过滤组合（category+is-case）返回全为卦例分片
- is_query=True 有测试锁；全套测试绿

## 学习点（预埋）

- 检索门面是"产品"与"存储"之间唯一通道：门面里统一协议纪律（查询前缀、
  出处格式），散在调用方必漏——#9 评估器和阶段3 Agent 都从这里复用
- 查询侧/文档侧的非对称（bge 指令前缀）贯穿了 embedding→入库→检索三步，
  每步都有测试锁——"容易漏的纪律"要变成"漏了就红"的断言
- top-k 的 k、where 过滤、策略选择都是检索的"旋钮"——参数化收进一个门面，
  对比实验（评估矩阵）才转得动

## 实测结果（2026-12-26 demo 实跑）

三个真实查询全部验收（top-k 带出处）：

1. **"用神两现，取何为用"**（无过滤三策略对比）：三策略全部命中
   "两现章第三十二"（原书专讲此题的章），chapter 相似度最高 0.63——
   章标题+章首方法论聚片的召回优势可见
2. **"求财章有哪些卦例讲财爻持世"**（category=求财 + is_case=True 组合过滤）：
   三策略全部只返回求财章第六十八的卦例分片，chapter 召回的 top1/2 是
   **完整卦例**（占日+卦象排+断文一体，如"如酉月戊午日占求财得革卦…"），
   fixed 召回的是断文段落——#4 卦例完整率差异在检索端的直观呈现
3. **"伏藏之财如何断"**（juan=卷之四 + 单库）：命中囤货卖货章第七十三的
   卦例与正文，出处带卷号正确

**施工中抓出的真问题（P-007）**：Chroma 1.x 多条件 where 必须显式 $and
组合，裸多键 dict 直接 ValueError——#5 自检只用单条件所以没暴露。修复：
`_to_chroma_where` 方言适配收进 VectorStore（调用方继续传裸 dict），
回归测试锁死"两条件同时满足才返回"。方言差异永远收在存储层。

**CLI 同款失误二次出现**（ingest.py 修过的 str→枚举转换在 search.py 又
漏了）——说明"argparse 字符串→枚举"该是 CLI 边界的固定动作，两个脚本
都留了注释。下次新脚本直接带。

产出：core/rag/retriever.py（Retriever 门面 + RetrievedChunk + build_citation）/
scripts/search.py（三库并查 + 过滤参数 CLI）/ tests/test_retriever.py（8 测试，
含 is_query=True 协议锁）/ VectorStore 增 _to_chroma_where（+1 回归测试，
全套 71 绿）
