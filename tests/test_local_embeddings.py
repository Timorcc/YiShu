"""LocalEmbedder 离线测试：注入假模型，不下载模型、不 import sentence-transformers。

与 test_embeddings.py 的 httpx.MockTransport 同一思路：把外部依赖（网络/模型）
隔离在测试之外，只测自己的逻辑——分批 / 指令前缀 / 归一化参数 / 工厂分发 / 空输入。
"""
from core.config import Settings
from core.rag.embeddings import OpenAICompatibleEmbedder, build_embedder
from core.rag.local_embeddings import LocalEmbedder


class FakeModel:
    """记录每次 encode 的输入与参数，返回可预期的假向量。"""

    def __init__(self) -> None:
        self.calls: list[tuple[list[str], dict]] = []

    def encode(self, sentences, **kwargs):
        self.calls.append((list(sentences), kwargs))
        return [[float(i), 1.0] for i in range(len(sentences))]


def test_batching():
    fake = FakeModel()
    embedder = LocalEmbedder(batch_size=2, model=fake)
    vectors = embedder.embed(["甲", "乙", "丙", "丁", "戊"])
    # 5 条按每批 2 条分批 → 三次调用 2/2/1
    assert [len(texts) for texts, _ in fake.calls] == [2, 2, 1]
    assert len(vectors) == 5
    # 输出是纯 python float（Chroma/JSON 序列化不认 numpy 标量）
    assert all(isinstance(x, float) for vec in vectors for x in vec)


def test_query_prefix_only_on_query_side():
    fake = FakeModel()
    embedder = LocalEmbedder(model=fake)
    embedder.embed(["财持世"], is_query=True)  # 查询侧：拼指令前缀
    embedder.embed(["财持世"])  # 文档侧：保持原文
    query_texts, _ = fake.calls[0]
    doc_texts, _ = fake.calls[1]
    assert query_texts == [LocalEmbedder.QUERY_INSTRUCTION + "财持世"]
    assert doc_texts == ["财持世"]


def test_normalize_flag_passed():
    fake = FakeModel()
    LocalEmbedder(model=fake).embed(["用神"])
    # 归一化必须开启：此后 余弦=点积，与 L2 排序等价
    assert fake.calls[0][1]["normalize_embeddings"] is True


def test_empty_input_returns_empty_without_loading_model():
    fake = FakeModel()
    assert LocalEmbedder(model=fake).embed([]) == []
    assert fake.calls == []  # 空输入不应触发模型调用


def test_build_embedder_dispatch_local():
    embedder = build_embedder(Settings(embedding_provider="local", local_embedding_model="BAAI/bge-small-zh-v1.5"))
    assert isinstance(embedder, LocalEmbedder)
    assert embedder.model_name == "BAAI/bge-small-zh-v1.5"
    assert embedder._model is None  # 构造时不加载真模型（懒加载）


def test_build_embedder_dispatch_zhipu():
    embedder = build_embedder(Settings(embedding_provider="zhipu", zhipu_api_key="k"))
    assert isinstance(embedder, OpenAICompatibleEmbedder)
