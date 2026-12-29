"""VectorStore 测试：内存态真 Chroma（EphemeralClient）+ 手工 2 维假向量。

离线、无网络、不落盘（data/chroma 不被测试污染）。假向量长度 2、已归一化，
距离/次序全部可手算——验证的是 VectorStore 的行为，不是 Chroma 本身。
"""

import chromadb
import pytest

from core.config import Settings
from core.corpus.models import ChunkStrategy, CorpusChunk, School, SectionRef
from core.rag.vector_store import Hit, VectorStore, build_vector_store, _flatten


_TEST_SEQ = 0


def make_store(strategy=ChunkStrategy.CHAPTER):
    # chromadb 1.x：同一进程内多个 EphemeralClient 共享底层存储——
    # 测试间用唯一 collection 后缀隔离（VectorStore.collection_suffix）
    global _TEST_SEQ
    _TEST_SEQ += 1
    client = chromadb.EphemeralClient()
    return VectorStore(client=client, strategy=strategy, collection_suffix=f"-t{_TEST_SEQ}")


def make_chunk(cid: str, text: str = "财爻持世。", **meta_over) -> CorpusChunk:
    base = dict(
        chunk_id=cid,
        text=text,
        school=School.LIUYAO,
        strategy=ChunkStrategy.CHAPTER,
        section=SectionRef(book="增删卜易", juan="卷之一", chapter="求财章第八十二", para_no=1),
        category="求财",
        line_span=(10, 20),
    )
    base.update(meta_over)  # 显式覆盖优先，避免构造函数收双份
    return CorpusChunk(**base)


VEC_A = [1.0, 0.0]  # 与查询同向：distance 0 → similarity 1.0
VEC_B = [0.94, 0.34]  # 与查询夹角小：相似度较高
VEC_C = [0.0, 1.0]  # 与查询正交：distance 1 → similarity 0.0


def test_upsert_idempotent():
    """幂等：同批入库两次，计数不变（评估期反复重建的地基）。"""
    store = make_store()
    chunks = [make_chunk("a"), make_chunk("b", text="用神两现。", category="求名")]
    vecs = [VEC_A, VEC_B]
    store.upsert(chunks, vecs)
    store.upsert(chunks, vecs)  # 再来一次
    assert store.count() == 2


def test_query_ranked_by_similarity():
    """按相似度降序：cosine 度量下手算次序 A > B > C。"""
    store = make_store()
    store.upsert(
        [make_chunk("far", text="官鬼发动"), make_chunk("near", text="妻财持世"), make_chunk("mid", text="元神生用")],
        [VEC_C, VEC_A, VEC_B],
    )
    hits = store.query([1.0, 0.0], k=3)
    assert [h.chunk_id for h in hits] == ["near", "mid", "far"]
    assert hits[0].similarity == pytest.approx(1.0, abs=1e-6)
    assert hits[-1].similarity == pytest.approx(0.0, abs=1e-6)


def test_where_filter_category():
    """元数据过滤：where 只返回目标 category 的分片（任务表验收项）。"""
    store = make_store()
    store.upsert(
        [make_chunk("q1", category="求财"), make_chunk("q2", category="求名"), make_chunk("q3", category="求财")],
        [VEC_A, VEC_B, VEC_C],
    )
    hits = store.query([1.0, 0.0], k=10, where={"category": "求财"})
    assert {h.chunk_id for h in hits} == {"q1", "q3"}
    assert all(h.metadata["category"] == "求财" for h in hits)


def test_where_filter_bool_flag():
    """is_case 布尔过滤：只搜卦例（"只看完整案例"类查询的地基）。"""
    store = make_store()
    store.upsert(
        [make_chunk("c1", is_case=True), make_chunk("c2", is_case=False)],
        [VEC_A, VEC_B],
    )
    hits = store.query([1.0, 0.0], k=5, where={"is_case": True})
    assert [h.chunk_id for h in hits] == ["c1"]


def test_where_multiple_conditions_and_combination():
    """回归（P-007）：多条件裸 dict 自动 $and 组合（Chroma 1.x 方言要求）。"""
    store = make_store()
    store.upsert(
        [
            make_chunk("both", category="求财", is_case=True),
            make_chunk("cat-only", category="求财", is_case=False),
            make_chunk("case-only", category="求名", is_case=True),
        ],
        [VEC_A, VEC_A, VEC_A],
    )
    hits = store.query([1.0, 0.0], k=10, where={"category": "求财", "is_case": True})
    assert [h.chunk_id for h in hits] == ["both"]  # 两条件都满足才返回


def test_flatten_types_and_span_split():
    """扁平化：类型全为 Chroma 接受的标量；line_span 拆 start/end。"""
    meta = _flatten(make_chunk("x"))
    assert meta["category"] == "求财"
    assert meta["juan"] == "卷之一"
    assert meta["para_no"] == 1
    assert meta["line_start"] == 10 and meta["line_end"] == 20
    assert meta["is_case"] is False
    for v in meta.values():
        assert isinstance(v, (str, int, float, bool)), f"Chroma 不接受的类型: {type(v)}"


def test_flatten_none_category_becomes_empty_str():
    """category=None 拍平成空串（Chroma 不接受 None）。"""
    meta = _flatten(make_chunk("x", category=None))
    assert meta["category"] == ""


def test_clear_resets_collection():
    store = make_store()
    store.upsert([make_chunk("a")], [VEC_A])
    assert store.count() == 1
    store.clear()
    assert store.count() == 0
    # clear 后可继续入库（重建场景）
    store.upsert([make_chunk("b")], [VEC_B])
    assert store.count() == 1


def test_empty_store_query_returns_empty():
    hits = make_store().query([1.0, 0.0], k=5)
    assert hits == []
    assert make_store().query([1.0, 0.0], k=0) == []


def test_upsert_mismatched_lengths_raise():
    store = make_store()
    with pytest.raises(ValueError):
        store.upsert([make_chunk("a")], [VEC_A, VEC_B])


def test_build_vector_store_persistent_client_type():
    """工厂默认构造 PersistentClient（不真正落盘验证目录，只验证能构造）。"""
    import tempfile

    with tempfile.TemporaryDirectory() as tmp:
        settings = Settings(chroma_dir=tmp)
        store = build_vector_store(settings, ChunkStrategy.FIXED)
        assert store.strategy is ChunkStrategy.FIXED
        store.upsert(
            [CorpusChunk(chunk_id="p1", text="父母爻", strategy=ChunkStrategy.FIXED, section=SectionRef(book="增删卜易"))],
            [VEC_A],
        )
        assert store.count() == 1


def test_hit_dataclass_fields():
    h = Hit(chunk_id="a", text="t", similarity=0.5, metadata={"category": "求财"})
    assert h.chunk_id == "a" and h.similarity == 0.5
