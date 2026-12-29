"""Embedding 客户端：手写 OpenAI 兼容 /embeddings 调用，不用 SDK。

为什么手写：embedding 是 RAG 里最常打交道的外部依赖，裸写一遍
HTTP 请求 / 分批 / 响应解析，之后看任何向量库的"入库→检索"链路都不再是黑盒。

学习点备注：
- OpenAI 兼容协议用 data[i].index 标记向量对应的输入下标，且规范不保证
  返回顺序，必须按 index 重排，否则向量与文本错位 —— 这类 bug 极难排查；
- "OpenAI 兼容"是行业事实标准：智谱(open.bigmodel.cn)、硅基流动、OpenAI
  等都实现同一套 /embeddings、/chat/completions，所以本类不绑定厂商，
  厂商差异（base_url / 模型名 / 可选参数如 dimensions）全部收敛在 config；
- 智谱 embedding-3 支持 dimensions 参数降维（省向量库存储）；bge 系没有
  该参数。换模型时这类差异在这里集中处理。
"""
from collections.abc import Iterator, Sequence
from typing import Protocol

import httpx

from core.config import Settings


class EmbeddingError(RuntimeError):
    """embedding 调用失败（网络/鉴权/限流统一抛这里，上层只认这一种异常）。"""


class Embedder(Protocol):
    """向量器接口：将来换厂商 / 本地 sentence-transformers 时实现同一协议。

    is_query 标记本次向量的角色：查询侧 or 文档侧。非对称检索模型
    （bge 系）查询侧要加指令前缀；对称模型（智谱 embedding-3）忽略之。
    协议统一暴露这个概念，调用方不必关心背后是哪家模型。
    """

    def embed(self, texts: Sequence[str], *, is_query: bool = False) -> list[list[float]]: ...


class OpenAICompatibleEmbedder:
    """OpenAI 兼容 /embeddings 客户端（智谱、硅基流动、OpenAI 通用）。"""

    def __init__(
        self,
        api_key: str,
        base_url: str,
        model: str,
        dimensions: int | None = None,
        http_client: httpx.Client | None = None,
        max_batch_size: int = 16,
    ) -> None:
        self._api_key = api_key
        self._base_url = base_url.rstrip("/")
        self._model = model
        self._dimensions = dimensions
        self._http = http_client or httpx.Client(timeout=60.0)
        # 厂商普遍不写明单批上限，保守取 16；报"批量过大"类错误时再调小
        self._max_batch_size = max_batch_size

    def embed(self, texts: Sequence[str], *, is_query: bool = False) -> list[list[float]]:
        # is_query 仅为对齐协议：embedding-3 是对称模型，查询/文档同样处理
        if not texts:
            return []
        vectors: list[list[float]] = []
        for batch_no, batch in enumerate(self._iter_batches(texts)):
            payload: dict = {"model": self._model, "input": list(batch)}
            if self._dimensions is not None:
                payload["dimensions"] = self._dimensions
            try:
                resp = self._http.post(self._url(), json=payload, headers=self._headers())
            except httpx.HTTPError as exc:
                raise EmbeddingError(f"第 {batch_no + 1} 批请求失败：{exc}") from exc
            if resp.status_code != 200:
                raise EmbeddingError(f"第 {batch_no + 1} 批返回 {resp.status_code}：{resp.text[:200]}")
            data = resp.json().get("data", [])
            if len(data) != len(batch):
                raise EmbeddingError(f"第 {batch_no + 1} 批返回 {len(data)} 条向量，输入 {len(batch)} 条")
            # 按 index 重排，保证向量顺序与输入文本一一对应
            vectors.extend(item["embedding"] for item in sorted(data, key=lambda d: d["index"]))
        return vectors

    def _url(self) -> str:
        return f"{self._base_url}/embeddings"

    def _headers(self) -> dict[str, str]:
        return {"Authorization": f"Bearer {self._api_key}"}

    def _iter_batches(self, texts: Sequence[str]) -> Iterator[Sequence[str]]:
        for i in range(0, len(texts), self._max_batch_size):
            yield texts[i : i + self._max_batch_size]


def build_embedder(settings: Settings, http_client: httpx.Client | None = None) -> Embedder:
    """从全局配置构造向量器：按 embedding_provider 显式分发（local | siliconflow | zhipu）。

    "配置→构造"的映射集中在这，业务代码只认 Embedder 协议；
    换向量器 = 改 config 一行，调用方零改动。
    2026-12-29 三路显式分发 + fail-fast：未知 provider 名直接报错，
    不再静默落入智谱分支（拼错 provider 名导致打错厂商是难查的坑）。
    """
    if settings.embedding_provider == "local":
        from core.rag.local_embeddings import LocalEmbedder

        return LocalEmbedder(model_name=settings.local_embedding_model)
    if settings.embedding_provider == "siliconflow":
        # 硅基流动 /v1/embeddings（OpenAI 兼容）；bge-m3 对称模型，
        # 查询侧无需指令前缀——is_query 在 OpenAICompatibleEmbedder 里被忽略，行为正确
        return OpenAICompatibleEmbedder(
            api_key=settings.siliconflow_api_key,
            base_url=settings.siliconflow_base_url,
            model=settings.embedding_model,
            dimensions=settings.embedding_dimensions,
            http_client=http_client,
        )
    if settings.embedding_provider == "zhipu":
        return OpenAICompatibleEmbedder(
            api_key=settings.zhipu_api_key,
            base_url=settings.zhipu_base_url,
            model=settings.embedding_model,
            dimensions=settings.embedding_dimensions,
            http_client=http_client,
        )
    raise ValueError(f"未知 embedding_provider: {settings.embedding_provider!r}（可用：local | siliconflow | zhipu）")
