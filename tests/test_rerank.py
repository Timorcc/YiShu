"""Rerank 测试：FakeReranker 注入（不下载 2GB 模型）+ Retriever 集成。"""

import chromadb
import pytest

from core.corpus.models import ChunkStrategy, CorpusChunk, SectionRef
from core.rag.rerank import Reranker
from core.rag.retriever import Retriever
from core.rag.vector_store import VectorStore

_SEQ = 0


class UniformEmbedder:
    """所有文本同向量——召回池顺序不干扰精排断言（精排才是被测对象）。"""

    def embed(self, texts, *, is_query=False):
        return [[1.0, 0.0] for _ in texts]


def make_store():
    global _SEQ
    _SEQ += 1
    client = chromadb.EphemeralClient()
    return VectorStore(client=client, strategy=ChunkStrategy.CHAPTER, collection_suffix=f"-rr{_SEQ}")


class FakeReranker:
    """可控假精排器：按"文档里是否含标记词"给分——分数语义可预测。"""

    def __init__(self, good_word: str) -> None:
        self.good_word = good_word
        self.calls: list[tuple[str, list[str]]] = []

    def rerank(self, query, documents, *, top_k=None):
        self.calls.append((query, list(documents)))
        scored = [
            (i, (1.0 if self.good_word in doc else 0.1))
            for i, doc in enumerate(documents)
        ]
        scored.sort(key=lambda kv: -kv[1])
        return scored[:top_k] if top_k else scored


# ---------------------------------------------------------------- Reranker 本体


def test_reranker_with_injected_model():
    class FakeModel:
        def predict(self, pairs):
            # 分数 = 文档包含 query 关键词的比例（可预期）
            return [float(sum(1 for w in query if w in doc) / max(1, len(query))) for query, doc in pairs]

    r = Reranker(model=FakeModel())
    ranked = r.rerank("财", ["求财卦", "疾病卦", "财爻持世"], top_k=2)
    assert ranked[0][1] >= ranked[1][1]  # 降序
    assert {i for i, _ in ranked} <= {0, 1, 2}
    # top_k=2 只回 2 条
    assert len(ranked) == 2


def test_reranker_lazy_model_not_loaded():
    """构造不加载真模型（懒加载纪律：2GB 不许 import 就拖起）。"""
    r = Reranker()
    assert r._model is None


# ---------------------------------------------------------------- Retriever 集成


def _seed(store: VectorStore) -> None:
    chunks = [
        CorpusChunk(chunk_id="c1", text="财爻持世，求财易得，妻财旺相。", strategy=ChunkStrategy.CHAPTER, section=SectionRef(book="增删卜易", chapter="求财章第六十八", juan="卷之三"), category="求财"),
        CorpusChunk(chunk_id="c2", text="占病以子孙为用神，忌神旺则病重。", strategy=ChunkStrategy.CHAPTER, section=SectionRef(book="增删卜易", chapter="疾病章第九十九", juan="卷之四"), category="疾病"),
        CorpusChunk(chunk_id="c3", text="财爻持世发动，求财吉断。", strategy=ChunkStrategy.CHAPTER, section=SectionRef(book="增删卜易", chapter="求财章第六十八", juan="卷之三"), category="求财"),
    ]
    store.upsert(chunks, [[1.0, 0.0]] * 3)


def test_retriever_rerank_mode_reorders():
    """rerank 模式：召回池 → 精排把含标记词的顶上去。"""
    store = make_store()
    _seed(store)
    rr = FakeReranker(good_word="财爻持世")
    r = Retriever(UniformEmbedder(), store, reranker=rr)
    hits = r.search("求财", k=3, mode="rerank")
    # 精排后 top 结果必含"财爻持世"
    assert "财爻持世" in hits[0].hit.text
    # 确实经过了两阶段（召回池 20 → 精排）
    assert rr.calls, "未调用精排器"


def test_rerank_mode_without_reranker_raises():
    store = make_store()
    _seed(store)
    r = Retriever(UniformEmbedder(), store)  # 未注入
    with pytest.raises(ValueError, match="Reranker"):
        r.search("求财", k=3, mode="rerank")
