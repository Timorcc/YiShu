# 05 · 入库 ingest.py（阶段1 · 任务#5）

> 状态：✅ 已完成并全量验收（2026-12-26）。本文件为设计存档，实测结果见文末。
> 新依赖：chromadb（架构文档 v1 定稿技术选型"SQLite + Chroma 起步"，本步兑现；
> 嵌入式库，pip 安装无需起服务，数据落盘 data/chroma/）
> 输入契约已核实：data/chunks_preview/{fixed:449, chapter:417, semantic:401}.jsonl，
> 字段 chunk_id/text/school/strategy/section/category/is_case/is_annotation/token_len/line_span

## 一、为什么这一步

#4 的产出是**文件**（jsonl——分片+元数据的静态契约），但检索需要的是
**可查询的存储**：拿一个查询向量，毫秒级找出最近的 k 个分片并按元数据过滤。
这一步把分片文件变成向量库，补上 RAG 链路"原文→清洗→结构→分片→**入库**→检索"
的倒数第二环。

同时是"向量库"从架构图落进代码的时刻：core/rag/vector_store.py 这个薄封装
将被 #6 检索、#7 混合、#9 评估反复使用——接口设计对了，后面全部白拿；
设计错了，三处返工。

## 二、解决什么问题（五个设计决策）

### 1. 每策略一个 collection（不是一张库打 strategy 标签）

- 评估矩阵要"同一查询分别问三种策略"——分开的 collection 天然隔离，
  查询永远不可能串策略；
- **id 冲突的解药**：chunk_id 约定是 `zengshanbuyi-{order}-{seq}`（策略无关），
  fixed 和 chapter 会产出**同 id 不同内容**的分片（zengshanbuyi-000-01 两边都有）。
  同一 collection 里这叫 id 碰撞（upsert 互相覆盖静默丢数据），分开的 collection
  里各自合法。id 规则不动（#4 已定稿），用 collection 命名空间解决；
- 命名：`yishu-zengshanbuyi-{strategy}`（yishu 前缀防将来多本书混库）。

### 2. 元数据扁平化（Chroma 的类型约束）

Chroma metadata 只接受 str/int/float/bool（嵌套 dict、None、list/tuple 都不行），
而 CorpusChunk.section 是嵌套 SectionRef、line_span 是元组。入库前拍平：

| 契约字段 | Chroma metadata 字段 | 类型 | 检索用途 |
|---|---|---|---|
| school / strategy | school / strategy | str | 派别过滤（阶段2 多书后） |
| category | category | str（None 跳过） | **事类过滤（本步验收主角）** |
| section.book / juan / chapter | book / juan / chapter | str | 出处引用 + 章过滤 |
| section.para_no | para_no | int | 章内分片序 |
| is_case / is_annotation | is_case / is_annotation | bool | "只搜卦例"类查询 |
| line_span | line_start / line_end | int ×2 | 审计追溯（评估报告回原文对账） |

引用出处（"《增删卜易》卷之一·八卦章第一"）由展示层从这些扁平字段拼回。

### 3. 幂等入库（upsert 而非 add）

add 遇已存在 id 的行为随版本摇摆（报错/静默跳过）；upsert = 存在即整条覆盖。
评估期反复调参重入库是常态，**幂等是底线**——这也是"chunk_id 定稿后不再变"
契约的兑现：id 稳定，upsert 才有意义；id 若漂移，重入库变成重复堆积。

### 4. 度量选 cosine + 分数可读化

建 collection 时显式指定 `hnsw:space=cosine`（Chroma 默认 L2）。我们的向量
已归一化，L2/cosine/点积**排序完全等价**（embedding 模块的原理），选 cosine
的唯一理由是分数可读：distance = 1 − 相似度，检索结果能直接展示"相似度 0.83"，
而不是无直观含义的欧氏距离平方。"三种度量等价"的原理兑现为"选好解释的那个"。

### 5. 文档侧 embedding 不加前缀（is_query=False）

入库是文档侧，bge 指令前缀只加查询侧。这一行错了**整个库都要重建**——
#4 semantic 的教训（非对称模型的文档/查询区别是真实的）在这里落地，
测试锁死 is_query=False 传参。

## 三、怎么干

### 数据流

```
data/chunks_preview/{strategy}.jsonl      ← #4 产出（分片契约文件）
        │ 逐行读 → CorpusChunk（模型即校验：字段缺失/类型错当场报错）
        ▼
LocalEmbedder.embed(texts, is_query=False)   ← 文档侧不加前缀，批 64
        ▼
Chroma PersistentClient → data/chroma/
  collection: yishu-zengshanbuyi-{strategy}
  upsert(ids=chunk_id, embeddings, documents=text, metadatas=扁平化)
        ▼
自验输出：计数 == jsonl 行数 + 元数据过滤 demo + top-k 样例带出处
```

### 接口（core/rag/vector_store.py，Chroma 薄封装）

```python
@dataclass
class Hit:
    chunk_id: str
    text: str
    similarity: float    # 1 − cosine distance，可直接展示
    metadata: dict       # 扁平原数据（出处/事类/卦例标记）

class VectorStore:
    """只暴露业务需要的五个动作，client 细节不外泄。"""
    def upsert(self, chunks: list[CorpusChunk], embeddings: list[list[float]]) -> None
    def query(self, embedding: list[float], k: int = 5, where: dict | None = None) -> list[Hit]
    def count(self) -> int
    def clear(self) -> None   # --rebuild 用

def build_vector_store(settings: Settings, strategy: ChunkStrategy,
                       client: chromadb.ClientAPI | None = None) -> VectorStore
    # None → PersistentClient(settings.chroma_dir)，测试注入 EphemeralClient
```

### CLI（scripts/ingest.py）

```
uv run python scripts/ingest.py                 # 默认 --strategy all：三种全入库
uv run python scripts/ingest.py --strategy chapter
uv run python scripts/ingest.py --rebuild       # 先清空 collection 再入库
```

- jsonl 缺失 → 提示"先跑 scripts/chunk_stats.py"（阶段解耦的显式契约）
- 入库后自验（即任务表验收）：① 每 collection 计数 == jsonl 行数
  （449/417/401）；② `where={"category": "求财"}` 过滤查询，返回应全为
  求财章分片；③ 打印 3 条 top-k 样例带出处（"《增删卜易》卷X·XX章 · 相似度0.xx"）

### 测试（tests/test_vector_store.py）

chromadb.EphemeralClient（内存态**真 Chroma**，离线无服务无网络）+ 手工 2 维
归一化假向量（距离可控可算）：
- upsert 幂等：同一批入库两次，计数不变
- 查询按相似度排序正确（构造 [1,0]/[0.94,0.34]/[0,1] 三向量验证次序）
- where 过滤只返回目标元数据（category 过滤）
- is_query=False 断言：入库 embed 调用的 is_query 必须为 False（协议锁）
- 空库查询返回空列表
ingest.py 本身不单测（纯 IO 编排，逻辑都在 VectorStore）。

### 验收标准（按任务表"Chroma 可按元数据过滤"）

- 三 collection 计数 449/417/401 == jsonl 行数
- 重跑 ingest 计数不变（幂等）
- `where={"category": "求财"}` 只返回求财章分片，top-k 带出处可读

## 学习点（预埋）

- 向量库的"入库→过滤→检索"三动作是所有向量库（Chroma/Milvus/pgvector）的
  共同抽象，封一层薄接口，将来平移 pgvector 只换实现不换调用方
- id 稳定 + upsert = 幂等重建，是"可反复实验"的地基；评估矩阵每格都要
  重入库时就知道它的价值
- 归一化向量把度量选择从"数学问题"降为"可读性问题"——好的预处理让后续
  每步都少一个纠结

## 实测结果（2026-12-26 全量跑 scripts/ingest.py）

- 三 collection 计数 449 / 417 / 401 == jsonl 行数 ✓（重跑三次幂等不变 ✓）
- `where={"category": "求财"}` 过滤查询：三种策略 top3 全部命中"求财章第六十八"
  分片，零串类 ✓——任务表验收"Chroma 可按元数据过滤"达成
- 库体积 24MB（data/chroma/，含三策略全部分片 1267 条向量 + 文档 + 元数据）
- **检索质量预览**（同查询"财爻持世，求财易得否？"）：
  chapter 策略命中**完整卦例**（"如酉月戊午日占求财得革卦"+卦象排+断文，
  相似度 0.69~0.71），fixed 命中方法论段落（0.70~0.72），semantic 命中
  散段——#4 的卦例完整率差异已转化为可感知的检索行为差异，评估矩阵
  （#9）将量化它
- 施工中的实现修正：chromadb 1.5.9 的 EphemeralClient 非单例但**进程内
  共享底层存储**——测试隔离用 collection 名后缀（VectorStore.collection_suffix）
  而非多 client；CLI 单策略路径漏了 str→枚举转换（AttributeError 当场暴露）

产出：core/rag/vector_store.py（VectorStore 薄封装 + _flatten + 工厂）/
scripts/ingest.py（CLI：--strategy/--rebuild + 自检）/
tests/test_vector_store.py（11 测试，全套 62 绿）/ data/chroma/（三 collection）
