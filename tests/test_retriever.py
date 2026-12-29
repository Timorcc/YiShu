"""Retriever 测试：门面纪律的协议锁（is_query / 出处 / 过滤透传）。

手法与 test_vector_store 相同（EphemeralClient + collection 后缀隔离 +
2 维假向量），新增记录型 FakeEmbedder——断言门面对查询侧 embed 的
is_query=True 传参（漏了整库语义错位且无报错，必须测试锁死）。
"""

import chromadb

from core.corpus.models import ChunkStrategy, CorpusChunk, School, SectionRef
from core.rag.retriever import Retriever, build_citation
from core.rag.vector_store import VectorStore

_SEQ = 0


def make_store(strategy=ChunkStrategy.CHAPTER):
    global _SEQ
    _SEQ += 1
    client = chromadb.EphemeralClient()
    return VectorStore(client=client, strategy=strategy, collection_suffix=f"-r{_SEQ}")


class RecordingEmbedder:
    """记录型假向量器：向量按内容首字定方向；记录每次 embed 的 is_query。"""

    def __init__(self) -> None:
        self.calls: list[tuple[list[str], bool]] = []

    def embed(self, texts, *, is_query=False):
        self.calls.append((list(texts), is_query))
        return [[1.0, 0.0] if t.startswith(("财", "求")) else [0.0, 1.0] for t in texts]


def make_chunk(cid: str, text: str, **over) -> CorpusChunk:
    base = dict(
        chunk_id=cid,
        text=text,
        school=School.LIUYAO,
        strategy=ChunkStrategy.CHAPTER,
        section=SectionRef(book="增删卜易", juan="卷之三", chapter="求财章第六十八", para_no=1),
        category="求财",
        line_span=(10, 20),
    )
    base.update(over)
    return CorpusChunk(**base)


def test_search_passes_is_query_true():
    """协议锁：门面对查询的 embed 调用必须 is_query=True。"""
    embedder = RecordingEmbedder()
    store = make_store()
    store.upsert([make_chunk("a", "财爻持世")], [[1.0, 0.0]])
    retriever = Retriever(embedder, store)
    retriever.search("求财之法", k=1)
    assert embedder.calls, "未调用 embed"
    assert embedder.calls[-1][1] is True, "查询侧 is_query 必须 True（bge 前缀纪律）"


def test_search_returns_citation_and_ranking():
    """检索结果带统一出处格式，且按相似度降序。"""
    embedder = RecordingEmbedder()
    store = make_store()
    store.upsert(
        [make_chunk("near", "财爻持世"), make_chunk("far", "官鬼发动")],
        [[1.0, 0.0], [0.0, 1.0]],
    )
    retriever = Retriever(embedder, store)
    results = retriever.search("求财", k=2)
    assert [r.hit.chunk_id for r in results] == ["near", "far"]
    assert results[0].citation == "《增删卜易》·卷之三·求财章第六十八"
    assert results[0].hit.similarity > results[1].hit.similarity


def test_citation_degrades_gracefully():
    """出处降级：juan/chapter 空时跳层，不全空。"""
    assert build_citation({"book": "增删卜易", "juan": "", "chapter": ""}) == "《增删卜易》"
    assert build_citation({"book": "增删卜易", "juan": "卷之一", "chapter": ""}) == "《增删卜易》·卷之一"
    assert build_citation({}) == ""  # 全空 → 空（CLI 不会遇到，防御）


def test_search_where_passthrough():
    """过滤透传：where 只影响结果集。"""
    embedder = RecordingEmbedder()
    store = make_store()
    store.upsert(
        [make_chunk("q1", "财爻持世", category="求财"), make_chunk("q2", "财爻两现", category="求名")],
        [[1.0, 0.0], [1.0, 0.0]],
    )
    retriever = Retriever(embedder, store)
    hits = retriever.search("求财", k=5, where={"category": "求财"})
    assert [r.hit.chunk_id for r in hits] == ["q1"]


def test_search_is_case_filter():
    embedder = RecordingEmbedder()
    store = make_store()
    store.upsert(
        [make_chunk("c1", "财爻持世", is_case=True), make_chunk("c2", "财爻两现", is_case=False)],
        [[1.0, 0.0], [1.0, 0.0]],
    )
    retriever = Retriever(embedder, store)
    hits = retriever.search("求财", k=5, where={"is_case": True})
    assert [r.hit.chunk_id for r in hits] == ["c1"]


def test_search_edge_cases():
    embedder = RecordingEmbedder()
    retriever = Retriever(embedder, make_store())
    assert retriever.search("", k=3) == []  # 空查询
    assert retriever.search("   ", k=3) == []
    assert retriever.search("求财", k=0) == []  # k<=0
    empty_hits = retriever.search("求财", k=3)  # 空库
    assert empty_hits == []


def test_str_format():
    """__str__：相似度 + 出处 + 卦例标记 + 摘要（CLI 单行格式）。"""
    embedder = RecordingEmbedder()
    store = make_store()
    store.upsert([make_chunk("a", "财爻持世", is_case=True)], [[1.0, 0.0]])
    rc = Retriever(embedder, store).search("求财", k=1)[0]
    line = str(rc)
    assert "《增删卜易》" in line and "卦例" in line
    assert "1.00" in line or "0." in line  # 相似度按两位小数展示


def test_strategy_property():
    embedder = RecordingEmbedder()
    retriever = Retriever(embedder, make_store(ChunkStrategy.FIXED))
    assert retriever.strategy == "fixed"
