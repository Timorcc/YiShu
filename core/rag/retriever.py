"""检索门面：查询文本 → top-k 带出处（阶段1 · 任务#6/#7）。

设计文档：docs/模块设计/06-检索search.md、07-混合检索bm25-rrf.md。

为什么需要门面（而不是调用方直接用 VectorStore）：
- 纪律必须统一收口，散落在调用方必漏：
  ① 查询侧 embedding 必须 is_query=True（bge 指令前缀——这行错了整库
    语义错位且无报错，测试锁死）；
  ② 出处格式统一（"《增删卜易》卷之三·求财章第六十八"），CLI 展示与
    #9 评估报告同源；
- 检索旋钮（k / where / 策略 / mode）收进一个入口：#9 评估器、阶段3
  Agent 都从这里复用。

三种检索方式（mode 参数——#9 评估矩阵"检索方式"维度的自变量）：
- vector  纯语义近邻（bge 向量）：模糊/口语查询强，专名字面弱
- bm25    纯字面匹配（bigram BM25）：卦名/干支/人名精配，改写弱
- hybrid  两路召回 → RRF 融合（排名融合，免分数归一化）
"""

from dataclasses import dataclass

from core.rag.bm25 import BM25Index
from core.rag.fusion import rrf_fuse
from core.rag.vector_store import Hit, VectorStore

# hybrid 模式两路各自的召回深度（融合池比最终 k 大，保证融合有选择余地）
FUSION_POOL = 20


@dataclass
class RetrievedChunk:
    """检索结果的展示单元：hit（#5 契约）+ 人类可读出处。"""

    hit: Hit
    citation: str  # "《增删卜易》卷之三·求财章第六十八"

    def __str__(self) -> str:  # CLI 直接 print 的单行格式
        kind = "卦例" if self.hit.metadata.get("is_case") else "正文"
        sim = f"{self.hit.similarity:.2f}"
        preview = self.hit.text.replace("\n", " ")[:60]
        return f"{sim} {self.citation} | {kind} | {preview}…"


def build_citation(metadata: dict) -> str:
    """元数据 → 出处字符串。缺层降级（juan/chapter 为空串时跳过该层）。

    #9 评估报告与 CLI 共用本函数——出处展示只有这一个事实源。
    """
    book = metadata.get("book", "")
    parts = [f"《{book}》"] if book else []
    if metadata.get("juan"):
        parts.append(metadata["juan"])
    if metadata.get("chapter"):
        parts.append(metadata["chapter"])
    return "·".join(parts) if parts else metadata.get("chunk_id", "")


class Retriever:
    """检索门面：search(query, k, where, mode) → list[RetrievedChunk]。

    mode: "vector" | "bm25" | "hybrid" | "rerank"。
    - 前三种见模块 docstring；
    - rerank（阶段7）：两阶段检索——hybrid 召回 FUSION_POOL 条 →
      CrossEncoder 对 (query, doc) 精排 → top-k。Reranker 构造注入
      （懒加载 2GB 模型；测试传 FakeReranker）。
    BM25 索引懒构建（首次 bm25/hybrid/rerank 检索时建，秒级）。
    """

    def __init__(self, embedder, store: VectorStore, reranker=None) -> None:
        self._embedder = embedder
        self._store = store
        self._bm25: BM25Index | None = None
        self._reranker = reranker  # None 时 mode="rerank" 报错（显式注入才有）

    def search(
        self,
        query: str,
        k: int = 5,
        where: dict | None = None,
        mode: str = "hybrid",
    ) -> list[RetrievedChunk]:
        if not query.strip() or k <= 0:
            return []
        if mode == "vector":
            hits = self._vector_hits(query, k, where)
        elif mode == "bm25":
            hits = self._bm25_hits(query, k, where)
        elif mode == "hybrid":
            hits = self._hybrid_hits(query, k, where)
        elif mode == "rerank":
            hits = self._rerank_hits(query, k, where)
        else:
            raise ValueError(f"未知检索方式: {mode}（可选 vector/bm25/hybrid/rerank）")
        # 纪律 ②：出处格式同源
        return [RetrievedChunk(hit=h, citation=build_citation(h.metadata)) for h in hits]

    @property
    def strategy(self) -> str:
        return self._store.strategy.value

    # ------------------------------------------------------------ 三种方式

    def _vector_hits(self, query: str, k: int, where: dict | None) -> list[Hit]:
        # 纪律 ①：查询侧前缀。is_query=True 在这里统一，调用方无法漏。
        embedding = self._embedder.embed([query], is_query=True)[0]
        return self._store.query(embedding, k=k, where=where)

    def _bm25_hits(self, query: str, k: int, where: dict | None) -> list[Hit]:
        index = self._ensure_bm25()
        ranked = index.search(query, k=k, where=where)  # [(chunk_id, bm25分)]
        if not ranked:
            return []
        # Hit.similarity 语义：bm25 分无界，不可比 cosine——跨模式比较
        # 由 #9 评估负责（这里分数只做该模式内的排序展示）
        return [
            Hit(chunk_id=chunk_id, text=self._store_text(chunk_id), similarity=float(score), metadata=self._store_meta(chunk_id))
            for chunk_id, score in ranked
        ]

    def _hybrid_hits(self, query: str, k: int, where: dict | None) -> list[Hit]:
        """两路各取 FUSION_POOL → RRF 融合 → 截 k → 回查元数据拼 Hit。"""
        vec_ranking = [h.chunk_id for h in self._vector_hits(query, FUSION_POOL, where)]
        bm25_ranking = [chunk_id for chunk_id, _ in self._ensure_bm25().search(query, k=FUSION_POOL, where=where)]
        fused = rrf_fuse([vec_ranking, bm25_ranking])[:k]
        out: list[Hit] = []
        for chunk_id, fused_score in fused:
            out.append(
                Hit(
                    chunk_id=chunk_id,
                    text=self._store_text(chunk_id),
                    similarity=fused_score,  # RRF 融合分（排名域，非 cosine）
                    metadata=self._store_meta(chunk_id),
                )
            )
        return out

    def _rerank_hits(self, query: str, k: int, where: dict | None) -> list[Hit]:
        """两阶段检索：hybrid 召回 FUSION_POOL → CrossEncoder 精排 top-k。"""
        if self._reranker is None:
            raise ValueError("mode='rerank' 需要注入 Reranker（构造参数）")
        pool = self._hybrid_hits(query, FUSION_POOL, where)
        if not pool:
            return []
        ranked = self._reranker.rerank(query, [h.text for h in pool], top_k=k)
        return [
            Hit(
                chunk_id=pool[idx].chunk_id,
                text=pool[idx].text,
                similarity=float(score),  # CrossEncoder 分数域（0~1 sigmoid）
                metadata=pool[idx].metadata,
            )
            for idx, score in ranked
        ]

    # ------------------------------------------------------------ 支撑

    def _ensure_bm25(self) -> BM25Index:
        """懒构建 BM25 索引：与 Chroma 同源分片（chunk_id 对齐，融合前提）。"""
        if self._bm25 is None:
            # 全量拉取（get() 无过滤）——1267 分片秒级
            res = self._store.get_all()
            self._bm25 = BM25Index(docs=[(chunk_id, text, meta) for chunk_id, text, meta in res])
        return self._bm25

    def _store_text(self, chunk_id: str) -> str:
        res = self._store.get_texts([chunk_id])
        return res[0] if res else ""

    def _store_meta(self, chunk_id: str) -> dict:
        res = self._store.get_metadatas([chunk_id])
        return res[0] if res else {}
