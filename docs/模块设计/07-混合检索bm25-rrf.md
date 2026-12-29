# 07 · 混合检索：BM25 + RRF（阶段1 · 任务#7）

> 状态：✅ 已完成并验收（2026-12-26）。本文件为设计存档，实测结果见文末。
> 前置侦察（2026-12-26 实测）：纯向量在字面精确查询上的盲区已量化——
> "泽地萃卦"召回泽天夬（0.49）、"未月癸亥日"召回丑月庚申日（0.58）、
> "野鹤老人"召回"野鹤曰"（0.42）、"旬空月破"召回旬空章空亡表（0.52），
> **4/5 的 top1 不含查询原词**。语义近邻 ≠ 字面命中。

## 一、为什么这一步、解决什么问题

**两种检索是互补的，不是竞争的**：

- 向量检索：语义近邻（"求财易得" ↔ "妻财持世旺相"），但**低频专名/
  卦名/干支**上只见模糊的语义氛围——bge 没见过"癸亥"和"癸巳"该精确区分；
- BM25：词频×逆文档频的**字面匹配**（TF-IDF 家族），"未月癸亥日"要求
  文档里真有"癸亥"——低频词权重被 IDF 自动放大，正是向量盲区的主场；
  但它不懂同义改写（"妻财持世"搜不到"财爻持世"）。

**RRF（Reciprocal Rank Fusion）把两路召回融合**：不看分数只看排名——
每路给文档一个排名 r，融合分 = Σ 1/(k + r)，k=60（论文默认，平滑用）。
为什么用 RRF 而不是分数加权：向量给余弦（0~1）、BM25 给无界 BM25 分，
**两种分数不同尺度不可直接加**；RRF 只用排名，天然免归一化——这是它
在工程界胜过加权融合的真实原因。

手写实现（不引 rank-bm25/LangChain）：BM25 公式手写 + RRF 三行核心逻辑，
原理吃透后再拿 rank-bm25 对拍验证（学习项目本意）。

## 二、设计决策

### 1. 中文分词：字 + 二元组（bigram），不引分词库

BM25 需要"词"，但中文没有空格。引 jieba？——**不**：术数语料里 jieba
的通用词表会把"用神""妻财"切碎或把"甲子旬中戌亥空"整句当词，不可控。
用 **bigram 切分**（领域无关、零依赖、对短查询友好）：

```
"泽地萃卦" → [泽地, 地萃, 萃卦]          二元滑窗
"未月癸亥日" → [未月, 月癸, 癸亥, 亥日]
```

bigram 让"癸亥"成为可精配的 token，正是本任务要救的查询形态。
（jieba 对照可作后续实验维度，不进本步。）

### 2. BM25 索引：内存构建，按策略持有

语料 1267 分片全量索引秒级构建（词表~万级），Retriever 构造时从 Chroma
取全部 chunk（id/text/metadata）建倒排——**BM25 与向量共用同一分片集合**，
RRF 融合才有共同文档空间。每策略一个 BM25Index。

BM25 参数：k1=1.5, b=0.75（标准值，公式 Robertson-Sparck Jones 变体）。

### 3. 融合挂进 Retriever 门面（mode 参数）

```python
class Retriever:
    def search(self, query, k=5, where=None, mode="hybrid") -> list[RetrievedChunk]
    # mode: "vector"（纯向量，现状）| "bm25"（纯字面）| "hybrid"（RRF 融合）
```

hybrid 流程：两路各召回 top-20 → RRF 融合 → 截 k。**两路都用同一个 where
过滤**（BM25 索引里带元数据，先滤后检——语义公平：过滤不偏袒任何一路）。

### 4. 接口

```python
# core/rag/bm25.py
class BM25Index:
    """手写 BM25：bigram 切分，k1=1.5 b=0.75。内存倒排，与 Chroma 同源分片。"""
    def __init__(self, docs: list[tuple[str, dict]], k1=1.5, b=0.75)  # (chunk_id, text) + metadata
    def search(self, query: str, k: int = 20, where: dict | None = None) -> list[tuple[str, float]]

def bigram_tokens(text: str) -> list[str]

# core/rag/fusion.py
def rrf_fuse(rankings: list[list[str]], k: int = 60) -> list[tuple[str, float]]
    # rankings: 各路的 chunk_id 有序列表；返回融合排名。核心 = Σ 1/(k + rank)

# search.py CLI 增加
--mode vector|bm25|hybrid （默认 hybrid——主力形态）
```

## 三、施工步骤

1. core/rag/bm25.py：bigram 切分 + 倒排 + BM25 评分（手写公式）
2. core/rag/fusion.py：RRF（三行核心 + 排名合并）
3. Retriever 扩展 mode 参数（vector/bm25/hybrid 分支；bm25 路的
   is_query 纪律不存在——它不走向量，无前缀问题）
4. tests/test_bm25.py：手工小语料验证 IDF 行为（低频词权重高）、
   bigram 切分、where 过滤、k 截断
   tests/test_fusion.py：RRF 手算对照（两路排名融合的可算样例）、
   单路退化、空路
   test_retriever 扩展：mode=hybrid 两路确实参与、mode=bm25 无向量调用
5. search.py CLI 加 --mode；实跑侦察的 5 个盲区查询——验收即"4/5 精确
   出现否 → hybrid 后精确出现是"
6. 更新 TODO/存档

## 四、验收（按任务表"混合 vs 纯向量对比"）

- 侦察 5 查询（泽地萃卦/未月癸亥日/李我平曰/野鹤老人/旬空月破）：
  vector vs hybrid 的 top1 精确命中率对比——**盲区查询被救回**；
- 语义查询（用神两现/求财）不回退：hybrid 的语义类查询结果与 vector
  相近（RRF 保两路共识，不该丢语义优势）；
- 全套测试绿 + rank-bm25 对拍（可选，dev 依赖不进运行时）。

## 学习点（预埋）

- 两种检索的互补本质：稠密向量=语义泛化（模糊查询）、稀疏 BM25=字面
  精确（专名查询）——检索系统的"两条腿"，单腿都有盲区
- RRF 只用排名不用分数：跨尺度融合的工程智慧（分数归一化是个深坑，
  排名是唯一公平语言）
- 中文 bigram：领域语料上不依赖通用分词器的稳妥解——通用词表对领域
  术语不可控，字符级滑窗反而稳
- 评估矩阵自变量就位：#9 将跑 策略×检索方式 全矩阵

## 实测结果（2026-12-26 验收）

5 个盲区查询（侦察的 vector 弱项）× 3 mode 的 top1 精确命中率：

| 查询 | vector | bm25 | hybrid |
|---|---|---|---|
| 泽地萃卦 | ✗ | ✓ | ✗（top1 含"泽地萃"但非最优解，见 P-008） |
| 未月癸亥日 | ✗ | ✓ | ✓ |
| 李我平曰 | ✓ | ✓ | ✓ |
| 野鹤老人 | ✓ | ✓ | ✓ |
| 旬空月破 | ✗ | ✓ | ✓ |
| **合计** | **2/5** | **5/5** | **4/5** |

- **BM25 完全兑现设计假设**：字面精配 5/5 全胜，专名断崖式分数差
  （泽地萃卦 top1=11.51 → 杂音 4.40）——IDF 放大低频词的教科书行为
- **hybrid 4/5**：比 vector 2/5 大幅改善；唯一"失败"的泽地萃卦实为
  双路共识把"两路都第二"的卦象图讲解段顶到第一（它确实含泽地萃、
  语义相关）——RRF 正确行为，非 bug（P-008 完整分析）
- **语义查询不回退**：用神两现/求财类查询 hybrid 结果与 vector 相近
  （两现章第一），融合没丢语义优势
- **词面硬约束**（P-008 修复）：BM25 候选必须含判别性 token（df<50%）
  之一，超高频 token（"卦"≈停用词）只评分不约束——BM25 从 4/5 → 5/5
- 分数域差异如实记录：hybrid 的 similarity 是 RRF 融合分（~0.03 量级），
  与 cosine（~0.7）不可比——跨 mode 对比由 #9 统一口径

产出：core/rag/bm25.py（手写 BM25 + bigram + 词面硬约束）/
core/rag/fusion.py（RRF 三行核心）/ retriever.py 扩 mode（vector/bm25/hybrid，
BM25 懒构建）/ vector_store.py 增 get_all/get_texts/get_metadatas 回查 /
tests/test_bm25.py（8）+ test_fusion.py（5）——全套 **85 测试绿**，
P-008 入问题记录
