"""embedding 客户端离线测试：httpx.MockTransport 拦截 HTTP，不打真实 API。

这个"注入假 transport"的测试手法后面会反复用到：LLM 网关、rerank、
MCP client 的测试都靠它把外部依赖隔离掉。
"""
import json

import httpx
import pytest

from core.config import Settings
from core.rag.embeddings import EmbeddingError, OpenAICompatibleEmbedder, build_embedder


def make_embedder(handler, max_batch_size=32):
    client = httpx.Client(transport=httpx.MockTransport(handler))
    return OpenAICompatibleEmbedder(
        api_key="test-key",
        base_url="https://open.bigmodel.cn/api/paas/v4/",  # 带尾斜杠也兼容
        model="embedding-3",
        http_client=client,
        max_batch_size=max_batch_size,
    )


def test_batching_payload_and_order_restoration():
    requests = []
    served = 0  # 已服务的全局文本数，模拟服务端给每个输入分配全局下标

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal served
        requests.append(request)
        body = json.loads(request.content)
        n = len(body["input"])
        data = [{"index": served + i, "embedding": [float(served + i)]} for i in range(n)]
        served += n
        data.reverse()  # 故意乱序：协议不保证返回顺序，客户端必须按 index 重排
        return httpx.Response(200, json={"data": data})

    embedder = make_embedder(handler, max_batch_size=32)
    vectors = embedder.embed([f"文本{i}" for i in range(70)])

    # 分批：70 条 / 每批 32 → 3 次请求，批量大小 32/32/6
    assert len(requests) == 3
    batch_sizes = [len(json.loads(r.content)["input"]) for r in requests]
    assert batch_sizes == [32, 32, 6]
    # 请求体与请求头
    assert json.loads(requests[0].content)["model"] == "embedding-3"
    assert requests[0].url.path.endswith("/embeddings")
    assert requests[0].headers["Authorization"] == "Bearer test-key"
    # 向量与输入文本顺序一一对应（index 重排生效）
    assert vectors == [[float(i)] for i in range(70)]


def test_dimensions_in_payload_when_set():
    bodies = []

    def handler(request: httpx.Request) -> httpx.Response:
        bodies.append(json.loads(request.content))
        return httpx.Response(200, json={"data": [{"index": 0, "embedding": [0.0]}]})

    embedder = OpenAICompatibleEmbedder(
        api_key="k",
        base_url="https://open.bigmodel.cn/api/paas/v4",
        model="embedding-3",
        dimensions=1024,
        http_client=httpx.Client(transport=httpx.MockTransport(handler)),
    )
    embedder.embed(["财持世"])
    assert bodies[0]["dimensions"] == 1024


def test_dimensions_absent_by_default():
    bodies = []

    def handler(request: httpx.Request) -> httpx.Response:
        bodies.append(json.loads(request.content))
        return httpx.Response(200, json={"data": [{"index": 0, "embedding": [0.0]}]})

    make_embedder(handler).embed(["财持世"])
    assert "dimensions" not in bodies[0]


def test_build_embedder_wires_settings():
    bodies = []

    def handler(request: httpx.Request) -> httpx.Response:
        bodies.append(json.loads(request.content))
        return httpx.Response(200, json={"data": [{"index": 0, "embedding": [0.0]}]})

    settings = Settings(
        zhipu_api_key="k2",
        embedding_provider="zhipu",  # 默认 local，这里显式走智谱分支
        embedding_model="embedding-3",
        embedding_dimensions=512,
    )
    embedder = build_embedder(settings, http_client=httpx.Client(transport=httpx.MockTransport(handler)))
    embedder.embed(["用神"])
    assert bodies[0]["model"] == "embedding-3"
    assert bodies[0]["dimensions"] == 512
    assert bodies[0]["input"] == ["用神"]


def test_is_query_accepted_but_ignored_by_zhipu():
    """智谱 embedding-3 是对称模型：is_query 仅为对齐协议，不改变请求体。"""
    bodies = []

    def handler(request: httpx.Request) -> httpx.Response:
        bodies.append(json.loads(request.content))
        return httpx.Response(200, json={"data": [{"index": 0, "embedding": [0.0]}]})

    make_embedder(handler).embed(["财持世"], is_query=True)
    assert bodies[0]["input"] == ["财持世"]  # 不加前缀，原文直传


def test_http_error_raises_embedding_error():
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(401, json={"error": "bad key"})

    embedder = make_embedder(handler)
    with pytest.raises(EmbeddingError):
        embedder.embed(["财持世"])


def test_count_mismatch_raises():
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"data": []})  # 输入 1 条却返回 0 条

    embedder = make_embedder(handler)
    with pytest.raises(EmbeddingError):
        embedder.embed(["财持世"])


def test_empty_input_returns_empty():
    embedder = make_embedder(lambda request: httpx.Response(200, json={"data": []}))
    assert embedder.embed([]) == []


def test_build_embedder_wires_siliconflow():
    """硅基流动分支（2026-12-29 接入）：模型/base_url/key 走对应配置，
    bge-m3 不支持 dimensions——None 时请求体不带该参数。"""
    bodies = []

    def handler(request: httpx.Request) -> httpx.Response:
        bodies.append((str(request.url), json.loads(request.content), request.headers.get("authorization")))
        return httpx.Response(200, json={"data": [{"index": 0, "embedding": [0.0]}]})

    settings = Settings(
        siliconflow_api_key="sk-sf",
        embedding_provider="siliconflow",
        embedding_model="BAAI/bge-m3",
    )
    embedder = build_embedder(settings, http_client=httpx.Client(transport=httpx.MockTransport(handler)))
    embedder.embed(["用神"])
    url, body, auth = bodies[0]
    assert url == "https://api.siliconflow.cn/v1/embeddings"  # 打的是硅基流动端点
    assert body["model"] == "BAAI/bge-m3"
    assert "dimensions" not in body
    assert auth == "Bearer sk-sf"


def test_build_embedder_unknown_provider_fails_fast():
    """拼错 provider 名必须当场报错，不得静默落入任何厂商分支。"""
    settings = Settings(embedding_provider="siliconflow错拼")
    with pytest.raises(ValueError, match="embedding_provider"):
        build_embedder(settings, http_client=httpx.Client())
