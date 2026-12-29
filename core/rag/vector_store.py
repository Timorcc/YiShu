"""向量库封装：CorpusChunk ↔ Chroma 的薄适配层（阶段1 · 任务#5）。

设计文档：docs/模块设计/05-入库ingest.md。

为什么薄封装而不是直接用 client：
- 调用方（#6 检索 / #7 混合 / #9 评估）只该知道业务语义
  （upsert/query/过滤/计数），不该知道 Chroma 的 collection 命名、
  metadata 类型限制、distance→相似度换算——这些实现细节集中在这层；
- 将来平移 pgvector/Milvus 时只换本文件实现，调用方零改动
  （存储层抽象是架构分层原则 2 的落地）。

四个实现决策（都与真实约束对应，详见设计文档）：
1. 每策略一个 collection（yishu-zengshanbuyi-{strategy}）——chunk_id 是
   策略无关的，同一 collection 里 fixed 与 chapter 的同 id 分片会互相
   upsert 覆盖静默丢数据，分 collection 各自合法（id 冲突的解药）；
2. metadata 扁平化：Chroma 只接受 str/int/float/bool（嵌套 dict/None/元组
   都会报错），SectionRef/line_span 拍平成标量字段；
3. upsert 幂等：评估期反复重入库不产生重复向量（"chunk_id 定稿后不变"
   契约的兑现）；
4. collection 显式指定 cosine 度量——归一化向量下 L2/cosine/点积排序等价，
   选 cosine 只因分数可读：similarity = 1 - distance，检索结果能直接
   展示"相似度 0.83"。
"""
from dataclasses import dataclass

from core.config import Settings
from core.corpus.models import ChunkStrategy, CorpusChunk


@dataclass
class Hit:
    """检索命中：文本 + 出处元数据 + 可读相似度。"""

    chunk_id: str
    text: str
    similarity: float  # 1 − cosine distance，可直接展示
    metadata: dict  # 扁平元数据（book/juan/chapter/category/is_case/…）


class VectorStore:
    """单策略 collection 的五个业务动作（client 细节不外泄）。

    collection_suffix：测试隔离用（同一进程内多个 EphemeralClient 共享
    底层存储，不同后缀的 collection 名互不可见）——生产传 None。
    """

    def __init__(self, client, strategy: ChunkStrategy, collection_suffix: str = "") -> None:
        self._client = client
        self._strategy = strategy
        # get_or_create：与 upsert 配套的幂等（首次建、重跑复用）；
        # cosine 度量显式声明（默认是 l2，虽然归一化下排序等价，但分数语义不同）
        self._collection_name = f"yishu-zengshanbuyi-{strategy.value}{collection_suffix}"
        self._collection = client.get_or_create_collection(
            name=self._collection_name,
            metadata={"hnsw:space": "cosine"},
        )

    # ------------------------------------------------------------ 写入

    def upsert(self, chunks: list[CorpusChunk], embeddings: list[list[float]]) -> None:
        """幂等写入：id 已存在则整条覆盖（评估期反复重建的地基）。"""
        if len(chunks) != len(embeddings):
            raise ValueError(f"分片 {len(chunks)} 条与向量 {len(embeddings)} 条不齐")
        if not chunks:
            return
        self._collection.upsert(
            ids=[c.chunk_id for c in chunks],
            embeddings=embeddings,
            documents=[c.text for c in chunks],
            metadatas=[_flatten(c) for c in chunks],
        )

    def clear(self) -> None:
        """清空 collection（--rebuild 用）。"""
        self._client.delete_collection(self._collection_name)
        self._collection = self._client.get_or_create_collection(
            name=self._collection_name,
            metadata={"hnsw:space": "cosine"},
        )

    # ------------------------------------------------------------ 查询

    def query(self, embedding: list[float], k: int = 5, where: dict | None = None) -> list[Hit]:
        """top-k 相似检索，可带元数据过滤。

        调用方传裸 dict（{"category": "求财", "is_case": True}）；
        多条件自动组合成 Chroma 的 $and 方言（1.x 要求显式组合，裸 dict
        只接受单条件——方言差异收在存储层，调用方无感）。
        """
        if k <= 0:
            return []
        chroma_where = _to_chroma_where(where)
        res = self._collection.query(query_embeddings=[embedding], n_results=k, where=chroma_where)
        hits: list[Hit] = []
        for chunk_id, text, dist, meta in zip(
            res["ids"][0], res["documents"][0], res["distances"][0], res["metadatas"][0]
        ):
            hits.append(
                Hit(
                    chunk_id=chunk_id,
                    text=text,
                    similarity=1.0 - float(dist),  # cosine：distance = 1 − 相似度
                    metadata=dict(meta) if meta else {},
                )
            )
        return hits

    def count(self) -> int:
        return self._collection.count()

    # ------------------------------------------------------------ 回查（BM25/融合路径用）

    def get_all(self) -> list[tuple[str, str, dict]]:
        """全量 (chunk_id, text, metadata)——BM25 索引构建（与 Chroma 同源）。"""
        res = self._collection.get()
        metas = res.get("metadatas") or []
        return [
            (chunk_id, text, dict(meta) if meta else {})
            for chunk_id, text, meta in zip(res["ids"], res["documents"], metas)
        ]

    def get_texts(self, ids: list[str]) -> list[str]:
        """按 id 回查文本（融合结果拼 Hit 用）。"""
        res = self._collection.get(ids=ids)
        return list(res["documents"])

    def get_metadatas(self, ids: list[str]) -> list[dict]:
        """按 id 回查元数据。"""
        res = self._collection.get(ids=ids)
        return [dict(m) if m else {} for m in (res.get("metadatas") or [])]

    @property
    def strategy(self) -> ChunkStrategy:
        return self._strategy


def _to_chroma_where(where: dict | None) -> dict | None:
    """裸多条件 dict → Chroma where 方言。

    {"category": "求财"}                      → 原样（单条件 Chroma 接受裸 dict）
    {"category": "求财", "is_case": True}      → {"$and": [{"category": "求财"}, {"is_case": True}]}
    （P-007：Chroma 1.x 多条件必须显式 $and 组合，否则 ValueError）
    """
    if not where:
        return None
    if len(where) == 1:
        return dict(where)
    return {"$and": [{k: v} for k, v in where.items()]}


def _flatten(chunk: CorpusChunk) -> dict:
    """CorpusChunk → Chroma metadata：嵌套结构拍平成标量（类型约束）。

    line_span 拆 line_start/line_end：元组不被 Chroma 接受，且拆开后可做
    数值范围过滤（如只看 L1000 之后的分片）。
    """
    meta: dict = {
        "school": chunk.school.value,
        "strategy": chunk.strategy.value,
        "book": chunk.section.book,
        "juan": chunk.section.juan or "",
        "chapter": chunk.section.chapter or "",
        "para_no": chunk.section.para_no or 0,
        "category": chunk.category or "",  # None 不被接受；空串=未标注
        "is_case": chunk.is_case,
        "is_annotation": chunk.is_annotation,
    }
    if chunk.line_span is not None:
        meta["line_start"], meta["line_end"] = chunk.line_span
    return meta


def build_vector_store(settings: Settings, strategy: ChunkStrategy, client=None) -> VectorStore:
    """配置 → 构造（与 build_embedder 同款工厂分发）。

    client 注入：生产走 PersistentClient（落盘 settings.chroma_dir），
    测试注入 EphemeralClient（内存态，离线且不污染磁盘）。
    """
    if client is None:
        import chromadb

        client = chromadb.PersistentClient(path=settings.chroma_dir)
    return VectorStore(client=client, strategy=strategy)
